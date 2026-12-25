"""Telegram bot entry point. Uses Telegram's self-hosted Local Bot API."""
import logging
import os

from telegram import BotCommand
from telegram.ext import ApplicationBuilder

from cleanup import cleanup_loop
from handlers import register_handlers
from preferences import initialize_preferences
from reclip_client import close_client as close_reclip_client

logging.basicConfig(
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
)
logger = logging.getLogger(__name__)


def _required_owner_id() -> int:
    raw = os.environ.get("OWNER_ID", "").strip()
    try:
        owner_id = int(raw)
        if owner_id <= 0:
            raise ValueError
        return owner_id
    except ValueError:
        logger.error("OWNER_ID must be your positive numeric Telegram user ID")
        raise SystemExit(2)


def main() -> None:
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        logger.error("BOT_TOKEN environment variable is required (get it from @BotFather)")
        raise SystemExit(2)

    owner_id = _required_owner_id()
    initialize_preferences()

    async def post_init(app):
        app.create_task(cleanup_loop(), name="download-cleanup")
        await app.bot.set_my_commands(
            [
                BotCommand("start", "Start the private bot"),
                BotCommand("help", "Help and commands"),
                BotCommand("mp3", "Download as MP3"),
                BotCommand("mp4", "Download best quality MP4"),
                BotCommand("best", "Best available quality"),
                BotCommand("platforms", "Supported platforms"),
                BotCommand("settings", "Your preferences"),
                BotCommand("setquality", "Set default quality"),
                BotCommand("setformat", "Set default format"),
                BotCommand("stats", "Bot statistics"),
            ]
        )
        logger.info("Private ReClip bot is ready for owner Telegram ID %s", owner_id)

    async def post_shutdown(app):
        await close_reclip_client()

    api_base_url = os.environ.get(
        "TELEGRAM_API_BASE_URL", "http://telegram-bot-api:8081/bot"
    ).rstrip("/")
    file_base_url = os.environ.get(
        "TELEGRAM_FILE_BASE_URL", "http://telegram-bot-api:8081/file/bot"
    ).rstrip("/")

    # local_mode=True is essential: it makes python-telegram-bot send a file://
    # URI for Path objects. The Local Bot API container can then read the file
    # from the shared /downloads volume rather than receiving it through the
    # bot container's multipart stream.
    application = (
        ApplicationBuilder()
        .token(token)
        .base_url(api_base_url)
        .base_file_url(file_base_url)
        .local_mode(True)
        .connect_timeout(30)
        .read_timeout(float(os.environ.get("TELEGRAM_API_READ_TIMEOUT", "7200")))
        .write_timeout(300)
        .pool_timeout(30)
        .connection_pool_size(8)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    register_handlers(application, owner_id=owner_id)

    application.run_polling(
        allowed_updates=["message", "callback_query"],
        drop_pending_updates=False,
    )


if __name__ == "__main__":
    main()
