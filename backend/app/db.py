"""SQLite storage for users, login sessions and favourite teams.

Uses only Python's standard library. The database file is created
automatically on first use (default: backend/kickoff.db, or DATABASE_PATH).
Older database files are upgraded automatically (see _migrate).
"""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .emails import canonical_email

_DEFAULT_PATH = Path(__file__).resolve().parent.parent / "kickoff.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    email_key     TEXT,
    google_sub    TEXT,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    team_id    TEXT NOT NULL,
    team_name  TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, team_id)
);
"""

_ready: set[str] = set()


def db_path() -> str:
    return os.getenv("DATABASE_PATH") or str(_DEFAULT_PATH)


def _migrate(conn: sqlite3.Connection) -> None:
    """Upgrade a database created by an older version of Kickoff."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "email_key" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN email_key TEXT")
    if "google_sub" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
    # Fill in the canonical key for existing accounts. If two old accounts turn out to be the
    # same mailbox, the older one keeps the key and the newer one is left without (still works).
    taken = {r[0] for r in conn.execute("SELECT email_key FROM users WHERE email_key IS NOT NULL")}
    for uid, email in conn.execute("SELECT id, email FROM users WHERE email_key IS NULL ORDER BY id").fetchall():
        key = canonical_email(email)
        if key not in taken:
            conn.execute("UPDATE users SET email_key = ? WHERE id = ?", (key, uid))
            taken.add(key)
    # NULLs are allowed more than once in a unique index, so accounts without a key do not clash.
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email_key ON users(email_key)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_google_sub ON users(google_sub)")


@contextmanager
def connect():
    """One short-lived connection per use; commits on success."""
    path = db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path not in _ready:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()
        _ready.add(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()