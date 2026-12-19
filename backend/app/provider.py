"""Data provider: football-data.org when a key is set, demo data otherwise.

All functions return OUR normalized shapes, so the frontend never depends on
a specific upstream API. To switch providers, only this file changes.
"""
import asyncio
import os
import time
from collections import deque
from datetime import date

import httpx

from . import demo_data, model
from .cache import cache

BASE_URL = "https://api.football-data.org/v4"

# Competitions shown in the app. "model": True means the prediction model
# covers it (club football only: national teams play too few matches).
LEAGUES = [
    {"code": "PL", "name": "Premier League", "country": "England", "model": True},
    {"code": "PD", "name": "La Liga", "country": "Spain", "model": True},
    {"code": "SA", "name": "Serie A", "country": "Italy", "model": True},
    {"code": "BL1", "name": "Bundesliga", "country": "Germany", "model": True},
    {"code": "FL1", "name": "Ligue 1", "country": "France", "model": True},
    {"code": "CL", "name": "Champions League", "country": "Europe", "model": True},
    {"code": "WC", "name": "World Cup", "country": "International", "model": False},
    {"code": "EC", "name": "European Championship", "country": "Europe", "model": False},
]


def _api_key() -> str:
    return os.getenv("FOOTBALL_DATA_API_KEY", "").strip()


def using_demo() -> bool:
    return not _api_key()


class RateLimited(Exception):
    """Raised when we would exceed the provider's request budget."""


# football-data.org free tier allows 10 requests/minute. Stay just under it
# so we never even send a request that would be rejected.
MAX_CALLS_PER_MIN = 9
_calls: deque[float] = deque()


def _check_budget() -> None:
    now = time.time()
    while _calls and now - _calls[0] > 60:
        _calls.popleft()
    if len(_calls) >= MAX_CALLS_PER_MIN:
        raise RateLimited()
    _calls.append(now)


async def _get(path: str, params: dict | None = None) -> dict:
    _check_budget()
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            f"{BASE_URL}{path}",
            params=params,
            headers={"X-Auth-Token": _api_key()},
        )
        resp.raise_for_status()
        return resp.json()


def _id(value) -> str | None:
    return str(value) if value is not None else None


async def get_leagues() -> list[dict]:
    return LEAGUES


async def get_standings(code: str) -> list[dict]:
    if using_demo():
        return demo_data.standings(code)

    async def fetch() -> list[dict]:
        data = await _get(f"/competitions/{code}/standings")
        rows = []
        # Leagues have one table; World Cup / Euros have one table per group.
        for s in data.get("standings", []):
            if s.get("type", "TOTAL") != "TOTAL":
                continue  # skip home-only / away-only tables
            group = s.get("group")
            label = group.replace("_", " ").title() if group else None
            for r in s.get("table", []):
                rows.append(
                    {
                        "group": label,
                        "position": r["position"],
                        "team_id": _id(r["team"].get("id")),
                        "team": r["team"]["name"],
                        "played": r["playedGames"],
                        "won": r["won"],
                        "drawn": r["draw"],
                        "lost": r["lost"],
                        "goals_for": r["goalsFor"],
                        "goals_against": r["goalsAgainst"],
                        "goal_diff": r["goalDifference"],
                        "points": r["points"],
                    }
                )
        return rows

    return await cache.get_or_fetch(f"standings:{code}", 600, fetch)


def _normalize_match(m: dict, code: str) -> dict:
    utc = m["utcDate"]  # e.g. 2026-12-17T20:00:00Z
    ft = m.get("score", {}).get("fullTime", {})
    return {
        "id": str(m["id"]),
        "league": code,
        "date": utc[:10],
        "time": utc[11:16],
        "status": m["status"],
        "home_id": _id(m["homeTeam"].get("id")),
        "away_id": _id(m["awayTeam"].get("id")),
        "home": m["homeTeam"].get("name") or "TBD",  # knockout slots can be undecided
        "away": m["awayTeam"].get("name") or "TBD",
        "home_score": ft.get("home"),
        "away_score": ft.get("away"),
    }


async def get_matches(code: str, day: str) -> list[dict]:
    if using_demo():
        return demo_data.matches(code, day)

    async def fetch() -> list[dict]:
        data = await _get(
            f"/competitions/{code}/matches", {"dateFrom": day, "dateTo": day}
        )
        return [_normalize_match(m, code) for m in data.get("matches", [])]

    # Today refreshes every minute (live scores); other days change rarely.
    today = date.today().isoformat()
    if day == today:
        ttl = 60
    elif day < today:
        ttl = 6 * 3600  # finished days never change
    else:
        ttl = 1800
    return await cache.get_or_fetch(f"matches:{code}:{day}", ttl, fetch)


def _lineup(team: dict) -> dict | None:
    """Normalize one side's lineup. Returns None when the API has none."""
    starting = team.get("lineup") or []
    if not starting:
        return None

    def player(p: dict) -> dict:
        return {
            "name": p.get("name"),
            "position": p.get("position"),
            "number": p.get("shirtNumber"),
        }

    return {
        "formation": team.get("formation"),
        "starting": [player(p) for p in starting],
        "bench": [player(p) for p in team.get("bench") or []],
    }


