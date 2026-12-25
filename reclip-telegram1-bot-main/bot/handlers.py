import asyncio
import hashlib
import logging
import math
import os
import re
import time
from pathlib import Path
from functools import wraps

from preferences import get_preferences, set_preference
from telegram_upload import send_download_file

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from reclip_client import (
    ReclipDownloadError,
    ReclipError,
    ReclipInfoError,
    ReclipServiceDown,
    get_info,
    poll_status,
    start_download,
)
import event_client

logger = logging.getLogger(__name__)

DOWNLOADS_PATH = os.environ.get("DOWNLOADS_PATH", "/downloads")
URL_REGEX = re.compile(r"https?://[^\s<>\"']+")
STATE_TTL = 600  # 10 minutes
CAPTION_MAX = 1000  # Telegram caption limit is 1024, leave headroom
DOWNLOAD_POLL_INTERVAL = max(1, int(os.environ.get("DOWNLOAD_POLL_INTERVAL", "2")))
DOWNLOAD_WAIT_TIMEOUT = max(60, int(os.environ.get("DOWNLOAD_WAIT_TIMEOUT", "1800")))
DOWNLOAD_POLL_ATTEMPTS = max(1, math.ceil(DOWNLOAD_WAIT_TIMEOUT / DOWNLOAD_POLL_INTERVAL))


def _truncate_caption(text: str) -> str:
    """Truncate a caption to fit within Telegram's 1024-char limit."""
    if not text:
        return ""
    if len(text) <= CAPTION_MAX:
        return text
    return text[: CAPTION_MAX - 1] + "…"

_state: dict[str, dict] = {}
_stats = {"downloads": 0, "errors": 0, "started": time.time()}

SUPPORTED_PLATFORMS = [
    "YouTube", "TikTok", "Instagram", "Twitter/X", "Reddit",
    "Facebook", "Vimeo", "Twitch", "Dailymotion", "SoundCloud",
    "Bandcamp", "Bilibili", "Pinterest", "Tumblr", "Threads",
    "LinkedIn", "Loom", "Streamable", "and 1000+ more via yt-dlp",
]


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "Hey! I'm ReClip Bot.\n\n"
        "Send me a video or audio link and I'll download it for you.\n\n"
        "Supported platforms: YouTube, TikTok, Instagram, Twitter, Reddit, "
        "and 1000+ more.\n\n"
        "Commands:\n"
        "/help - Help and commands\n"
        "/platforms - Supported platforms\n"
        "/settings - Your preferences\n"
        "/stats - Bot statistics\n"
        "/mp3 <link> - Download directly as MP3\n"
        "/mp4 <link> - Download best quality MP4\n"
    )
    await update.message.reply_text(text)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "*How to use ReClip Bot:*\n\n"
        "1\\. Send a link \\(YouTube, TikTok, etc\\.\\)\n"
        "2\\. Pick a format \\(MP4 or MP3\\)\n"
        "3\\. Pick quality\n"
        "4\\. File delivered to the chat\\!\n\n"
        "*Shortcuts:*\n"
        "/mp3 \\<link\\> \\- Direct MP3 download\n"
        "/mp4 \\<link\\> \\- Best quality MP4\n"
        "/best \\<link\\> \\- Best available quality\n\n"
        "*Preferences:*\n"
        "/setquality \\<best/1080/720/480/360\\> \\- Default quality\n"
        "/setformat \\<video/audio\\> \\- Default format\n"
        "/settings \\- View your preferences\n\n"
        "*Other:*\n"
        "/platforms \\- Supported sites\n"
        "/stats \\- Bot stats\n"
        "You can also send multiple links in a single message\\!"
    )
    await update.message.reply_text(text, parse_mode="MarkdownV2")


