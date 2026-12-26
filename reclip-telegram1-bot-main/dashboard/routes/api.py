"""API routes for the reclip_bot admin dashboard."""
import hmac
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

import db
from auth import get_current_user

router = APIRouter()

# In-memory active downloads dict: job_id -> dict
_active_downloads: Dict[str, Dict[str, Any]] = {}


def _downloads_path() -> Path:
    return Path(os.environ.get("DOWNLOADS_PATH", "/downloads"))


# ---------------------------------------------------------------------------
# Auth dependency
# ---------------------------------------------------------------------------

def require_auth(request: Request) -> str:
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


# ---------------------------------------------------------------------------
# Event ingestion (authenticated with a shared service token)
# ---------------------------------------------------------------------------

@router.post("/api/events", response_class=Response)
async def ingest_event(request: Request) -> Response:
    """Accept download lifecycle events from the bot after shared-token authentication.

    Both the current flat payload and the legacy {"type": ..., "data": {...}}
    shape are accepted so older local clients remain compatible.
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON event")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Event must be a JSON object")

    expected_token = os.environ.get("EVENT_TOKEN", "").strip()
    provided_token = request.headers.get("X-Event-Token", "")
    if not expected_token or not hmac.compare_digest(provided_token, expected_token):
        raise HTTPException(status_code=401, detail="Invalid event token")

    nested = body.get("data") if isinstance(body.get("data"), dict) else {}
    data = {**nested, **body}
    event_type = data.get("type")
    job_id = data.get("job_id")
    if not isinstance(job_id, str) or not job_id or len(job_id) > 80:
        raise HTTPException(status_code=400, detail="Missing or invalid job_id")

    if event_type == "download_start":
        await db.insert_download_start(
            job_id=job_id,
            user_id=data.get("user_id"),
            username=data.get("username"),
            chat_id=data.get("chat_id"),
            url=str(data.get("url", ""))[:4096],
            platform=data.get("platform"),
            title=data.get("title"),
            format=data.get("format"),
            quality=data.get("quality"),
        )
        _active_downloads[job_id] = {
            "job_id": job_id,
            "user_id": data.get("user_id"),
            "username": data.get("username"),
            "url": data.get("url"),
            "platform": data.get("platform"),
            "title": data.get("title"),
            "format": data.get("format"),
            "quality": data.get("quality"),
            "percent": 0,
            "speed": 0,
            "eta": 0,
        }

    elif event_type in {"download_progress", "progress"}:
        if job_id in _active_downloads:
            progress_value = data.get("progress")
            if isinstance(progress_value, dict):
                progress = progress_value
            else:
                progress = {
                    "percent": data.get("percent", progress_value or 0),
                    "speed": data.get("speed", 0),
                    "eta": data.get("eta", 0),
                    "downloaded_bytes": data.get("downloaded_bytes", 0),
                    "total_bytes": data.get("total_bytes", 0),
                }
            _active_downloads[job_id].update({
                "percent": progress.get("percent", 0),
                "speed": progress.get("speed", 0),
                "eta": progress.get("eta", 0),
                "downloaded_bytes": progress.get("downloaded_bytes", 0),
                "total_bytes": progress.get("total_bytes", 0),
            })

    elif event_type == "download_done":
        await db.update_download_done(
            job_id=job_id,
            title=data.get("title"),
            format=data.get("format"),
            quality=data.get("quality"),
            file_size_bytes=data.get("file_size_bytes"),
            download_duration_sec=data.get("duration_seconds", data.get("download_duration_sec")),
        )
        _active_downloads.pop(job_id, None)

    elif event_type == "download_error":
        await db.update_download_error(
            job_id=job_id,
            error_message=str(data.get("error_message", "Unknown error"))[:1000],
        )
        _active_downloads.pop(job_id, None)
    else:
        raise HTTPException(status_code=400, detail="Unknown event type")

    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Dashboard stats (auth required)
# ---------------------------------------------------------------------------

@router.get("/api/dashboard-stats")
async def dashboard_stats(user: str = Depends(require_auth)) -> Dict[str, Any]:
    stats = await db.get_dashboard_stats()
    disk = await db.get_latest_disk_snapshot()
    return {"stats": stats, "disk": disk}


@router.get("/api/chart-data")
async def chart_data(
    range: str = "1D",
    user: str = Depends(require_auth),
) -> Dict[str, Any]:
    valid_ranges = {"1D", "7D", "1M", "1Y"}
    if range not in valid_ranges:
        raise HTTPException(status_code=400, detail=f"Invalid range. Must be one of {valid_ranges}")
    return await db.get_chart_data(range)


@router.get("/api/active-downloads")
async def active_downloads(user: str = Depends(require_auth)) -> List[Dict[str, Any]]:
    return list(_active_downloads.values())


# ---------------------------------------------------------------------------
# Admin file operations (auth required) — Task 5
# ---------------------------------------------------------------------------

class DeleteFilesBody(BaseModel):
    paths: List[str]


class PurgeBody(BaseModel):
    confirm: Optional[str] = None


@router.delete("/api/files")
async def delete_files(
    body: DeleteFilesBody,
    user: str = Depends(require_auth),
) -> Dict[str, Any]:
    """Delete selected files. Uses filename only to prevent path traversal."""
    downloads_path = _downloads_path()
    deleted = []
    errors = []
    for p in body.paths:
        # Prevent path traversal: use only the filename component
        safe_path = downloads_path / Path(p).name
        try:
            if safe_path.exists():
                safe_path.unlink()
                deleted.append(str(safe_path.name))
            else:
                errors.append({"file": p, "error": "not found"})
        except Exception as exc:
            errors.append({"file": p, "error": str(exc)})
    return {"deleted": deleted, "errors": errors}


@router.delete("/api/files/all")
async def purge_all_files(
    body: PurgeBody,
    user: str = Depends(require_auth),
) -> Dict[str, Any]:
    """Purge all files in DOWNLOADS_PATH. Requires confirm='PURGE' in body."""
    if body.confirm != "PURGE":
        raise HTTPException(status_code=400, detail='Body must contain {"confirm": "PURGE"}')
    downloads_path = _downloads_path()
    deleted_count = 0
    if downloads_path.exists():
        for item in downloads_path.iterdir():
            try:
                if item.is_file():
                    item.unlink()
                    deleted_count += 1
                elif item.is_dir():
                    shutil.rmtree(item)
                    deleted_count += 1
            except Exception:
                pass
    return {"deleted_count": deleted_count}
