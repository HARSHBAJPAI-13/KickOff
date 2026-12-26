"""Email verification with a 6-digit code.

Sign-up creates a pending account and emails a code; the account can log in only after the
code is entered. Google accounts skip this (Google has already verified the address).

Switched on when BREVO_API_KEY is set (real emails through Brevo's HTTPS API; MAIL_FROM must be a
sender you verified in Brevo), or with EMAIL_VERIFICATION=console, which prints the code in the
server log instead of sending it (for testing on your own computer). With neither, verification
is off and sign-up works as before.

Safety: codes are stored hashed, expire after 10 minutes, allow 5 wrong tries, and a new code
can be requested once a minute. Sending is limited per visitor so the form cannot be used to
spam other people's mailboxes.
"""
import hashlib
import hmac
import logging
import os
import secrets
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import auth, db

log = logging.getLogger("kickoff.mail")
router = APIRouter()

CODE_MINUTES = 10
MAX_TRIES = 5
RESEND_SECONDS = 60
MAX_SENDS_PER_HOUR = 10  # per visitor (IP address)
_sends: dict[str, deque] = defaultdict(deque)


def enabled() -> bool:
    return bool(os.getenv("BREVO_API_KEY")) or os.getenv("EMAIL_VERIFICATION", "").lower() == "console"


def _hash(user_id: int, code: str) -> str:
    return hashlib.sha256(f"{user_id}:{code}".encode()).hexdigest()


def _parse(ts: str) -> datetime:
    return datetime.strptime(ts, auth._TS).replace(tzinfo=timezone.utc)


def check_rate(request: Request) -> None:
    ip = request.client.host if request.client else "?"
    q = _sends[ip]
    now = datetime.now(timezone.utc).timestamp()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= MAX_SENDS_PER_HOUR:
        raise HTTPException(429, "Too many verification emails. Try again later.")
    q.append(now)


def deliver(email: str, code: str) -> bool:
    """Send the code. Returns False if it could not be sent."""
    key = os.getenv("BREVO_API_KEY")
    if not key:  # console mode
        print(f"[kickoff] verification code for {email}: {code}", flush=True)
        return True
    sender = os.getenv("MAIL_FROM")
    if not sender:
        log.error("MAIL_FROM is not set, cannot send verification emails")
        return False
    try:
        r = httpx.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": key, "accept": "application/json"},
            json={
                "sender": {"name": os.getenv("MAIL_FROM_NAME", "Kickoff"), "email": sender},
                "to": [{"email": email}],
                "subject": f"Your Kickoff code: {code}",
                "textContent": (
                    f"Your Kickoff verification code is {code}.\n\n"
                    f"It expires in {CODE_MINUTES} minutes. If you did not sign up, ignore this email."
                ),
                "htmlContent": (
                    "<p>Your Kickoff verification code is</p>"
                    f"<p style='font-size:28px;letter-spacing:6px'><b>{code}</b></p>"
                    f"<p>It expires in {CODE_MINUTES} minutes. If you did not sign up, ignore this email.</p>"
                ),
            },
            timeout=10,
        )
        r.raise_for_status()
        return True
    except Exception as exc:
        log.error("Sending the verification email failed: %s", exc)
        return False


def start(user_id: int, email: str) -> bool:
    """Make a fresh code (replacing any old one) and email it."""
    code = f"{secrets.randbelow(10**6):06d}"
    now = datetime.now(timezone.utc)
    with db.connect() as c:
        c.execute("DELETE FROM email_codes WHERE user_id = ?", (user_id,))
        c.execute(
            "INSERT INTO email_codes (user_id, code_hash, expires_at, attempts, sent_at) VALUES (?, ?, ?, 0, ?)",
            (
                user_id,
                _hash(user_id, code),
                (now + timedelta(minutes=CODE_MINUTES)).strftime(auth._TS),
                now.strftime(auth._TS),
            ),
        )
    return deliver(email, code)


class VerifyBody(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(min_length=4, max_length=10)


class EmailBody(BaseModel):
    email: str = Field(max_length=254)


@router.post("/api/auth/verify")
def verify_email(body: VerifyBody):
    email = body.email.strip().lower()
    code = body.code.strip()
    problem = None
    user = None
    with db.connect() as c:
        row = c.execute(
            "SELECT u.id, u.email, u.name, u.email_verified, k.code_hash, k.expires_at, k.attempts "
            "FROM users u LEFT JOIN email_codes k ON k.user_id = u.id WHERE u.email = ?",
            (email,),
        ).fetchone()
        if row is None or row["code_hash"] is None:
            problem = (400, "That code is wrong or has expired. Request a new one.")
        elif row["email_verified"]:
            problem = (400, "This email is already verified. Please log in.")
        elif _parse(row["expires_at"]) < datetime.now(timezone.utc):
            c.execute("DELETE FROM email_codes WHERE user_id = ?", (row["id"],))
            problem = (400, "That code has expired. Request a new one.")
        elif hmac.compare_digest(_hash(row["id"], code), row["code_hash"]):
            c.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (row["id"],))
            c.execute("DELETE FROM email_codes WHERE user_id = ?", (row["id"],))
            user = auth.public_user(row)
        elif row["attempts"] + 1 >= MAX_TRIES:
            c.execute("DELETE FROM email_codes WHERE user_id = ?", (row["id"],))
            problem = (400, "Too many wrong tries. Request a new code.")
        else:
            c.execute("UPDATE email_codes SET attempts = attempts + 1 WHERE user_id = ?", (row["id"],))
            problem = (400, "That code is not correct.")
    # raised only after the with-block, so the counters above are saved instead of rolled back
    if problem:
        raise HTTPException(*problem)
    return {"token": auth.create_session(user["id"]), "user": user}


@router.post("/api/auth/resend")
def resend(body: EmailBody, request: Request):
    """Send a new code. Always answers ok, so it cannot be used to find out who has an account."""
    if not enabled():
        raise HTTPException(404, "Not found")
    check_rate(request)
    email = body.email.strip().lower()
    with db.connect() as c:
        row = c.execute(
            "SELECT u.id, u.email, u.email_verified, k.sent_at FROM users u "
            "LEFT JOIN email_codes k ON k.user_id = u.id WHERE u.email = ?",
            (email,),
        ).fetchone()
    if row and not row["email_verified"]:
        waited = (datetime.now(timezone.utc) - _parse(row["sent_at"])).total_seconds() if row["sent_at"] else 999
        if waited >= RESEND_SECONDS:
            start(row["id"], row["email"])
    return {"ok": True}