async def cmd_platforms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = "Supported platforms:\n\n" + "\n".join(f"  {p}" for p in SUPPORTED_PLATFORMS)
    await update.message.reply_text(text)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uptime_s = int(time.time() - _stats["started"])
    hours, remainder = divmod(uptime_s, 3600)
    mins, secs = divmod(remainder, 60)

    downloads_dir = Path(DOWNLOADS_PATH)
    disk_mb = 0
    file_count = 0
    if downloads_dir.exists():
        for f in downloads_dir.iterdir():
            if f.is_file():
                disk_mb += f.stat().st_size / (1024 * 1024)
                file_count += 1

    text = (
        f"ReClip Bot Stats:\n\n"
        f"  Uptime: {hours}h {mins}m {secs}s\n"
        f"  Downloads: {_stats['downloads']}\n"
        f"  Errors: {_stats['errors']}\n"
        f"  Cached files: {file_count}\n"
        f"  Disk usage: {disk_mb:.1f} MB\n"
        f"  Active sessions: {len(_state)}\n"
    )
    await update.message.reply_text(text)


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    prefs = get_preferences(uid)
    quality = prefs.get("quality", "best")
    fmt = prefs.get("format", "video")
    text = (
        f"Your preferences:\n\n"
        f"  Default quality: {quality}\n"
        f"  Default format: {fmt}\n\n"
        f"Change:\n"
        f"  /setquality <best/1080/720/480/360>\n"
        f"  /setformat <video/audio>\n"
    )
    await update.message.reply_text(text)


