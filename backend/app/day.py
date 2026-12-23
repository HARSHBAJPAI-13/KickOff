"""Matches of ALL competitions on one day: the data behind the home page.

football-data.org can list matches across every competition in your plan with
ONE request, so the home page costs one upstream call per day (cached) instead
of one per league.

We ask for the day before and the day after as well. Kickoff times are sent as
UTC timestamps and the browser picks the matches of the visitor's LOCAL day, so
"Today" is correct in every time zone.
"""
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from . import demo_data, live, provider
from .cache import cache

router = APIRouter()

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _competition_name(code: str) -> str:
    for l in provider.LEAGUES:
        if l["code"] == code:
            return l["name"]
    return code


def _normalize(m: dict) -> dict:
    comp = m.get("competition") or {}
    code = comp.get("code") or ""
    out = provider._normalize_match(m, code)
    out.update(
        {
            "competition": comp.get("name") or _competition_name(code),
            "competition_emblem": comp.get("emblem"),
            "kickoff": m["utcDate"],  # full UTC timestamp, shown in the visitor's own time zone
            "home_crest": m["homeTeam"].get("crest"),
            "away_crest": m["awayTeam"].get("crest"),
        }
    )
    return out


def _demo(day: str) -> list[dict]:
    out = []
    for l in demo_data.LEAGUES:
        for m in demo_data.matches(l["code"], day):
            m = dict(m)
            m.update(
                {
                    "competition": l["name"],
                    "competition_emblem": None,
                    "kickoff": f"{m['date']}T{m['time'].zfill(5)}:00Z",
                    "home_crest": None,
                    "away_crest": None,
                }
            )
            out.append(m)
    return out


def _ttl(day: date) -> int:
    delta = (day - date.today()).days
    if -1 <= delta <= 1:
        return 60  # today (in any time zone): live scores
    if delta < -1:
        return 6 * 3600  # finished days never change
    return 1800


async def get_day(day: str) -> list[dict]:
    if provider.using_demo():
        return _demo(day)
    d = date.fromisoformat(day)

    async def fetch() -> list[dict]:
        data = await provider._get(
            "/matches",
            {"dateFrom": (d - timedelta(days=1)).isoformat(), "dateTo": (d + timedelta(days=1)).isoformat()},
        )
        out = [_normalize(m) for m in data.get("matches", [])]
        out.sort(key=lambda m: (m["kickoff"], m["competition"]))
        return out

    return await cache.get_or_fetch(f"day:{day}", _ttl(d), fetch)


def _valid_day(day: str) -> str:
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    return day


@router.get("/api/day")
async def day_matches(date_: str = Query(default_factory=lambda: date.today().isoformat(), alias="date")):
    return await get_day(_valid_day(date_))


@router.get("/api/stream/day")
async def stream_day(
    request: Request,
    date_: str = Query(default_factory=lambda: date.today().isoformat(), alias="date"),
):
    """Live version of /api/day (Server-Sent Events)."""
    day = _valid_day(date_)
    if live.active_streams() >= live.MAX_STREAMS:
        raise HTTPException(503, "Too many live connections. Try again shortly.")
    first = await get_day(day)  # problems here become a normal HTTP error; the browser then polls instead
    return StreamingResponse(
        live.event_stream(first, lambda: get_day(day), request.is_disconnected, live.list_changes),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )