# ReClip Private Telegram Bot

A personal, single-owner Telegram media downloader. Send a supported media URL, inspect its metadata, choose MP4/MP3 and a quality, then receive the downloaded file in your private Telegram chat.

This edition is locked to one Telegram account and uses the **official self-hosted Local Bot API server** from Telegram's `tdlib/telegram-bot-api` project. Authentication to the bot still uses the BotFather `BOT_TOKEN`. The Local Bot API server additionally requires `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from `my.telegram.org`; these are application credentials for the Bot API server, not a user-bot token or an MTProto user session.

## Features retained

- yt-dlp based extraction across supported sites (the supported-site list changes as yt-dlp updates; not every website or protected/private item is guaranteed).
- Link metadata preview: title, platform, duration, uploader and thumbnail when available.
- Interactive MP4 / MP3 selection.
- Resolution/quality selection and best-quality option.
- Direct `/mp3`, `/mp4` and `/best` commands.
- Multiple URLs in one message.
- `/platforms`, `/settings`, `/setquality`, `/setformat`, `/stats` and `/help` commands.
- Download progress in Telegram and the dashboard.
- FFmpeg MP4 fast-start optimization and compatibility conversion for selected codecs.
- Concurrent download limits, timeouts and automatic file cleanup.
- Admin dashboard with download statistics, history, errors, charts and file management.
- Persistent owner preferences and dashboard history in Docker volumes.
- GitHub Actions CI for tests, Python compilation and Docker image builds.

## Telegram upload size

The hosted Bot API is limited to 50 MB per uploaded file. The self-hosted Local Bot API server, started with `--local`, supports uploads up to **2000 MB** and downloads without a file-size limit. This project uses the Local Bot API server and passes absolute file paths to it using `file://` URIs, avoiding a second multi-gigabyte copy through the bot process. The bot, downloader, and Local Bot API containers therefore share the same Docker volume at the same path (`/downloads`).

The default application limit is `TELEGRAM_UPLOAD_MAX_MB=1900` to leave headroom below Telegram's documented 2000 MB maximum. It can be raised to `2000` in Codespaces Secrets/Variables when needed. Files larger than the configured value are rejected with a clear message instead of failing after a long upload.

