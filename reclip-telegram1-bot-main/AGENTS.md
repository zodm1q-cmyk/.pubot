# AGENTS.md — ReClip Personal Bot (Local Bot API edition)

## Project intent

Single-owner Telegram media downloader. Only the configured `OWNER_ID` may use the bot. Bot identity uses the BotFather `BOT_TOKEN`; the self-hosted Local Bot API server additionally requires application credentials `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` obtained from my.telegram.org. Do not use an MTProto user session or userbot account.

## Services

| Service | Purpose |
|---|---|
| `telegram-bot-api` | Official TDLib Local Bot API server in `--local` mode; provides 2000 MB uploads |
| `bot` | python-telegram-bot 22.8 owner-locked interface, upload client, progress and settings |
| `reclip` | Flask + yt-dlp + FFmpeg media extraction/download/post-processing |
| `dashboard` | FastAPI dashboard, authentication, download history and file management |

The Local Bot API server is not published to a host port. Keep it on the private Compose network.

## Required configuration

- `BOT_TOKEN`: token from @BotFather.
- `OWNER_ID`: positive numeric Telegram user ID allowlist.
- `TELEGRAM_API_ID` and `TELEGRAM_API_HASH`: required app credentials for the local Bot API server, from my.telegram.org.
- `DASHBOARD_PASSWORD`, `DASHBOARD_SECRET_KEY`, `DASHBOARD_EVENT_SECRET`: dashboard and internal event authentication.

Never commit these values.

## Local Bot API requirements

- `telegram-bot-api` runs with `TELEGRAM_LOCAL=1`.
- `bot/bot.py` must set `.base_url("http://telegram-bot-api:8081/bot")`, `.base_file_url("http://telegram-bot-api:8081/file/bot")`, and `.local_mode(True)`.
- `bot`, `reclip`, and `telegram-bot-api` must all mount the same named `downloads` volume at the exact same absolute path `/downloads`.
- The bot must pass absolute `Path` objects to `send_video` / `send_document`. Do not pass an open file handle for large files: `local_mode=True` should turn the path into a `file://` URI for the local server.
- Telegram documents a 2000 MB upload maximum in local mode. App default is 1900 MB; allowed configured range is 1–2000 MB.
- Before first switching from the hosted Bot API to a local server, run `docker compose run --rm --no-deps bot python migrate_to_local.py` exactly once per bot token. Stop any other bot polling instance first. The script calls hosted `logOut`; do not run it on normal restarts.

## Owner authorization

Every command, ordinary message handler and callback query is registered through `_owner_only` in `bot/handlers.py`. Keep this check around every newly added handler. Refuse startup if `OWNER_ID` is missing or invalid.

## Download flow

1. Owner sends URL(s).
2. Bot obtains metadata and shows title/platform/duration/thumbnail.
3. Owner chooses MP4/MP3 and quality.
4. ReClip downloads using yt-dlp and processes with FFmpeg.
5. Bot sends the completed file as one file via the Local Bot API server.
6. Lifecycle events are recorded in dashboard SQLite.

## Persistent data

- `downloads`: shared between reclip, bot, dashboard and telegram-bot-api at `/downloads`.
- `bot-state`: persistent owner preferences.
- `dashboard-data`: SQLite history.
- `telegram-bot-api-data`: Local Bot API server working directory.

Active ReClip Job metadata is memory-backed; a ReClip restart stops active downloads.

## Dashboard event contract

`bot/event_client.py` sends `download_start`, `download_progress`, `download_done` and `download_error`. Keep event names and database fields aligned.

## Tests

```bash
(cd bot && python -m pytest -q tests)
(cd dashboard && ADMIN_USER=admin ADMIN_PASSWORD=testpass123 SECRET_KEY=testing-secret-key-at-least-32-characters python -m pytest -q tests)
(cd reclip && python -m pytest -q tests)
python -m pytest -q .github/tests
python -m compileall -q bot dashboard reclip
```

GitHub Actions runs tests and builds the three app images. The Local Bot API image is a separately maintained upstream image pulled by Compose.

## Safety and maintainability

- Never expose port 8081 publicly; Local Bot API is internal-only in Compose.
- Do not expose ReClip's port 8899 publicly.
- Validate input URLs and formats before passing them to yt-dlp.
- Preserve the shared `/downloads` volume and its same-path mapping in all containers that need local file URI uploads.
- Keep concurrent-download and active-job limits.
- Keep dashboard file-management permissions and authentication intact.