async def cmd_setquality(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not context.args:
        await update.message.reply_text("Usage: /setquality <best/1080/720/480/360>")
        return
    q = context.args[0].lower()
    valid = ["best", "1080", "720", "480", "360"]
    if q not in valid:
        await update.message.reply_text(f"Invalid quality. Options: {', '.join(valid)}")
        return
    set_preference(uid, "quality", q)
    await update.message.reply_text(f"Default quality set to: {q}")


async def cmd_setformat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not context.args:
        await update.message.reply_text("Usage: /setformat <video/audio>")
        return
    f = context.args[0].lower()
    if f not in ("video", "audio"):
        await update.message.reply_text("Invalid format. Options: video, audio")
        return
    set_preference(uid, "format", f)
    await update.message.reply_text(f"Default format set to: {f}")


def _extract_urls_from_command(update: Update) -> list[str]:
    """Extract URLs from command text or from the replied-to message."""
    text = update.message.text or ""
    urls = URL_REGEX.findall(text)
    if not urls and update.message.reply_to_message:
        reply_text = update.message.reply_to_message.text or update.message.reply_to_message.caption or ""
        urls = URL_REGEX.findall(reply_text)
    return urls


async def cmd_mp3(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Direct MP3 download without format picker."""
    urls = _extract_urls_from_command(update)
    if not urls:
        await update.message.reply_text("Usage: /mp3 <link>\nOr reply to a message containing a link.")
        return
    for url in urls:
        msg = await update.message.reply_text("Downloading MP3...")
        await _direct_download(update, msg, url, "audio", None)


async def cmd_mp4(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Direct best-quality MP4 download without format picker."""
    urls = _extract_urls_from_command(update)
    if not urls:
        await update.message.reply_text("Usage: /mp4 <link>\nOr reply to a message containing a link.")
        return
    for url in urls:
        msg = await update.message.reply_text("Downloading MP4 (best quality)...")
        await _direct_download(update, msg, url, "video", None)


async def cmd_best(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Alias for /mp4."""
    await cmd_mp4(update, context)


async def _direct_download(update: Update, status_msg, url: str, fmt: str, format_id: str | None):
    """Download without the interactive picker flow."""
    try:
        info = await get_info(url)
    except ReclipServiceDown:
        await _edit_safe(status_msg, "Download service temporarily unavailable.")
        _stats["errors"] += 1
        return
    except ReclipError as e:
        await _edit_safe(status_msg, f"Error: {e}")
        _stats["errors"] += 1
        return

    title = str(info.get("title") or "download")
    entry = {
        "url": url,
        "info": info,
        "user_id": update.effective_user.id,
        "username": update.effective_user.username or str(update.effective_user.id),
    }

    try:
        job_id = await start_download(url, fmt, format_id, title)
    except ReclipError as e:
        await _edit_safe(status_msg, f"Error: {e}")
        _stats["errors"] += 1
        return

    try:
        await event_client.send_download_start(
            job_id=job_id,
            user_id=update.effective_user.id,
            username=update.effective_user.username or str(update.effective_user.id),
            chat_id=update.effective_chat.id,
            url=url,
            platform=info.get("extractor", "unknown"),
            format=fmt,
            quality=format_id or "best",
            title=title,
        )
    except Exception:
        pass

    _direct_download_start = time.time()
    file_path = None
    for _ in range(DOWNLOAD_POLL_ATTEMPTS):
        await asyncio.sleep(DOWNLOAD_POLL_INTERVAL)
        try:
            status = await poll_status(job_id)
        except ReclipServiceDown:
            await _edit_safe(status_msg, "Download service unavailable.")
            _stats["errors"] += 1
            await event_client.send_download_error(job_id=job_id, error_message="Download service unavailable")
            return
        except ReclipError:
            continue

        st = status.get("status")
        if st == "done":
            file_path = status.get("file_path") or status.get("filename")
            video_meta = {
                "width": status.get("width"),
                "height": status.get("height"),
                "duration": status.get("duration"),
            }
            break
        elif st == "error":
            await _edit_safe(status_msg, f"Error: {status.get('error', 'Unknown error')}")
            _stats["errors"] += 1
            await event_client.send_download_error(job_id=job_id, error_message=status.get("error", "Unknown error"))
            return
        else:
            progress = status.get("progress")
            if progress and isinstance(progress, dict) and progress.get("percent") is not None:
                text = f"Downloading... {progress['percent']}%"
                try:
                    await event_client.send_progress(
                        job_id=job_id,
                        percent=progress.get("percent"),
                        speed=progress.get("speed"),
                        eta=progress.get("eta"),
                        downloaded_bytes=progress.get("downloaded_bytes"),
                        total_bytes=progress.get("total_bytes"),
                    )
                except Exception:
                    pass
            else:
                text = "Downloading..."
            try:
                await status_msg.edit_text(text)
            except Exception:
                pass

    if not file_path:
        await _edit_safe(status_msg, "Download timed out.")
        _stats["errors"] += 1
        await event_client.send_download_error(job_id=job_id, error_message="Download timed out")
        return

    local_path = Path(DOWNLOADS_PATH) / Path(file_path).name
    if not local_path.exists():
        local_path = Path(file_path)
    if not local_path.exists():
        await _edit_safe(status_msg, "File not found after download.")
        _stats["errors"] += 1
        await event_client.send_download_error(job_id=job_id, error_message="File not found after download")
        return

    file_size = local_path.stat().st_size

    async def upload_progress(sent_parts: int, total_parts: int):
        text = (
            "Sending original file to Telegram (large files may take a while)..."
            if sent_parts < total_parts
            else "Telegram accepted the file. Finalizing..."
        )
        await _edit_safe(status_msg, text)

    try:
        upload_result = await send_download_file(
            update.message.chat,
            local_path,
            title=title,
            file_format=fmt,
            video_meta=video_meta,
            progress_callback=upload_progress,
        )
    except Exception as exc:
        logger.exception("Telegram upload failed")
        await _edit_safe(status_msg, f"Telegram upload failed: {str(exc)[:500]}\nThe downloaded file was kept on the server.")
        _stats["errors"] += 1
        try:
            await event_client.send_download_error(job_id=job_id, error_message="Telegram upload failed")
        except Exception:
            pass
        return

    _stats["downloads"] += 1
    try:
        await event_client.send_download_done(
            job_id=job_id,
            file_size_bytes=file_size,
            duration_seconds=time.time() - _direct_download_start,
            filename=local_path.name,
            title=title,
            format=fmt,
            quality=format_id or "best",
        )
    except Exception:
        pass

    try:
        await status_msg.edit_text(f"Sent: {title}")
    except Exception:
        pass
    try:
        local_path.unlink()
    except Exception:
        pass


def _state_key(chat_id: int, message_id: int, url_hash: str) -> str:
    return f"{chat_id}:{message_id}:{url_hash}"


def _url_hash(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:8]


def _evict_stale():
    now = time.time()
    expired = [k for k, v in _state.items() if now - v["created"] > STATE_TTL]
    for k in expired:
        del _state[k]


def _format_duration(seconds: int | float | None) -> str:
    if not seconds:
        return "Unknown"
    seconds = int(seconds)
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def _build_format_buttons(
    message_id: int,
    url_hash: str,
    default_format: str = "video",
    default_quality: str = "best",
) -> InlineKeyboardMarkup:
    preferred_format = "MP3" if default_format == "audio" else "MP4"
    default_label = f"Use default ({preferred_format} · {default_quality})"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(default_label, callback_data=f"fmt:{message_id}:{url_hash}:default")],
        [
            InlineKeyboardButton("MP4", callback_data=f"fmt:{message_id}:{url_hash}:video"),
            InlineKeyboardButton("MP3", callback_data=f"fmt:{message_id}:{url_hash}:audio"),
        ],
    ])


def _build_quality_buttons(message_id: int, url_hash: str, formats: list[dict]) -> InlineKeyboardMarkup:
    buttons = []
    for index, fmt in enumerate(formats):
        label = fmt.get("label", fmt.get("id", "?"))
        # Telegram callback_data is limited to 64 bytes. Use a short index
        # rather than embedding extractor-specific format IDs.
        buttons.append(
            InlineKeyboardButton(label, callback_data=f"qty:{message_id}:{url_hash}:{index}")
        )
    rows = [buttons[i : i + 3] for i in range(0, len(buttons), 3)]
    rows.append([InlineKeyboardButton("Best quality", callback_data=f"qty:{message_id}:{url_hash}:best")])
    return InlineKeyboardMarkup(rows)


async def url_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _evict_stale()
    text = update.message.text or ""
    urls = URL_REGEX.findall(text)
    if not urls:
        return

    for url in urls:
        uhash = _url_hash(url)
        status_msg = await update.message.reply_text("Fetching info...")

        try:
            info = await get_info(url)
        except ReclipServiceDown:
            await status_msg.edit_text("Download service temporarily unavailable.")
            continue
        except ReclipInfoError as e:
            await status_msg.edit_text(f"Failed to fetch info: {e}")
            continue
        except ReclipError as e:
            await status_msg.edit_text(f"Error: {e}")
            continue

        title = str(info.get("title") or "Unknown")
        extractor = str(info.get("extractor") or "Unknown")[:100]
        duration = _format_duration(info.get("duration"))
        uploader = str(info.get("uploader") or "")[:200]
        thumbnail = info.get("thumbnail")

        # Truncate after accounting for MarkdownV2 escaping, which can nearly
        # double the title length when metadata contains reserved characters.
        title_short = str(title)
        while True:
            caption_lines = [
                f"*{_escape_md(title_short)}*",
                f"Platform: {_escape_md(extractor)}",
                f"Duration: {_escape_md(duration)}",
            ]
            if uploader:
                caption_lines.append(f"Uploader: {_escape_md(uploader)}")
            caption = "\n".join(caption_lines)
            if len(caption) <= 1000 or not title_short:
                break
            title_short = title_short[: max(1, len(title_short) * 3 // 4)]

        key = _state_key(update.effective_chat.id, status_msg.message_id, uhash)
        _state[key] = {
            "url": url,
            "user_id": update.effective_user.id,
            "username": update.effective_user.username or str(update.effective_user.id),
            "info": info,
            "message_id": status_msg.message_id,
            "created": time.time(),
        }

        preferences = get_preferences(update.effective_user.id)
        keyboard = _build_format_buttons(
            status_msg.message_id,
            uhash,
            default_format=preferences.get("format", "video"),
            default_quality=preferences.get("quality", "best"),
        )

        if thumbnail:
            try:
                await status_msg.delete()
                sent = await update.message.reply_photo(
                    photo=thumbnail,
                    caption=caption,
                    parse_mode="MarkdownV2",
                    reply_markup=keyboard,
                )
                _state[key]["message_id"] = sent.message_id
                old_key = key
                key = _state_key(update.effective_chat.id, sent.message_id, uhash)
                _state[key] = _state.pop(old_key)
            except Exception:
                logger.exception("Failed to send thumbnail, falling back to text")
                sent = await update.message.reply_text(
                    caption, parse_mode="MarkdownV2", reply_markup=keyboard
                )
                _state[key]["message_id"] = sent.message_id
                old_key = key
                key = _state_key(update.effective_chat.id, sent.message_id, uhash)
                _state[key] = _state.pop(old_key)
        else:
            await status_msg.edit_text(caption, parse_mode="MarkdownV2", reply_markup=keyboard)


def _escape_md(text: str) -> str:
    special = r"_*[]()~`>#+-=|{}.!\\"
    return "".join(f"\\{c}" if c in special else c for c in str(text))


async def format_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _evict_stale()
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":")
    if len(parts) != 4:
        return
    _, msg_id_str, uhash, fmt = parts
    msg_id = int(msg_id_str)

    key = _state_key(query.message.chat_id, msg_id, uhash)
    entry = _state.get(key)
    if not entry:
        key = _state_key(query.message.chat_id, query.message.message_id, uhash)
        entry = _state.get(key)
    if not entry:
        await query.edit_message_text("Session expired. Please send the link again.")
        return

    if fmt == "back":
        preferences = get_preferences(entry["user_id"])
        keyboard = _build_format_buttons(
            query.message.message_id,
            uhash,
            default_format=preferences.get("format", "video"),
            default_quality=preferences.get("quality", "best"),
        )
        await query.edit_message_reply_markup(reply_markup=keyboard)
        return

    if fmt == "default":
        preferences = get_preferences(entry["user_id"])
        preferred_format = preferences.get("format", "video")
        preferred_quality = preferences.get("quality", "best")
        preferred_id = None
        if preferred_format == "video" and preferred_quality != "best":
            preferred_id = next(
                (
                    item.get("id")
                    for item in entry["info"].get("formats", [])
                    if str(item.get("height")) == preferred_quality
                ),
                None,
            )
        context.application.create_task(
            download_and_send(
                query,
                entry,
                format="audio" if preferred_format == "audio" else "video",
                format_id=preferred_id,
            ),
            name="reclip-default-download",
        )
        return

    if fmt == "audio":
        context.application.create_task(
            download_and_send(query, entry, format="audio", format_id=None),
            name="reclip-audio-download",
        )
    elif fmt == "video":
        formats = entry["info"].get("formats", [])
        if not formats:
            context.application.create_task(
                download_and_send(query, entry, format="video", format_id=None),
                name="reclip-video-download",
            )
            return

        keyboard = _build_quality_buttons(query.message.message_id, uhash, formats[:12])
        await query.edit_message_reply_markup(reply_markup=keyboard)


async def quality_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _evict_stale()
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":")
    if len(parts) != 4:
        return
    _, msg_id_str, uhash, format_id = parts
    msg_id = int(msg_id_str)

    key = _state_key(query.message.chat_id, msg_id, uhash)
    entry = _state.get(key)
    if not entry:
        key = _state_key(query.message.chat_id, query.message.message_id, uhash)
        entry = _state.get(key)
    if not entry:
        await query.edit_message_text("Session expired. Please send the link again.")
        return

    if format_id == "best":
        fid = None
    else:
        try:
            format_index = int(format_id)
            formats = entry["info"].get("formats", [])
            if format_index < 0 or format_index >= min(len(formats), 12):
                raise ValueError
            fid = formats[format_index].get("id")
            if not fid:
                raise ValueError
        except (TypeError, ValueError, IndexError):
            await _edit_safe(query.message, "Invalid quality selection. Please send the link again.")
            return
    context.application.create_task(
        download_and_send(query, entry, format="video", format_id=fid),
        name="reclip-quality-download",
    )


async def download_and_send(query, entry: dict, format: str, format_id: str | None):
    chat_id = query.message.chat_id
    message = query.message
    url = entry["url"]
    title = str(entry["info"].get("title") or "download")

    try:
        await message.edit_caption(caption="Starting download...") if message.photo else await message.edit_text("Starting download...")
    except Exception:
        pass

    try:
        job_id = await start_download(url, format, format_id, title)
    except ReclipServiceDown:
        await _edit_safe(message, "Download service temporarily unavailable.")
        _stats["errors"] += 1
        return
    except ReclipDownloadError as e:
        await _edit_safe(message, f"Download failed: {e}")
        _stats["errors"] += 1
        return
    except ReclipError as e:
        await _edit_safe(message, f"Error: {e}")
        _stats["errors"] += 1
        return

    try:
        await event_client.send_download_start(
            job_id=job_id,
            user_id=entry["user_id"],
            username=entry.get("username") or str(entry.get("user_id", "")),
            chat_id=chat_id,
            url=url,
            platform=entry["info"].get("extractor", "unknown"),
            format=format,
            quality=format_id or "best",
            title=title,
        )
    except Exception:
        pass

    file_path = None
    for _ in range(DOWNLOAD_POLL_ATTEMPTS):
        await asyncio.sleep(DOWNLOAD_POLL_INTERVAL)
        try:
            status = await poll_status(job_id)
        except ReclipServiceDown:
            await _edit_safe(message, "Download service temporarily unavailable.")
            _stats["errors"] += 1
            await event_client.send_download_error(job_id=job_id, error_message="Download service temporarily unavailable")
            return
        except ReclipError:
            continue

        st = status.get("status")
        if st == "done":
            file_path = status.get("file_path") or status.get("filename")
            video_meta = {
                "width": status.get("width"),
                "height": status.get("height"),
                "duration": status.get("duration"),
            }
            break
        elif st == "error":
            await _edit_safe(message, f"Error: {status.get('error', 'Unknown error')}")
            _stats["errors"] += 1
            await event_client.send_download_error(job_id=job_id, error_message=status.get("error", "Unknown error"))
            return
        else:
            progress = status.get("progress")
            if progress and isinstance(progress, dict) and progress.get("percent") is not None:
                text = f"Downloading... {progress['percent']}%"
                try:
                    await event_client.send_progress(
                        job_id=job_id,
                        percent=progress.get("percent"),
                        speed=progress.get("speed"),
                        eta=progress.get("eta"),
                        downloaded_bytes=progress.get("downloaded_bytes"),
                        total_bytes=progress.get("total_bytes"),
                    )
                except Exception:
                    pass
            else:
                text = "Downloading..."
            try:
                if message.photo:
                    await message.edit_caption(caption=text)
                else:
                    await message.edit_text(text)
            except Exception:
                pass

    if not file_path:
        await _edit_safe(message, "Download timed out.")
        _stats["errors"] += 1
        await event_client.send_download_error(job_id=job_id, error_message="Download timed out")
        return

    local_path = Path(DOWNLOADS_PATH) / Path(file_path).name
    if not local_path.exists():
        local_path = Path(file_path)
    if not local_path.exists():
        await _edit_safe(message, "File not found after download.")
        _stats["errors"] += 1
        await event_client.send_download_error(job_id=job_id, error_message="File not found after download")
        return

    file_size = local_path.stat().st_size

    async def upload_progress(sent_parts: int, total_parts: int):
        text = (
            "Sending original file to Telegram (large files may take a while)..."
            if sent_parts < total_parts
            else "Telegram accepted the file. Finalizing..."
        )
        await _edit_safe(message, text)

    try:
        upload_result = await send_download_file(
            query.message.chat,
            local_path,
            title=title,
            file_format=format,
            video_meta=video_meta,
            progress_callback=upload_progress,
        )
    except Exception as exc:
        logger.exception("Telegram upload failed")
        await _edit_safe(message, f"Telegram upload failed: {str(exc)[:500]}\nThe downloaded file was kept on the server.")
        _stats["errors"] += 1
        try:
            await event_client.send_download_error(job_id=job_id, error_message="Telegram upload failed")
        except Exception:
            pass
        return

    _stats["downloads"] += 1
    try:
        await event_client.send_download_done(
            job_id=job_id,
            file_size_bytes=file_size,
            duration_seconds=time.time() - entry["created"],
            filename=local_path.name,
            title=title,
            format=format,
            quality=format_id or "best",
        )
    except Exception:
        pass

    try:
        sent_text = _truncate_caption(f"Sent: {title}")
        if message.photo:
            await message.edit_caption(caption=sent_text)
        else:
            await message.edit_text(sent_text)
    except Exception:
        pass

    try:
        local_path.unlink()
    except Exception:
        logger.debug("Could not delete %s", local_path)


async def _edit_safe(message, text: str):
    try:
        if message.photo:
            await message.edit_caption(caption=text)
        else:
            await message.edit_text(text)
    except Exception:
        logger.debug("Failed to edit message with: %s", text)


def _owner_only(handler, owner_id: int):
    """Reject every update not sent by the configured owner account."""
    @wraps(handler)
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if user is None or user.id != owner_id:
            query = update.callback_query
            if query:
                try:
                    await query.answer("This is a private bot.", show_alert=True)
                except Exception:
                    pass
            return
        return await handler(update, context)
    return wrapped


def register_handlers(application, owner_id: int):
    application.add_handler(CommandHandler("start", _owner_only(cmd_start, owner_id)))
    application.add_handler(CommandHandler("help", _owner_only(cmd_help, owner_id)))
    application.add_handler(CommandHandler("platforms", _owner_only(cmd_platforms, owner_id)))
    application.add_handler(CommandHandler("stats", _owner_only(cmd_stats, owner_id)))
    application.add_handler(CommandHandler("settings", _owner_only(cmd_settings, owner_id)))
    application.add_handler(CommandHandler("setquality", _owner_only(cmd_setquality, owner_id)))
    application.add_handler(CommandHandler("setformat", _owner_only(cmd_setformat, owner_id)))
    application.add_handler(CommandHandler("mp3", _owner_only(cmd_mp3, owner_id)))
    application.add_handler(CommandHandler("mp4", _owner_only(cmd_mp4, owner_id)))
    application.add_handler(CommandHandler("best", _owner_only(cmd_best, owner_id)))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _owner_only(url_handler, owner_id)))
    application.add_handler(CallbackQueryHandler(_owner_only(format_callback, owner_id), pattern=r"^fmt:"))
    application.add_handler(CallbackQueryHandler(_owner_only(quality_callback, owner_id), pattern=r"^qty:"))
