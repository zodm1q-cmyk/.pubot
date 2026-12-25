"""Small persistent store for the single owner's bot preferences."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def _db_path() -> Path:
    return Path(os.environ.get("BOT_STATE_PATH", "/data/bot_state.db"))


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def _session() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize_preferences() -> None:
    with _session() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS preferences (
                user_id INTEGER PRIMARY KEY,
                quality TEXT NOT NULL DEFAULT 'best',
                format TEXT NOT NULL DEFAULT 'video',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def get_preferences(user_id: int) -> dict[str, Any]:
    with _session() as conn:
        row = conn.execute(
            "SELECT quality, format FROM preferences WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
    if row is None:
        return {"quality": "best", "format": "video"}
    return {"quality": row[0], "format": row[1]}


def set_preference(user_id: int, key: str, value: str) -> None:
    if key not in {"quality", "format"}:
        raise ValueError(f"Unsupported preference: {key}")
    with _session() as conn:
        conn.execute(
            """
            INSERT INTO preferences (user_id, quality, format)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                quality = CASE WHEN ? = 'quality' THEN excluded.quality ELSE preferences.quality END,
                format = CASE WHEN ? = 'format' THEN excluded.format ELSE preferences.format END,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                int(user_id),
                value if key == "quality" else "best",
                value if key == "format" else "video",
                key,
                key,
            ),
        )
