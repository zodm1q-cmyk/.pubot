"""One-time migration: deregister the bot from Telegram's hosted Bot API.

Run this once before the first start against the Local Bot API server:
    docker compose run --rm --no-deps bot python migrate_to_local.py

Do not run while another copy of this bot is polling. This script deliberately
uses python-telegram-bot's default hosted endpoint, not the local API URL.
"""

from __future__ import annotations

import asyncio
import os
import sys

from telegram import Bot
from telegram.error import TelegramError


async def migrate() -> None:
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN is missing; add it to Codespaces Secrets.")

    bot = Bot(token=token)  # Default base_url intentionally targets api.telegram.org.
    await bot.initialize()
    try:
        logged_out = await bot.log_out()
        if logged_out is not True:
            raise RuntimeError("Telegram did not confirm the cloud Bot API logout")
    finally:
        await bot.shutdown()

    print("Success: the bot was logged out from Telegram's hosted Bot API.")
    print("You can now start it against the Local Bot API server.")


def main() -> None:
    try:
        asyncio.run(migrate())
    except TelegramError as exc:
        print(f"Migration failed: {exc}", file=sys.stderr)
        print("Do not start local polling until this migration succeeds.", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