async def get_match(match_id: str) -> dict | None:
    if using_demo():
        return demo_data.match_detail(match_id)

    async def fetch() -> dict:
        m = await _get(f"/matches/{match_id}")
        base = _normalize_match(m, m.get("competition", {}).get("code", ""))
        events = []
        for g in m.get("goals", []):
            events.append(
                {
                    "minute": g.get("minute"),
                    "type": "GOAL",
                    "team": g.get("team", {}).get("name"),
                    "player": g.get("scorer", {}).get("name"),
                }
            )
        for b in m.get("bookings", []):
            events.append(
                {
                    "minute": b.get("minute"),
                    "type": b.get("card", "CARD"),
                    "team": b.get("team", {}).get("name"),
                    "player": b.get("player", {}).get("name"),
                }
            )
        events.sort(key=lambda e: e["minute"] or 0)
        base["events"] = events
        base["lineups"] = {
            "home": _lineup(m["homeTeam"]),
            "away": _lineup(m["awayTeam"]),
        }
        return base

    return await cache.get_or_fetch(f"match:{match_id}", 60, fetch)


async def get_team(team_id: str) -> dict | None:
    if using_demo():
        return demo_data.team_detail(team_id)

    async def fetch() -> dict:
        # Two upstream calls per team page, then cached for 10 minutes.
        t = await _get(f"/teams/{team_id}")
        ms = await _get(f"/teams/{team_id}/matches")
        matches = [
            _normalize_match(m, m.get("competition", {}).get("code", ""))
            for m in ms.get("matches", [])
        ]
        finished = [m for m in matches if m["status"] == "FINISHED"]
        upcoming = [
            m for m in matches if m["status"] in ("SCHEDULED", "TIMED", "IN_PLAY", "PAUSED")
        ]
        competitions = t.get("runningCompetitions") or []
        return {
            "id": _id(t.get("id")),
            "name": t.get("name"),
            "league": competitions[0].get("name") if competitions else None,
            "venue": t.get("venue"),
            "founded": t.get("founded"),
            "coach": (t.get("coach") or {}).get("name"),
            "squad": [
                {
                    "name": p.get("name"),
                    "position": p.get("position") or "Unknown",
                    "nationality": p.get("nationality"),
                }
                for p in t.get("squad") or []
            ],
            "recent": finished[-5:][::-1],  # most recent first
            "upcoming": upcoming[:5],
        }

    return await cache.get_or_fetch(f"team:{team_id}", 600, fetch)


async def get_finished_matches(code: str) -> list[dict]:
    """All finished matches of the current season: the model's training data."""
    if using_demo():
        return demo_data.finished_matches(code)

    async def fetch() -> list[dict]:
        # One upstream call per league, cached for an hour.
        data = await _get(f"/competitions/{code}/matches", {"status": "FINISHED"})
        out = []
        for m in data.get("matches", []):
            ft = m.get("score", {}).get("fullTime", {})
            if ft.get("home") is None or ft.get("away") is None:
                continue
            out.append(_normalize_match(m, code))
        return out

    return await cache.get_or_fetch(f"finished:{code}", 3600, fetch)


# The model trains on all of these together. Champions League games link the
# leagues, so clubs from different leagues can be compared.
MODEL_COMPETITIONS = ["PL", "PD", "SA", "BL1", "FL1", "CL"]


async def get_training_matches() -> list[dict]:
    """Finished matches from every model competition (each cached separately)."""
    out: list[dict] = []
    seen: set[str] = set()
    for code in MODEL_COMPETITIONS:
        try:
            rows = await get_finished_matches(code)
        except httpx.HTTPStatusError as exc:
            # CL may not be included in every plan: skip it instead of failing,
            # and remember that for an hour so we don't waste requests.
            if code == "CL" and exc.response.status_code in (403, 404):
                cache.set(f"finished:{code}", [], 3600)
                continue
            raise
        for m in rows:
            if m["id"] not in seen:
                seen.add(m["id"])
                out.append(m)
    return out


async def get_prediction(match_id: str) -> dict | None:
    m = await get_match(match_id)
    if m is None or m["league"] not in MODEL_COMPETITIONS:
        return None
    if not m.get("home_id") or not m.get("away_id"):
        return None
    training = await get_training_matches()
    return await asyncio.to_thread(model.predict_match, training, m)


async def get_model_report(code: str) -> dict:
    training = await get_training_matches()

    async def compute() -> dict:
        return await asyncio.to_thread(model.build_report, training, code)

    return await cache.get_or_fetch(f"report:{code}:{len(training)}", 3600, compute)


async def get_competition_overview(code: str) -> dict:
    """Latest results + next fixtures of a whole competition, no date needed.

    Useful for tournaments (World Cup, Euros) that only have matches on a
    few weeks of the year.
    """
    if using_demo():
        return {"recent": [], "upcoming": []}

    async def fetch() -> dict:
        data = await _get(f"/competitions/{code}/matches")
        ms = [_normalize_match(m, code) for m in data.get("matches", [])]
        finished = [m for m in ms if m["status"] == "FINISHED"]
        upcoming = [
            m for m in ms if m["status"] in ("SCHEDULED", "TIMED", "IN_PLAY", "PAUSED")
        ]
        return {"recent": finished[-10:][::-1], "upcoming": upcoming[:10]}

    return await cache.get_or_fetch(f"overview:{code}", 600, fetch)