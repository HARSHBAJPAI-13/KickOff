"""Sign in with Google.

The browser shows Google's own button. When the visitor picks an account, Google
hands the browser a signed ID token. The browser sends it here, we check it, and
we answer with Kickoff's normal session token, so the rest of the app is unchanged.

Setup: create an OAuth "Web application" client in Google Cloud and put its client
ID in the GOOGLE_CLIENT_ID environment variable. No client secret is needed.
Without GOOGLE_CLIENT_ID, Google login is simply switched off.
"""
import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import auth

router = APIRouter()


def client_id() -> str | None:
    return os.getenv("GOOGLE_CLIENT_ID") or None


def verify(credential: str, audience: str) -> dict:
    """Check Google's signature, expiry, issuer and that the token was made for OUR app."""
    from google.auth.transport import requests as grequests
    from google.oauth2 import id_token

    return id_token.verify_oauth2_token(credential, grequests.Request(), audience)


class GoogleBody(BaseModel):
    credential: str = Field(min_length=20, max_length=4096)


@router.get("/api/config")
def config():
    """Public settings the frontend needs (the client ID is not a secret)."""
    return {"google_client_id": client_id()}


@router.post("/api/auth/google")
def google_login(body: GoogleBody):
    cid = client_id()
    if not cid:
        raise HTTPException(503, "Google login is not set up on this server")
    try:
        claims = verify(body.credential, cid)
    except Exception:
        raise HTTPException(401, "Google sign-in failed. Please try again.")
    sub, email = claims.get("sub"), claims.get("email")
    if not sub or not email or claims.get("email_verified") not in (True, "true"):
        raise HTTPException(401, "Your Google email address is not verified")
    try:
        user = auth.login_with_google(sub, email, claims.get("name") or "")
    except auth.EmailTaken:
        raise HTTPException(409, "This email already belongs to another Google account")
    return {"token": auth.create_session(user["id"]), "user": user}