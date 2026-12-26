import os
import re
from datetime import date
from pathlib import Path
from . import auth, day, db, google_login, live, provider, static, verify  # noqa: E402  (after load_dotenv so env is ready)
import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

load_dotenv()

from . import auth, day, db, google_login, live, provider, static  # noqa: E402  (after load_dotenv so env is ready)

app = FastAPI(title="Kickoff API", version="0.7.0")

origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

_SAFE_ID = re.compile(r"^[A-Za-z0-9-]+$")


def _safe_id(value: str) -> str:
    """IDs end up in upstream URLs, so only allow plain letters, digits, dashes."""
    if not _SAFE_ID.match(value):
        raise HTTPException(404, "Not found")
    return value


def _valid_day(day: str) -> str:
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    return day


@app.exception_handler(httpx.HTTPStatusError)
async def upstream_error(_, exc: httpx.HTTPStatusError):
    from fastapi.responses import JSONResponse

    status = exc.response.status_code
    code = status if status in (404, 429) else 502
    return JSONResponse({"detail": "Upstream data provider error"}, status_code=code)


@app.exception_handler(provider.RateLimited)
async def rate_limited(_, exc: provider.RateLimited):
    from fastapi.responses import JSONResponse

    return JSONResponse({"detail": "Rate limit reached"}, status_code=429)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "demo_mode": provider.using_demo(),
        "storage": "postgres" if db.database_url() else "sqlite",
    }


@app.get("/api/leagues")
async def leagues():
    return await provider.get_leagues()


@app.get("/api/leagues/{code}/standings")
async def standings(code: str):
    code = code.upper()
    if code not in {l["code"] for l in provider.LEAGUES}:
        raise HTTPException(404, "Unknown league")
    return await provider.get_standings(code)


@app.get("/api/matches")
async def matches(
    league: str = Query(..., description="League code, e.g. PL"),
    date_: str = Query(default_factory=lambda: date.today().isoformat(), alias="date"),
):
    league = league.upper()
    if league not in {l["code"] for l in provider.LEAGUES}:
        raise HTTPException(404, "Unknown league")
    return await provider.get_matches(league, _valid_day(date_))


@app.get("/api/matches/{match_id}")
async def match(match_id: str):
    result = await provider.get_match(_safe_id(match_id))
    if result is None:
        raise HTTPException(404, "Match not found")
    return result


@app.get("/api/teams/{team_id}")
async def team(team_id: str):
    result = await provider.get_team(_safe_id(team_id))
    if result is None:
        raise HTTPException(404, "Team not found")
    return result


@app.get("/api/matches/{match_id}/prediction")
async def prediction(match_id: str):
    result = await provider.get_prediction(_safe_id(match_id))
    if result is None:
        raise HTTPException(404, "No prediction available for this match")
    return result


@app.get("/api/leagues/{code}/model")
async def league_model(code: str):
    code = code.upper()
    if code not in provider.MODEL_COMPETITIONS:
        raise HTTPException(404, "No model for this competition")
    return await provider.get_model_report(code)


@app.get("/api/competitions/{code}/overview")
async def overview(code: str):
    code = code.upper()
    if code not in {l["code"] for l in provider.LEAGUES}:
        raise HTTPException(404, "Unknown competition")
    return await provider.get_competition_overview(code)


# ------------------------------------------------------------ live (SSE) streams

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",  # tell nginx not to buffer the stream
}


def _check_capacity() -> None:
    if live.active_streams() >= live.MAX_STREAMS:
        raise HTTPException(503, "Too many live connections. Try again shortly.")


@app.get("/api/stream/matches")
async def stream_matches(
    request: Request,
    league: str = Query(...),
    date_: str = Query(default_factory=lambda: date.today().isoformat(), alias="date"),
):
    """Live match list for one competition and day (Server-Sent Events)."""
    league = league.upper()
    if league not in {l["code"] for l in provider.LEAGUES}:
        raise HTTPException(404, "Unknown league")
    day = _valid_day(date_)
    _check_capacity()
    # First fetch happens here so problems (rate limit, upstream error) become a
    # normal HTTP error; the browser then falls back to plain polling.
    first = await provider.get_matches(league, day)
    return StreamingResponse(
        live.event_stream(
            first, lambda: provider.get_matches(league, day), request.is_disconnected, live.list_changes
        ),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@app.get("/api/stream/matches/{match_id}")
async def stream_match(match_id: str, request: Request):
    """Live updates for one match. Ends by itself once the match is finished."""
    match_id = _safe_id(match_id)
    _check_capacity()
    first = await provider.get_match(match_id)
    if first is None:
        raise HTTPException(404, "Match not found")
    return StreamingResponse(
        live.event_stream(
            first,
            lambda: provider.get_match(match_id),
            request.is_disconnected,
            live.match_changes,
            stop_when=live.is_final,
        ),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


# ------------------------------------------------------- accounts + favourites

class SignupBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=50)


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class FavoriteBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)


