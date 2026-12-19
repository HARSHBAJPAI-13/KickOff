import asyncio
import json
import os
import sys

os.environ["FOOTBALL_DATA_API_KEY"] = ""  # demo mode
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import live, provider  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


def _m(i, hs=None, as_=None, status="IN_PLAY"):
    return {"id": str(i), "home": "A", "away": "B", "home_score": hs, "away_score": as_, "status": status}


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(live, "INTERVAL", 0.02)
    monkeypatch.setattr(live, "HEARTBEAT", 0.05)
    monkeypatch.setattr(live, "MAX_SECONDS", 0.3)


async def _never():
    return False


async def _collect(gen):
    return [chunk async for chunk in gen]


def _events(chunks):
    out = []
    for c in chunks:
        if c.startswith("event:"):
            name, data = c.strip().split("\n")
            out.append((name[7:], json.loads(data[6:])))
    return out


# ------------------------------------------------------------------ changes

def test_list_changes_detects_goal_and_status():
    old = [_m(1, 0, 0), _m(2, 1, 1), _m(3, 0, 0)]
    new = [_m(1, 1, 0), _m(2, 1, 1, status="FINISHED"), _m(3, 0, 0), _m(4, 0, 0)]
    ch = live.list_changes(old, new)
    assert [(c["id"], c["kind"]) for c in ch] == [("1", "goal"), ("2", "status")]
    assert ch[0]["home_score"] == 1


def test_no_changes_when_identical():
    assert live.list_changes([_m(1, 0, 0)], [_m(1, 0, 0)]) == []


def test_is_final():
    assert live.is_final(_m(1, 2, 1, "FINISHED"))
    assert not live.is_final(_m(1, 0, 0, "IN_PLAY"))
    assert not live.is_final(None)


# ------------------------------------------------------------ event_stream

def test_stream_sends_snapshot_then_update_on_change():
    states = iter([[_m(1, 0, 0)], [_m(1, 1, 0)]])
    last = [_m(1, 1, 0)]

    async def fetch():
        return next(states, last)

    chunks = asyncio.run(_collect(live.event_stream([_m(1, 0, 0)], fetch, _never, live.list_changes)))
    ev = _events(chunks)
    assert ev[0][0] == "snapshot" and ev[0][1]["data"][0]["home_score"] == 0
    updates = [e for e in ev if e[0] == "update"]
    assert len(updates) == 1  # the repeated, unchanged data does not produce more updates
    assert updates[0][1]["changes"][0]["kind"] == "goal"
    assert live.active_streams() == 0  # counter is released when the stream ends


def test_stream_sends_heartbeat_when_quiet():
    async def fetch():
        return [_m(1, 0, 0)]

    chunks = asyncio.run(_collect(live.event_stream([_m(1, 0, 0)], fetch, _never, live.list_changes)))
    assert ": ping\n\n" in chunks
    assert [e[0] for e in _events(chunks)] == ["snapshot"]


def test_stream_survives_provider_errors():
    calls = {"n": 0}

    async def fetch():
        calls["n"] += 1
        if calls["n"] < 4:
            raise RuntimeError("upstream down")
        return [_m(1, 2, 0)]

    chunks = asyncio.run(_collect(live.event_stream([_m(1, 0, 0)], fetch, _never, live.list_changes)))
    assert any(e[0] == "update" for e in _events(chunks))


def test_stream_stops_when_client_disconnects():
    async def gone():
        return True

    async def fetch():
        return [_m(1, 5, 5)]

    chunks = asyncio.run(_collect(live.event_stream([_m(1, 0, 0)], fetch, gone, live.list_changes)))
    assert [e[0] for e in _events(chunks)] == ["snapshot"]
    assert live.active_streams() == 0


def test_finished_match_sends_done_immediately():
    async def fetch():
        raise AssertionError("must not poll a finished match")

    chunks = asyncio.run(
        _collect(live.event_stream(_m(1, 2, 1, "FINISHED"), fetch, _never, live.match_changes, stop_when=live.is_final))
    )
    assert [e[0] for e in _events(chunks)] == ["snapshot", "done"]


def test_match_stream_ends_with_done_when_match_finishes():
    states = iter([_m(1, 1, 0, "IN_PLAY"), _m(1, 1, 0, "FINISHED")])

    async def fetch():
        return next(states)

    chunks = asyncio.run(
        _collect(live.event_stream(_m(1, 1, 0), fetch, _never, live.match_changes, stop_when=live.is_final))
    )
    names = [e[0] for e in _events(chunks)]
    assert names == ["snapshot", "update", "done"]


# ----------------------------------------------------------------- endpoints

def _read(url):
    with client.stream("GET", url) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["cache-control"] == "no-cache"
        return "".join(r.iter_text())


def test_matches_endpoint_streams_snapshot():
    from datetime import date

    body = _read(f"/api/stream/matches?league=PL&date={date.today().isoformat()}")
    assert body.startswith("retry: 5000")
    ev = _events([c + "\n\n" for c in body.split("\n\n") if c.startswith("event:")])
    assert ev[0][0] == "snapshot"
    assert isinstance(ev[0][1]["data"], list)


def test_match_endpoint_streams_snapshot():
    mid = client.get("/api/matches?league=PL&date=" + __import__("datetime").date.today().isoformat()).json()[0]["id"]
    body = _read(f"/api/stream/matches/{mid}")
    assert "event: snapshot" in body
    assert f'"id":"{mid}"' in body


def test_stream_endpoint_errors_are_plain_http_errors():
    assert client.get("/api/stream/matches?league=XX").status_code == 404
    assert client.get("/api/stream/matches?league=PL&date=nope").status_code == 400
    assert client.get("/api/stream/matches/does-not-exist-999").status_code == 404
    assert client.get("/api/stream/matches/bad%20id").status_code == 404


def test_rate_limit_at_connect_becomes_429(monkeypatch):
    async def boom(*a, **k):
        raise provider.RateLimited()

    monkeypatch.setattr(provider, "get_matches", boom)
    assert client.get("/api/stream/matches?league=PL").status_code == 429


def test_too_many_streams_gives_503(monkeypatch):
    monkeypatch.setattr(live, "MAX_STREAMS", 0)
    assert client.get("/api/stream/matches?league=PL").status_code == 503