The Telegram Bot API server itself is the official TDLib project; the Docker image used here (`ghcr.io/gramiojs/telegram-bot-api`) is a community-maintained, multi-architecture packaging that tracks upstream. Official references: [Telegram Bot API local mode](https://core.telegram.org/bots/api#using-a-local-bot-api-server), [official TDLib Bot API server README](https://github.com/tdlib/telegram-bot-api#usage), and [python-telegram-bot local mode](https://docs.python-telegram-bot.org/en/stable/telegram.bot.html).

## What you need

- A GitHub repository containing this project.
- GitHub Codespaces. The included `.devcontainer/devcontainer.json` provisions Docker-in-Docker and forwards the private dashboard port.
- A bot token from [@BotFather](https://t.me/BotFather).
- `api_id` and `api_hash` from [my.telegram.org → API development tools](https://my.telegram.org/apps), required by the self-hosted Local Bot API server.
- Your numeric Telegram user ID. You can obtain it from a Telegram ID helper such as [@userinfobot](https://t.me/userinfobot). This is an allowlist ID, **not** an API ID or API hash.

## Configure GitHub Codespaces secrets

Add these Codespaces secrets and grant this repository access to them:

| Secret name | Value |
|---|---|
| `BOT_TOKEN` | Token from @BotFather |
| `OWNER_ID` | Your numeric Telegram user ID |
| `TELEGRAM_API_ID` | Application ID from my.telegram.org |
| `TELEGRAM_API_HASH` | Application hash from my.telegram.org |
| `DASHBOARD_PASSWORD` | A strong dashboard password |
| `DASHBOARD_SECRET_KEY` | A random secret of at least 32 characters |
| `DASHBOARD_EVENT_SECRET` | A separate random secret shared by bot and dashboard event API |

Optional secrets/variables:

- `DASHBOARD_PORT` (default `8080`)
- `DASHBOARD_BIND` (default `0.0.0.0`)
- `DASHBOARD_USER` (default `admin`)
- `COOKIE_SECURE` (`true` when the dashboard is served only over HTTPS)
- `MAX_CONCURRENT_DOWNLOADS` (default `2`)
- `MAX_ACTIVE_JOBS` (default `6`, caps the combined queued + running jobs to avoid unbounded worker threads)
- `DOWNLOAD_TIMEOUT` (default `900` seconds for the yt-dlp process)
- `DOWNLOAD_WAIT_TIMEOUT` (default `1800` seconds for the bot to wait for download plus FFmpeg processing)
- `DOWNLOAD_POLL_INTERVAL` (default `2` seconds)
- `TELEGRAM_UPLOAD_MAX_MB` (default `1900`, decimal MB; maximum `2000`)
- `TELEGRAM_UPLOAD_READ_TIMEOUT` (default `7200` seconds for large-file uploads)
- `TELEGRAM_API_VERBOSITY` (default `1`)

To add a Codespaces secret: GitHub profile → Settings → Codespaces → New secret. Give the secret access to this repository. A secret added after a Codespace has started is available after stopping and restarting that Codespace. See [GitHub's Codespaces secret documentation](https://docs.github.com/en/codespaces/managing-your-codespaces/managing-your-account-specific-secrets-for-github-codespaces).

Do not put the bot token in source code, commit it, or print it in terminal logs.

## Optional site login / HTTP 403 support

ReClip installs yt-dlp's `curl-cffi` extra and enables its generic-extractor browser impersonation by default. Some sites still require a signed-in session, fresh cookies, a current browser User-Agent, or an allowed proxy. This cannot bypass DRM, paid/private access rules, or every site's IP/anti-bot restrictions.

- For YouTube's `Sign in to confirm you're not a bot` response, export a fresh YouTube-only Netscape cookies file and place it at `secrets/cookies.txt` in the repository. The Compose service mounts `./secrets` read-only and reads the file at `/run/secrets/cookies.txt` by default.
- The cookie file is session authentication data. Never commit it, post it in chat, or add it to GitHub. The repository `.gitignore` excludes files in `secrets/`.
- yt-dlp's current YouTube guide recommends exporting only `youtube.com` cookies from a private/incognito session: sign in, open `https://www.youtube.com/robots.txt` in that same tab, export the cookies, then close the private session and do not reuse it in the browser. Account cookies carry account risk; use them only when needed. See the [official YouTube cookie instructions](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies).
- For a site that requires a particular browser identity, set `YT_DLP_USER_AGENT` to the full, current User-Agent from that same browser session. For an IP-based block, `YT_DLP_PROXY` can specify a proxy you are authorized to use. Cloudflare may require cookies and User-Agent from the same public IP as the downloader; a Codespaces IP may differ from your device.

The settings are optional and are applied to both the metadata lookup and the actual download. For the default cookie path, create the folder/file in Codespaces (the file itself must be a valid Netscape-format cookie export):

```bash
mkdir -p secrets
# Upload cookies.txt into the secrets/ folder using the Codespaces file explorer.
```

After adding or updating cookies or environment settings, recreate the ReClip service:

```bash
docker compose up -d --build reclip
```

## Run the actual bot in Codespaces

1. Push this project to your GitHub repository.
2. Select **Code → Codespaces → Create codespace on main** (or your working branch). The included dev-container config sets up Docker Compose and forwards port `8080`. If you already had a Codespace before adding `.devcontainer/devcontainer.json`, rebuild it so the configuration is applied.
3. Ensure the Codespaces secrets above are available. If newly added, stop and restart the Codespace.
4. Open the integrated terminal at the repository root and verify only that the required variables are present, without printing their values:

   ```bash
   test -n "$BOT_TOKEN" && echo "BOT_TOKEN is set"
   test -n "$OWNER_ID" && echo "OWNER_ID is set"
   test -n "$TELEGRAM_API_ID" && echo "TELEGRAM_API_ID is set"
   test -n "$TELEGRAM_API_HASH" && echo "TELEGRAM_API_HASH is set"
   test -n "$DASHBOARD_PASSWORD" && echo "DASHBOARD_PASSWORD is set"
   test -n "$DASHBOARD_SECRET_KEY" && echo "DASHBOARD_SECRET_KEY is set"
   test -n "$DASHBOARD_EVENT_SECRET" && echo "DASHBOARD_EVENT_SECRET is set"
   ```

5. Stop any previous version of the bot so it does not keep polling Telegram:

   ```bash
   docker compose down
   ```

6. **One-time migration before the first local-API start:** Telegram requires the bot to be logged out from the hosted Bot API before switching the bot to a local Bot API server. Run this once per bot token:

   ```bash
   docker compose build bot
   docker compose run --rm --no-deps bot python migrate_to_local.py
   ```

   The script intentionally contacts `https://api.telegram.org` and calls `logOut`. Do not run it on every restart; run it again only when migrating from another local Bot API server and after following Telegram's server-migration steps.

7. Build and start all services:

   ```bash
   docker compose up -d --build
   ```

8. Check service status:

   ```bash
   docker compose ps
   ```

9. Watch the bot log:

   ```bash
   docker compose logs -f bot
   ```

10. Open Telegram, find your bot and send `/start`. The bot ignores every Telegram user whose numeric ID is not exactly `OWNER_ID`.
11. In Codespaces, open the **Ports** tab and open port `8080` to view the dashboard. Sign in with `DASHBOARD_USER` (default `admin`) and `DASHBOARD_PASSWORD`.

### Stop the containers

```bash
docker compose down
```

This keeps named Docker volumes, so preferences, dashboard history and downloaded files are preserved. To remove the data permanently as well, use `docker compose down -v` — do this only when you really want to erase it.

## Run GitHub Actions tests

The `.github/workflows/ci.yml` workflow runs on pushes, pull requests and manual dispatch. It does not need your Telegram credentials and does not start a permanently running Telegram bot. It runs the unit tests and builds the three Docker images.

Open the **Actions** tab in GitHub and select **ReClip CI** to view the results. A GitHub Actions runner is temporary; it is for CI, not for keeping a bot online 24/7. The actual Telegram bot runs inside the Codespace only while that Codespace is running.

## Architecture

```text
Telegram user (OWNER_ID allowlist)
                 │ updates / commands
                 ▼
       Local Telegram Bot API Server
          ▲              │
          │ file://      │ HTTP API
          │ /downloads   ▼
       bot (python-telegram-bot)
          │              │
          │ HTTP         │ HTTP events
          ▼              ▼
      reclip (Flask)   dashboard (FastAPI)
      yt-dlp/FFmpeg       │
          │               ▼
          ▼             SQLite
     downloads volume
```

Services:

- `telegram-bot-api`: the Local Bot API server; configured with `TELEGRAM_API_ID` and `TELEGRAM_API_HASH`, and kept private on the Compose network.
- `bot`: owner-locked Telegram interface. It uses `local_mode=True` and sends absolute `/downloads/...` paths to the Local Bot API server.
- `reclip`: yt-dlp extraction/download and FFmpeg processing. It is not published to a host port by default.
- `dashboard`: password-protected management panel.

Persistent Docker volumes:

- `downloads`: temporary media files.
- `bot-state`: saved quality/format preferences.
- `dashboard-data`: download history and dashboard database.
- `telegram-bot-api-data`: Local Bot API server working state.

## Useful commands

```bash
# Current service status
docker compose ps

# Bot logs
docker compose logs -f bot

# Local Bot API logs
docker compose logs -f telegram-bot-api

# Downloader logs
docker compose logs -f reclip

# Dashboard logs
docker compose logs -f dashboard

# Rebuild after changing source
docker compose up -d --build

# Restart only the bot
docker compose restart bot
```

## Local development

The Local Bot API container uses a community-maintained image of the official TDLib server source (`ghcr.io/gramiojs/telegram-bot-api`); it is pulled from GHCR and is not one of the three app images built by this repository. The simplest supported full-stack test is Docker Compose. If running services individually, start ReClip first and set `RECLIP_URL`, `DOWNLOADS_PATH`, `BOT_TOKEN`, `OWNER_ID` and `BOT_STATE_PATH` for the bot process. Set `TELEGRAM_API_BASE_URL=http://localhost:8081/bot` and `TELEGRAM_FILE_BASE_URL=http://localhost:8081/file/bot` when running the bot process outside Docker. Keep `.local_mode(True)` enabled and ensure the Bot API server can access the same absolute download paths.

## Limitations

- This app cannot bypass DRM, paid access, private content restrictions or every site's anti-bot controls. yt-dlp support varies by extractor and site changes.
- Downloads and current job status are in memory on the ReClip process. A ReClip restart stops active downloads; the completed download history remains stored in the dashboard database.
- The Local Bot API server documents a maximum upload size of 2000 MB. The application defaults to 1900 MB for safety; actual throughput also depends on the Codespace/VPS disk capacity and network.
- The first transition from Telegram's hosted Bot API requires a one-time `logOut` call using `python migrate_to_local.py` (see setup instructions).
- GitHub Codespaces can stop or expire, so it is for testing rather than 24/7 hosting.

## License and credits

Retains the upstream project structure and uses yt-dlp, FFmpeg, python-telegram-bot, Flask and FastAPI. Refer to upstream licenses for bundled/dependent components.
