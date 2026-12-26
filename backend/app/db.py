"""Storage for users, login sessions and favourite teams.

Two backends, same code everywhere else:
- PostgreSQL when DATABASE_URL is set (use this when hosting: the data survives restarts).
- SQLite otherwise (default: backend/kickoff.db, or DATABASE_PATH), created on first use.
  Older SQLite files are upgraded automatically (see _migrate).

Callers use `with db.connect() as c:` and write SQL with `?` placeholders. Rows work like
tuples AND like dicts (row["email"], dict(row)). Use c.insert(...) to get a new row's id and
catch db.IntegrityError for unique-constraint clashes.
"""
import atexit
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .emails import canonical_email

try:  # only needed (and only used) when DATABASE_URL is set
    import psycopg
    from psycopg_pool import ConnectionPool
except ImportError:  # pragma: no cover
    psycopg = None
    ConnectionPool = None

IntegrityError = (sqlite3.IntegrityError, psycopg.errors.IntegrityError) if psycopg else (sqlite3.IntegrityError,)

_DEFAULT_PATH = Path(__file__).resolve().parent.parent / "kickoff.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    email_key     TEXT,
    google_sub    TEXT,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_codes (
    user_id    INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code_hash  TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    sent_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    team_id    TEXT NOT NULL,
    team_name  TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, team_id)
);
"""

_NOW_TEXT = "to_char(now() at time zone 'utc', 'YYYY-MM-DD HH24:MI:SS')"

PG_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    email_key     TEXT UNIQUE,
    google_sub    TEXT UNIQUE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT ({_NOW_TEXT})
);
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified INTEGER NOT NULL DEFAULT 1;
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_codes (
    user_id    BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code_hash  TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    sent_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    team_id    TEXT NOT NULL,
    team_name  TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT ({_NOW_TEXT}),
    PRIMARY KEY (user_id, team_id)
);
"""

_ready: set[str] = set()
_pools: dict[str, "ConnectionPool"] = {}


def close_pools() -> None:
    """Close PostgreSQL connections (called when the app shuts down)."""
    for pool in _pools.values():
        pool.close()
    _pools.clear()
    _ready.clear()


atexit.register(close_pools)


def database_url() -> str | None:
    return os.getenv("DATABASE_URL") or None


class _Row(tuple):
    """A result row that works as a tuple (a, b = row) and by column name (row["a"], dict(row))."""

    def __new__(cls, values, names):
        row = super().__new__(cls, values)
        row._names = names
        return row

    def __getitem__(self, key):
        if isinstance(key, str):
            return tuple.__getitem__(self, self._names.index(key))
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._names)


def _row_factory(cursor):
    names = [d.name for d in cursor.description] if cursor.description else []
    return lambda values: _Row(values, names)


class _SqliteConn:
    def __init__(self, conn):
        self._c = conn

    def execute(self, sql, params=()):
        return self._c.execute(sql, params)

    def insert(self, sql, params=()):
        return self._c.execute(sql, params).lastrowid


class _PgConn:
    def __init__(self, conn):
        self._c = conn

    def execute(self, sql, params=()):
        return self._c.execute(sql.replace("?", "%s"), params)

    def insert(self, sql, params=()):
        return self._c.execute(sql.replace("?", "%s") + " RETURNING id", params).fetchone()[0]


def _pool(url: str) -> "ConnectionPool":
    if psycopg is None:
        raise RuntimeError("DATABASE_URL is set but psycopg is not installed (pip install -r requirements.txt)")
    pool = _pools.get(url)
    if pool is None:
        pool = ConnectionPool(
            url,
            min_size=1,
            max_size=5,
            open=True,
            check=ConnectionPool.check_connection,  # drop connections the host closed while idle
            kwargs={"row_factory": _row_factory, "prepare_threshold": None},  # safe behind PgBouncer
        )
        _pools[url] = pool
    if url not in _ready:
        with pool.connection() as conn:
            conn.execute(PG_SCHEMA)
        _ready.add(url)
    return pool


def db_path() -> str:
    return os.getenv("DATABASE_PATH") or str(_DEFAULT_PATH)


def _migrate(conn: sqlite3.Connection) -> None:
    """Upgrade a database created by an older version of Kickoff."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "email_key" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN email_key TEXT")
    if "google_sub" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
    if "email_verified" not in cols:  # accounts made before verification existed count as verified
        conn.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1")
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
    """One short-lived connection per use; commits on success, rolls back on error."""
    url = database_url()
    if url:
        with _pool(url).connection() as conn:  # commits on success, rolls back on error
            yield _PgConn(conn)
        return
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
        yield _SqliteConn(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()