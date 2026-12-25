"""Upload downloaded media through Telegram's self-hosted Local Bot API.

The local Bot API server accepts uploads up to 2000 MB. In PTB local mode,
passing an absolute Path makes the API server read the file through file://,
so the bot and Bot API containers must share the same /downloads volume.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Awaitable, Callable

ProgressCallback = Callable[[int, int], Awaitable[None]]


def _max_upload_bytes() -> int:
    raw = os.environ.get("TELEGRAM_UPLOAD_MAX_MB", "1900")
    try:
        max_mb = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("TELEGRAM_UPLOAD_MAX_MB must be a positive integer") from exc
    if not 1 <= max_mb <= 2000:
        raise ValueError("TELEGRAM_UPLOAD_MAX_MB must be between 1 and 2000 MB")
    return max_mb * 1_000_000


def _safe_caption(value: str, fallback: str = "Downloaded media") -> str:
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(value or ""))
    return (cleaned.strip() or fallback)[:1000]


async def send_download_file(
    chat,
    file_path: str | Path,
    *,
    title: str,
    file_format: str,
    video_meta: dict | None = None,
    progress_callback: ProgressCallback | None = None,
) -> dict:
    """Send the original file as one Telegram media item, without splitting.

    This function deliberately passes a Path instead of an open file handle.
    python-telegram-bot's local_mode converts it to a file URI; the Local Bot
    API server then reads it from the shared /downloads volume. This avoids
    copying multi-gigabyte payloads through the bot container's HTTP stream.
    """
    source = Path(file_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Downloaded file does not exist: {source}")

    size_bytes = source.stat().st_size
    max_bytes = _max_upload_bytes()
    max_mb = max_bytes // 1_000_000
    if size_bytes > max_bytes:
        actual_mb = size_bytes / 1_000_000
        raise ValueError(
            f"File is {actual_mb:.1f} MB; configured Local Bot API upload limit is "
            f"{max_mb} MB (Telegram Local Bot API maximum: 2000 MB)."
        )

    caption = _safe_caption(title)
    if progress_callback is not None:
        await progress_callback(0, 1)

    if file_format == "video" and source.suffix.lower() in {".mp4", ".m4v", ".mov"}:
        meta = video_meta or {}
        duration = meta.get("duration")
        await chat.send_video(
            video=source,
            caption=caption,
            supports_streaming=True,
            width=meta.get("width"),
            height=meta.get("height"),
            duration=int(duration) if duration else None,
            read_timeout=float(os.environ.get("TELEGRAM_UPLOAD_READ_TIMEOUT", "7200")),
            write_timeout=float(os.environ.get("TELEGRAM_UPLOAD_WRITE_TIMEOUT", "300")),
            connect_timeout=float(os.environ.get("TELEGRAM_UPLOAD_CONNECT_TIMEOUT", "30")),
            pool_timeout=float(os.environ.get("TELEGRAM_UPLOAD_POOL_TIMEOUT", "30")),
        )
        media_type = "video"
    else:
        await chat.send_document(
            document=source,
            filename=source.name,
            caption=caption,
            read_timeout=float(os.environ.get("TELEGRAM_UPLOAD_READ_TIMEOUT", "7200")),
            write_timeout=float(os.environ.get("TELEGRAM_UPLOAD_WRITE_TIMEOUT", "300")),
            connect_timeout=float(os.environ.get("TELEGRAM_UPLOAD_CONNECT_TIMEOUT", "30")),
            pool_timeout=float(os.environ.get("TELEGRAM_UPLOAD_POOL_TIMEOUT", "30")),
        )
        media_type = "document"

    if progress_callback is not None:
        await progress_callback(1, 1)

    return {
        "split": False,
        "parts": 1,
        "size_bytes": size_bytes,
        "filename": source.name,
        "media_type": media_type,
        "upload_mode": "local-file-uri",
    }
