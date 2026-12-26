"""ReClip download service.

The service is intended to be reachable only from the private Docker network.
It uses yt-dlp for extraction and FFmpeg for post-processing.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, jsonify, render_template, request, send_file

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("reclip")

app = Flask(__name__)
DOWNLOAD_DIR = Path(os.environ.get("DOWNLOADS_PATH", "/downloads")).resolve()
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_CONCURRENT_DOWNLOADS = max(1, int(os.environ.get("MAX_CONCURRENT_DOWNLOADS", "2")))
MAX_ACTIVE_JOBS = max(
    MAX_CONCURRENT_DOWNLOADS,
    int(os.environ.get("MAX_ACTIVE_JOBS", str(MAX_CONCURRENT_DOWNLOADS * 3))),
)
DOWNLOAD_TIMEOUT = max(60, int(os.environ.get("DOWNLOAD_TIMEOUT", "900")))
JOB_RETENTION_SECONDS = max(3600, int(os.environ.get("JOB_RETENTION_SECONDS", "86400")))
YT_DLP_COOKIES_FILE = os.environ.get("YT_DLP_COOKIES_FILE", "").strip()
YT_DLP_USER_AGENT = os.environ.get("YT_DLP_USER_AGENT", "").strip()
YT_DLP_PROXY = os.environ.get("YT_DLP_PROXY", "").strip()
YT_DLP_GENERIC_IMPERSONATE = os.environ.get("YT_DLP_GENERIC_IMPERSONATE", "true").strip().lower() not in {
    "0", "false", "no", "off", ""
}

download_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_DOWNLOADS)
jobs: dict[str, dict] = {}
jobs_lock = threading.RLock()

PROGRESS_TEMPLATE = (
    'download:{"downloaded_bytes":%(progress.downloaded_bytes)j,'
    '"total_bytes":%(progress.total_bytes)j,'
    '"total_bytes_estimate":%(progress.total_bytes_estimate)j,'
    '"speed":%(progress.speed)j,'
    '"eta":%(progress.eta)j}'
)
_JOB_ID_RE = re.compile(r"^[a-f0-9]{10}$")
_FORMAT_ID_RE = re.compile(r"^[A-Za-z0-9._+\-/]+$")


def _yt_dlp_common_args() -> list[str]:
    """Build optional, deployment-configured yt-dlp authentication/network args.

    Cookies are mounted from the host at runtime; they are never copied into the
    image or source tree. Generic impersonation is scoped to yt-dlp's generic
    extractor so site-specific extractors keep their own request behavior.
    """
    args: list[str] = []
    if YT_DLP_COOKIES_FILE:
        cookie_path = Path(YT_DLP_COOKIES_FILE).expanduser()
        if cookie_path.is_file() and cookie_path.stat().st_size > 0:
            args += ["--cookies", str(cookie_path)]
        else:
            logger.warning(
                "YT_DLP_COOKIES_FILE is configured but the file is missing or empty; "
                "continuing without cookies"
            )
    if YT_DLP_USER_AGENT:
        args += ["--user-agent", YT_DLP_USER_AGENT]
    if YT_DLP_PROXY:
        args += ["--proxy", YT_DLP_PROXY]
    if YT_DLP_GENERIC_IMPERSONATE:
        args += ["--extractor-args", "generic:impersonate"]
    return args


def _friendly_extraction_error(stderr_text: str) -> str:
    """Return actionable, non-secret guidance for common access failures."""
    detail = next(
        (line.strip() for line in reversed(stderr_text.splitlines()) if line.strip()),
        "Unsupported or unavailable URL",
    )
    lowered = stderr_text.lower()
    if "sign in to confirm you’re not a bot" in lowered or "sign in to confirm you're not a bot" in lowered:
        return (
            "YouTube requires a valid signed-in session for this request. Export a fresh "
            "YouTube cookies.txt file and place it at secrets/cookies.txt, then "
            "restart ReClip. See the yt-dlp cookie guide: "
            "https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp"
        )
    if "http error 403" in lowered or "403: forbidden" in lowered:
        return (
            "The website rejected the request (HTTP 403). Browser impersonation is enabled; "
            "the site may additionally require fresh site cookies and a matching User-Agent, "
            "or may block the Codespaces server IP. Configure YT_DLP_COOKIES_FILE and, when "
            "required, YT_DLP_USER_AGENT or a permitted YT_DLP_PROXY. Some site-side restrictions "
            "cannot be solved by yt-dlp. "
            f"Details: {detail[-220:]}"
        )
    return detail[-500:]


def _validate_url(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("URL must be a string")
    url = value.strip()
    if not url or len(url) > 4096:
        raise ValueError("URL is empty or too long")
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Malformed URL") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only valid http:// and https:// URLs are supported")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing embedded credentials are not supported")
    return url


def _prune_jobs() -> None:
    now = time.time()
    with jobs_lock:
        stale = [
            job_id
            for job_id, job in jobs.items()
            if job.get("status") in {"done", "error"}
            and now - job.get("updated_at", job.get("created_at", now)) > JOB_RETENTION_SECONDS
        ]
        for job_id in stale:
            jobs.pop(job_id, None)


def _update_job(job_id: str, **values) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if job is not None:
            job.update(values)
            job["updated_at"] = time.time()


def _progress_from_line(line: str) -> dict | None:
    # With yt-dlp's --progress-template, the `download:` option prefix selects
    # the event type; it is not part of the rendered line in current releases.
    payload = line[len("download:"):] if line.startswith("download:") else line
    if not payload.startswith("{"):
        return None
    try:
        data = json.loads(payload)
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        downloaded = data.get("downloaded_bytes")
        percent = round(downloaded / total * 100, 1) if total and downloaded is not None else None
        return {
            "percent": percent,
            "downloaded_bytes": downloaded,
            "total_bytes": total,
            "speed": data.get("speed"),
            "eta": data.get("eta"),
        }
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def _run_process(command: list[str], timeout: int, job_id: str | None = None) -> tuple[int, str, bool]:
    """Run a command without leaving stdout/stderr pipes undrained."""
    process = subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        start_new_session=True,
    )
    timed_out = threading.Event()

    def kill_process_group() -> None:
        if process.poll() is not None:
            return
        timed_out.set()
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                process.kill()
            except OSError:
                pass

    timer = threading.Timer(timeout, kill_process_group)
    timer.daemon = True
    timer.start()
    lines: list[str] = []
    try:
        assert process.stderr is not None
        for line in process.stderr:
            line = line.rstrip()
            lines.append(line)
            if job_id:
                progress = _progress_from_line(line)
                if progress is not None:
                    _update_job(job_id, progress=progress)
            if len(lines) > 40:
                del lines[:20]
        returncode = process.wait()
    finally:
        timer.cancel()
        if process.poll() is None:
            kill_process_group()
            process.wait()
    return returncode, "\n".join(lines[-10:]), timed_out.is_set()


def _do_download(job_id: str, url: str, format_choice: str, format_id: str | None) -> None:
    output_template = str(DOWNLOAD_DIR / f"{job_id}.%(ext)s")
    command = [
        "yt-dlp", "--no-playlist", *_yt_dlp_common_args(), "--newline", "-o", output_template,
        "--progress-template", PROGRESS_TEMPLATE,
        "--force-ipv4",
        "--downloader", "hls:ffmpeg",
        "--concurrent-fragments", "4",
        "--socket-timeout", "20",
        "--retries", "5",
        "--fragment-retries", "10",
        "--throttled-rate", "50K",
    ]

    if format_choice == "audio":
        command += ["-x", "--audio-format", "mp3", "--audio-quality", "0"]
    elif format_id:
        command += ["-f", f"{format_id}+bestaudio/best", "--merge-output-format", "mp4"]
    else:
        command += [
            "-f",
            "bv*[vcodec~='^(avc|h264)']+ba/b[vcodec~='^(avc|h264)']/bv*+ba/b",
            "--merge-output-format", "mp4",
        ]
    command.append(url)

    try:
        returncode, stderr_text, timed_out = _run_process(command, DOWNLOAD_TIMEOUT, job_id=job_id)
        if timed_out:
            _update_job(job_id, status="error", error=f"Download timed out ({DOWNLOAD_TIMEOUT // 60} min limit)")
            return
        if returncode != 0:
            last_line = next((line for line in reversed(stderr_text.splitlines()) if line.strip()), "Unknown yt-dlp error")
            _update_job(job_id, status="error", error=last_line[-700:])
            return

        files = [Path(p) for p in glob.glob(str(DOWNLOAD_DIR / f"{job_id}.*")) if Path(p).is_file()]
        if not files:
            _update_job(job_id, status="error", error="Download completed but no output file was found")
            return

        preferred_ext = ".mp3" if format_choice == "audio" else ".mp4"
        chosen = next((path for path in files if path.suffix.lower() == preferred_ext), files[0])
        for candidate in files:
            if candidate != chosen:
                try:
                    candidate.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove intermediate file %s", candidate)

        if chosen.suffix.lower() == ".mp4":
            _optimize_mp4(chosen)
            metadata = _probe_video(chosen)
        else:
            metadata = {}

        title = str(jobs.get(job_id, {}).get("title") or "").strip()
        safe_title = "".join(
            c for c in title
            if c.isprintable() and c not in r'\\/:*?"<>|'
        ).strip(" .")[:60]
        filename = f"{safe_title}{chosen.suffix}" if safe_title else chosen.name
        _update_job(
            job_id,
            status="done",
            file=str(chosen.resolve()),
            file_path=str(chosen.resolve()),
            filename=filename,
            **metadata,
        )
    except Exception as exc:
        logger.exception("Download job %s failed", job_id)
        _update_job(job_id, status="error", error=str(exc)[:700])


def _optimize_mp4(path: Path) -> None:
    """Make MP4 seekable and transcode unsupported codecs to broadly playable H.264."""
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=15, check=False,
        )
        codec = (probe.stdout or "").strip().lower()
        if codec in {"av1", "vp9", "vp8"}:
            temp = path.with_name(path.stem + ".h264.tmp.mp4")
            result = subprocess.run(
                ["ffmpeg", "-y", "-i", str(path), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(temp)],
                capture_output=True, timeout=600, check=False,
            )
            if result.returncode == 0 and temp.exists() and temp.stat().st_size:
                temp.replace(path)
            else:
                temp.unlink(missing_ok=True)
                logger.warning("H.264 conversion failed for %s; keeping original file", path.name)
        else:
            temp = path.with_name(path.stem + ".faststart.tmp.mp4")
            result = subprocess.run(
                ["ffmpeg", "-y", "-i", str(path), "-c", "copy", "-movflags", "+faststart", str(temp)],
                capture_output=True, timeout=180, check=False,
            )
            if result.returncode == 0 and temp.exists() and temp.stat().st_size:
                temp.replace(path)
            else:
                temp.unlink(missing_ok=True)
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("MP4 post-processing skipped for %s", path.name, exc_info=True)


def _probe_video(path: Path) -> dict:
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=15, check=False,
        )
        data = json.loads(probe.stdout or "{}")
        stream = (data.get("streams") or [{}])[0]
        duration = (data.get("format") or {}).get("duration")
        return {
            "width": stream.get("width"),
            "height": stream.get("height"),
            "duration": float(duration) if duration else None,
        }
    except Exception:
        logger.debug("Could not read media metadata for %s", path.name, exc_info=True)
        return {}


def _run_job(job_id: str, url: str, format_choice: str, format_id: str | None) -> None:
    acquired = download_semaphore.acquire(timeout=30)
    if not acquired:
        _update_job(job_id, status="error", error="Too many concurrent downloads; please try again shortly")
        return
    try:
        _update_job(job_id, status="downloading")
        _do_download(job_id, url, format_choice, format_id)
    finally:
        download_semaphore.release()


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/info")
def get_info():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400
    try:
        url = _validate_url(data.get("url"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        result = subprocess.run(
            ["yt-dlp", "--no-playlist", *_yt_dlp_common_args(), "-j", url],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120, check=False,
        )
        if result.returncode != 0:
            message = _friendly_extraction_error(result.stderr or "")
            return jsonify({"error": message}), 400

        info = json.loads(result.stdout)
        best_by_height: dict[int, dict] = {}
        for item in info.get("formats", []):
            height = item.get("height")
            if not height or item.get("vcodec", "none") == "none":
                continue
            bitrate = item.get("tbr") or 0
            if height not in best_by_height or bitrate > (best_by_height[height].get("tbr") or 0):
                best_by_height[height] = item

        formats = []
        for height, item in best_by_height.items():
            size = item.get("filesize") or item.get("filesize_approx")
            formats.append({
                "id": str(item["format_id"]),
                "label": f"{height}p",
                "height": height,
                "filesize": size,
            })
        formats.sort(key=lambda item: item["height"], reverse=True)
        return jsonify({
            "title": info.get("title", ""),
            "thumbnail": info.get("thumbnail", ""),
            "duration": info.get("duration"),
            "uploader": info.get("uploader", ""),
            "extractor": info.get("extractor", ""),
            "formats": formats,
        })
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Timed out while reading media information"}), 504
    except (json.JSONDecodeError, OSError) as exc:
        logger.exception("Info extraction failed")
        return jsonify({"error": str(exc)[:300]}), 500


@app.post("/api/download")
def start_download():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400
    try:
        url = _validate_url(data.get("url"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    format_choice = str(data.get("format", "video")).lower()
    if format_choice not in {"video", "audio"}:
        return jsonify({"error": "Format must be 'video' or 'audio'"}), 400

    format_id = data.get("format_id")
    if format_id is not None:
        format_id = str(format_id)
        if len(format_id) > 80 or not _FORMAT_ID_RE.fullmatch(format_id):
            return jsonify({"error": "Invalid format selection"}), 400

    _prune_jobs()
    job_id = uuid.uuid4().hex[:10]
    now = time.time()
    with jobs_lock:
        active_count = sum(
            1 for job in jobs.values()
            if job.get("status") in {"queued", "downloading"}
        )
        if active_count >= MAX_ACTIVE_JOBS:
            return jsonify({"error": "Download queue is full; wait for an active job to finish"}), 429
        jobs[job_id] = {
            "status": "queued",
            "url": url,
            "title": str(data.get("title", ""))[:300],
            "created_at": now,
            "updated_at": now,
        }

    thread = threading.Thread(
        target=_run_job,
        args=(job_id, url, format_choice, format_id),
        name=f"reclip-{job_id}",
        daemon=True,
    )
    thread.start()
    return jsonify({"job_id": job_id}), 202


@app.get("/api/status/<job_id>")
def check_status(job_id: str):
    if not _JOB_ID_RE.fullmatch(job_id):
        return jsonify({"error": "Invalid job ID"}), 400
    with jobs_lock:
        job = dict(jobs.get(job_id) or {})
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify({
        "status": job.get("status"),
        "error": job.get("error"),
        "filename": job.get("filename"),
        "progress": job.get("progress"),
        "file_path": job.get("file_path"),
        "width": job.get("width"),
        "height": job.get("height"),
        "duration": job.get("duration"),
    })


@app.get("/api/file/<job_id>")
def download_file(job_id: str):
    if not _JOB_ID_RE.fullmatch(job_id):
        return jsonify({"error": "Invalid job ID"}), 400
    with jobs_lock:
        job = dict(jobs.get(job_id) or {})
    if not job or job.get("status") != "done":
        return jsonify({"error": "File is not ready"}), 404

    path = Path(job.get("file", "")).resolve()
    if path.parent != DOWNLOAD_DIR or not path.is_file():
        return jsonify({"error": "File is no longer available"}), 404
    return send_file(path, as_attachment=True, download_name=job.get("filename") or path.name)


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8899")), threaded=True)
