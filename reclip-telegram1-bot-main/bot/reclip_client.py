import os
import logging
import httpx

logger = logging.getLogger(__name__)

RECLIP_URL = os.environ.get("RECLIP_URL", "http://reclip:8899")
_CLIENT: httpx.AsyncClient | None = None


def _client() -> httpx.AsyncClient:
    """Reuse a connection pool for the bot's frequent status polling."""
    global _CLIENT
    if _CLIENT is None or _CLIENT.is_closed:
        _CLIENT = httpx.AsyncClient(
            base_url=RECLIP_URL,
            timeout=httpx.Timeout(30.0, connect=10.0, read=125.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            trust_env=False,
        )
    return _CLIENT


async def close_client() -> None:
    """Close the shared HTTP pool during graceful bot shutdown."""
    global _CLIENT
    client, _CLIENT = _CLIENT, None
    if client is not None and not client.is_closed:
        await client.aclose()


class ReclipError(Exception):
    pass


class ReclipInfoError(ReclipError):
    pass


class ReclipDownloadError(ReclipError):
    pass


class ReclipServiceDown(ReclipError):
    pass


async def get_info(url: str) -> dict:
    try:
        resp = await _client().post("/api/info", json={"url": url}, timeout=125.0)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        raise ReclipServiceDown("Cannot reach reclip service")
    except httpx.TimeoutException:
        raise ReclipInfoError("Info request timed out")
    except httpx.HTTPStatusError as e:
        detail = ""
        try:
            body = e.response.json()
            if isinstance(body, dict):
                detail = str(body.get("error") or "").strip()
        except (ValueError, TypeError):
            detail = ""
        if not detail:
            detail = str(e.response.text or "").strip()
        detail = detail[:400]
        suffix = f": {detail}" if detail else ""
        raise ReclipInfoError(f"Info request failed: {e.response.status_code}{suffix}")
    except Exception as e:
        raise ReclipInfoError(f"Info request failed: {e}")


async def start_download(url: str, format: str, format_id: str | None, title: str) -> str:
    payload = {"url": url, "format": format, "title": title}
    if format_id:
        payload["format_id"] = format_id
    try:
        resp = await _client().post("/api/download", json=payload, timeout=60.0)
        resp.raise_for_status()
        data = resp.json()
        return data["job_id"]
    except httpx.ConnectError:
        raise ReclipServiceDown("Cannot reach reclip service")
    except httpx.TimeoutException:
        raise ReclipDownloadError("Download request timed out")
    except httpx.HTTPStatusError as e:
        raise ReclipDownloadError(f"Download request failed: {e.response.status_code}")
    except (KeyError, ValueError) as e:
        raise ReclipDownloadError(f"Malformed response: {e}")
    except ReclipError:
        raise
    except Exception as e:
        raise ReclipDownloadError(f"Download request failed: {e}")


async def poll_status(job_id: str) -> dict:
    try:
        resp = await _client().get(f"/api/status/{job_id}", timeout=10.0)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        raise ReclipServiceDown("Cannot reach reclip service")
    except httpx.TimeoutException:
        raise ReclipError("Status request timed out")
    except httpx.HTTPStatusError as e:
        raise ReclipError(f"Status request failed: {e.response.status_code}")
    except Exception as e:
        raise ReclipError(f"Status request failed: {e}")
