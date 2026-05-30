from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import current_app, g


def init_app(app: Any) -> None:
    app.teardown_appcontext(close_db)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        database_path: Path = current_app.config["SETTINGS"].database_path
        database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        g.db = connection
    return g.db


def close_db(exception: BaseException | None = None) -> None:
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db() -> None:
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS search_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mode TEXT NOT NULL,
            index_name TEXT NOT NULL,
            query_text TEXT NOT NULL,
            usage_count INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(mode, index_name, query_text)
        );

        CREATE INDEX IF NOT EXISTS idx_search_history_updated_at
            ON search_history(updated_at DESC);

        CREATE TABLE IF NOT EXISTS auth_sessions (
            token TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            password TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_auth_sessions_last_seen_at
            ON auth_sessions(last_seen_at DESC);
        """
    )
    db.commit()


def record_search(mode: str, index_name: str, query_text: str) -> None:
    now = utc_now()
    get_db().execute(
        """
        INSERT INTO search_history (mode, index_name, query_text, usage_count, created_at, updated_at)
        VALUES (?, ?, ?, 1, ?, ?)
        ON CONFLICT(mode, index_name, query_text) DO UPDATE SET
            usage_count = usage_count + 1,
            updated_at = excluded.updated_at
        """,
        (mode, index_name, query_text, now, now),
    )
    get_db().commit()


def get_history(limit: int) -> list[dict[str, Any]]:
    rows = get_db().execute(
        """
        SELECT mode, index_name, query_text, usage_count, created_at, updated_at
        FROM search_history
        WHERE mode = 'plain'
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def create_auth_session(username: str, password: str) -> str:
    token = secrets.token_urlsafe(32)
    now = utc_now()
    get_db().execute(
        """
        INSERT INTO auth_sessions (token, username, password, created_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (token, username, password, now, now),
    )
    get_db().commit()
    return token


def get_auth_session(token: str) -> dict[str, str] | None:
    row = get_db().execute(
        """
        SELECT username, password
        FROM auth_sessions
        WHERE token = ?
        """,
        (token,),
    ).fetchone()
    return dict(row) if row is not None else None


def touch_auth_session(token: str) -> None:
    get_db().execute(
        """
        UPDATE auth_sessions
        SET last_seen_at = ?
        WHERE token = ?
        """,
        (utc_now(), token),
    )
    get_db().commit()


def delete_auth_session(token: str) -> None:
    get_db().execute("DELETE FROM auth_sessions WHERE token = ?", (token,))
    get_db().commit()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
