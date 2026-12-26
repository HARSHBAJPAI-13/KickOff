"""Accounts: password hashing, login sessions, brute-force protection.

Design choices (all standard library, no extra packages):
- Passwords are never stored. We store PBKDF2-HMAC-SHA256 hashes with a
  random salt per user and a high iteration count.
- Login creates a random session token. Only a SHA-256 hash of the token is
  stored, so a leaked database cannot be used to log in. Logging out deletes
  the session, so tokens can be revoked (unlike a plain JWT).
- Repeated failed logins are rate limited.
- One mailbox = one account (see emails.py), whether the person signs up with a
  password or with Google.
- Google sign-in: accounts made through Google (or linked to Google) have no usable
  password: their stored hash is a locked marker that never matches anything.
- Email verification (see verify.py): a password account can stay "pending" until the
  emailed code is entered.
"""
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from . import db
from .emails import canonical_email

ITERATIONS = 600_000
SESSION_DAYS = 30
MAX_FAVORITES = 30
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TS = "%Y-%m-%d %H:%M:%S"


class EmailTaken(Exception):
    pass


class NotVerified(Exception):
    """Right password, but the email address has not been confirmed with a code yet."""


LOCKED = "!"  # stored instead of a password hash: verify_password() can never match it


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iters, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


_dummy: str | None = None


def _dummy_hash() -> str:
    global _dummy
    if _dummy is None:
        _dummy = hash_password("not-a-real-password")
    return _dummy


# -------------------------------------------------------------------- users

def normalize_email(email: str) -> str | None:
    email = email.strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        return None
    return email


def public_user(row) -> dict:
    return {"id": row["id"], "email": row["email"], "name": row["name"]}


def create_user(email: str, name: str, password: str, verified: bool = True) -> dict:
    """verified=False creates a pending account that must confirm its email with a code.

    A pending (never confirmed) account does not block its mailbox: signing up again with that
    address replaces it. Only the real owner of the mailbox can finish verifying, so nobody can
    reserve someone else's address.
    """
    key = canonical_email(email)
    with db.connect() as c:
        c.execute(
            "DELETE FROM users WHERE (email_key = ? OR email = ?) AND email_verified = 0 AND google_sub IS NULL",
            (key, email),
        )
        try:
            new_id = c.insert(
                "INSERT INTO users (email, email_key, name, password_hash, email_verified) VALUES (?, ?, ?, ?, ?)",
                (email, key, name, hash_password(password), 1 if verified else 0),
            )
        except db.IntegrityError:
            raise EmailTaken()  # same address, or another spelling of the same mailbox
        return public_user(c.execute("SELECT * FROM users WHERE id = ?", (new_id,)).fetchone())


def login_with_google(sub: str, email: str, name: str) -> dict:
    """Find or create the user for a VERIFIED Google identity.

    - Known Google ID: that user.
    - Same mailbox as an existing account: link Google to it. Password sign-ups never verified the
      email, so the old password is switched off and old sessions are revoked. Otherwise someone
      could pre-register a victim's address with a password they know.
    - Otherwise: create a new account.
    """
    email = email.strip().lower()
    key = canonical_email(email)
    name = (name or "").strip()[:50] or email.split("@")[0]
    with db.connect() as c:
        row = c.execute("SELECT * FROM users WHERE google_sub = ?", (sub,)).fetchone()
        if row is None:
            row = c.execute("SELECT * FROM users WHERE email_key = ? OR email = ?", (key, email)).fetchone()
            if row is not None:
                if row["google_sub"] and row["google_sub"] != sub:
                    raise EmailTaken()  # that mailbox already belongs to a different Google account
                c.execute(
                    "UPDATE users SET google_sub = ?, password_hash = ?, email_verified = 1 WHERE id = ?",
                    (sub, LOCKED, row["id"]),  # Google has confirmed this mailbox
                )
                c.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
                c.execute("DELETE FROM email_codes WHERE user_id = ?", (row["id"],))
            else:
                new_id = c.insert(
                    "INSERT INTO users (email, email_key, google_sub, name, password_hash) VALUES (?, ?, ?, ?, ?)",
                    (email, key, sub, name, LOCKED),
                )
                row = c.execute("SELECT * FROM users WHERE id = ?", (new_id,)).fetchone()
        return public_user(row)


def authenticate(email: str, password: str) -> dict | None:
    with db.connect() as c:
        row = c.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if row is None:
        verify_password(password, _dummy_hash())  # same work whether or not the email exists
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    if not row["email_verified"]:
        raise NotVerified()
    return public_user(row)


# ----------------------------------------------------------------- sessions

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime(_TS)


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).strftime(_TS)
    with db.connect() as c:
        c.execute("DELETE FROM sessions WHERE expires_at <= ?", (_now(),))  # tidy up old ones
        c.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (_hash_token(token), user_id, expires),
        )
    return token


def user_for_token(token: str) -> dict | None:
    with db.connect() as c:
        row = c.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > ?",
            (_hash_token(token), _now()),
        ).fetchone()
    return public_user(row) if row else None


def delete_session(token: str) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))


# ------------------------------------------------- failed-login rate limiting

MAX_FAILURES = 8
WINDOW_SECONDS = 600
_failures: dict[str, deque] = defaultdict(deque)


def too_many_failures(key: str) -> bool:
    q = _failures[key]
    while q and time.time() - q[0] > WINDOW_SECONDS:
        q.popleft()
    return len(q) >= MAX_FAILURES


def record_failure(key: str) -> None:
    _failures[key].append(time.time())


def clear_failures(key: str) -> None:
    _failures.pop(key, None)