def _bearer(authorization: str | None) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def current_user(authorization: str | None = Header(default=None)) -> dict:
    token = _bearer(authorization)
    user = auth.user_for_token(token) if token else None
    if not user:
        raise HTTPException(401, "Please log in")
    return user


@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupBody, request: Request):
    email = auth.normalize_email(body.email)
    if email is None:
        raise HTTPException(422, "Enter a valid email address")
    name = (body.name or "").strip() or email.split("@")[0]
    need_code = verify.enabled()
    if need_code:
        verify.check_rate(request)
    try:
        user = auth.create_user(email, name, body.password, verified=not need_code)
    except auth.EmailTaken:
        raise HTTPException(409, "An account with this email already exists")
    if need_code:  # no login yet: the visitor must enter the emailed code first
        sent = verify.start(user["id"], user["email"])
        return {"verify": True, "email": user["email"], "sent": sent}
    return {"token": auth.create_session(user["id"]), "user": user}

@app.post("/api/auth/login")
def login(body: LoginBody, request: Request):
    email = body.email.strip().lower()
    key = f"{request.client.host if request.client else '?'}:{email}"
    if auth.too_many_failures(key):
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.")
    try:
        user = auth.authenticate(email, body.password)
    except auth.NotVerified:
        auth.clear_failures(key)
        raise HTTPException(403, "Please verify your email first. We can send you a new code.")
    if not user:
        auth.record_failure(key)
        raise HTTPException(401, "Invalid email or password")
    auth.clear_failures(key)
    return {"token": auth.create_session(user["id"]), "user": user}


@app.post("/api/auth/logout")
def logout(authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token:
        auth.delete_session(token)
    return {"ok": True}


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    return user


@app.get("/api/favorites")
def list_favorites(user: dict = Depends(current_user)):
    with db.connect() as c:
        rows = c.execute(
            "SELECT team_id, team_name FROM favorites WHERE user_id = ? ORDER BY created_at, team_name",
            (user["id"],),
        ).fetchall()
    return [dict(r) for r in rows]


@app.put("/api/favorites/{team_id}")
def add_favorite(team_id: str, body: FavoriteBody, user: dict = Depends(current_user)):
    _safe_id(team_id)
    with db.connect() as c:
        exists = c.execute(
            "SELECT 1 FROM favorites WHERE user_id = ? AND team_id = ?", (user["id"], team_id)
        ).fetchone()
        if not exists:
            (count,) = c.execute(
                "SELECT COUNT(*) FROM favorites WHERE user_id = ?", (user["id"],)
            ).fetchone()
            if count >= auth.MAX_FAVORITES:
                raise HTTPException(400, f"You can follow up to {auth.MAX_FAVORITES} teams")
        c.execute(
            "INSERT INTO favorites (user_id, team_id, team_name) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, team_id) DO UPDATE SET team_name = excluded.team_name",
            (user["id"], team_id, body.name.strip()),
        )
    return {"ok": True}


@app.delete("/api/favorites/{team_id}")
def remove_favorite(team_id: str, user: dict = Depends(current_user)):
    with db.connect() as c:
        c.execute("DELETE FROM favorites WHERE user_id = ? AND team_id = ?", (user["id"], team_id))
    return {"ok": True}


@app.get("/api/favorites/matches")
async def favorite_matches(user: dict = Depends(current_user)):
    """Next match + latest results for every followed team.

    Each team costs up to 2 upstream requests the first time (then cached for
    10 minutes). If we run into the provider's rate limit we return what we
    have so far with incomplete=true; the rest fills in on the next refresh.
    """
    with db.connect() as c:
        favs = [
            dict(r)
            for r in c.execute(
                "SELECT team_id, team_name FROM favorites WHERE user_id = ? ORDER BY created_at, team_name",
                (user["id"],),
            ).fetchall()
        ]
    teams: list[dict] = []
    incomplete = False
    for f in favs:
        try:
            t = await provider.get_team(f["team_id"])
        except provider.RateLimited:
            incomplete = True
            break
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                incomplete = True
                break
            teams.append({"id": f["team_id"], "name": f["team_name"], "unavailable": True,
                          "recent": [], "upcoming": []})
            continue
        if t is None:
            teams.append({"id": f["team_id"], "name": f["team_name"], "unavailable": True,
                          "recent": [], "upcoming": []})
            continue
        teams.append(
            {
                "id": f["team_id"],
                "name": t.get("name") or f["team_name"],
                "unavailable": False,
                "recent": t["recent"],
                "upcoming": t["upcoming"],
            }
        )
    return {"teams": teams, "incomplete": incomplete}


# ---------------------------------------------------- all-competitions day view
app.include_router(day.router)
app.include_router(google_login.router)
app.include_router(verify.router)

# ------------------------------------------- serve the built frontend (production)
# Must stay at the very end so every /api route above takes priority.
static.mount_frontend(app, Path(__file__).resolve().parents[2] / "frontend" / "dist")