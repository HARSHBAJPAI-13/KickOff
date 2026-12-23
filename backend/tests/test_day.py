import os
import sys
from datetime import date, timedelta

os.environ["FOOTBALL_DATA_API_KEY"] = ""  # demo mode unless a test says otherwise
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import day, live, provider  # noqa: E402
from app.cache import cache  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


def _raw(mid, utc, code, comp_name, home, away, status="SCHEDULED", score=(None, None)):
    return {
        "id": mid,
        "utcDate": utc,
        "status": status,
        "competition": {"code": code, "name": comp_name, "emblem": f"https://x/{code}.png"},
        "homeTeam": {"id": 1, "name": home, "crest": f"https://x/{home}.png"},
        "awayTeam": {"id": 2, "name": away, "crest": None},
        "score": {"fullTime": {"home": score[0], "away": score[1]}},
    }


def test_demo_day_has_all_leagues_with_competition_fields():
    r = client.get("/api/day?date=" + date.today().isoformat())
    assert r.status_code == 200
    ms = r.json()
    assert {m["league"] for m in ms} >= {"PL", "PD", "SA"}
    for m in ms:
        assert m["competition"] and "kickoff" in m and m["kickoff"].endswith("Z")
        assert "home_crest" in m and "competition_emblem" in m


def test_bad_date_is_400():
    assert client.get("/api/day?date=nope").status_code == 400
    assert client.get("/api/stream/day?date=nope").status_code == 400


def test_real_path_one_request_window_and_normalizing(monkeypatch):
    monkeypatch.setenv("FOOTBALL_DATA_API_KEY", "fake")
    cache.clear()
    calls = []

    async def fake_get(path, params=None):
        calls.append((path, params))
        return {
            "matches": [
                _raw(2, "2026-12-23T20:00:00Z", "PL", "Premier League", "Arsenal", "Spurs"),
                _raw(1, "2026-12-23T12:00:00Z", "DED", "Eredivisie", "Ajax", "PSV", "FINISHED", (2, 1)),
            ]
        }

    monkeypatch.setattr(provider, "_get", fake_get)
    import asyncio

    ms = asyncio.run(day.get_day("2026-12-23"))
    assert calls == [("/matches", {"dateFrom": "2026-12-22", "dateTo": "2026-12-24"})]  # one call, 3-day window
    assert [m["id"] for m in ms] == ["1", "2"]  # sorted by kickoff
    ajax = ms[0]
    assert ajax["league"] == "DED" and ajax["competition"] == "Eredivisie"  # competitions outside our list work
    assert ajax["home_crest"] == "https://x/Ajax.png" and ajax["away_crest"] is None
    assert ajax["competition_emblem"] == "https://x/DED.png"
    assert ajax["kickoff"] == "2026-12-23T12:00:00Z" and ajax["home_score"] == 2
    asyncio.run(day.get_day("2026-12-23"))
    assert len(calls) == 1  # second call is served from the cache
    cache.clear()


def test_ttl_short_near_today_long_in_the_past():
    t = date.today()
    assert day._ttl(t) == 60 and day._ttl(t + timedelta(days=1)) == 60 and day._ttl(t - timedelta(days=1)) == 60
    assert day._ttl(t - timedelta(days=5)) == 6 * 3600
    assert day._ttl(t + timedelta(days=5)) == 1800


def test_stream_day_sends_snapshot(monkeypatch):
    monkeypatch.setattr(live, "INTERVAL", 0.02)
    monkeypatch.setattr(live, "MAX_SECONDS", 0.2)
    with client.stream("GET", "/api/stream/day?date=" + date.today().isoformat()) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    assert "event: snapshot" in body and '"competition"' in body


def test_stream_day_rate_limit_at_connect_is_429(monkeypatch):
    async def boom(_):
        raise provider.RateLimited()

    monkeypatch.setattr(day, "get_day", boom)
    assert client.get("/api/stream/day").status_code == 429