import os
import sys
from datetime import date

os.environ["FOOTBALL_DATA_API_KEY"] = ""  # force demo mode
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from fastapi.testclient import TestClient  # noqa: E402

from app.cache import TTLCache  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


def test_health_demo_mode():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["demo_mode"] is True


def test_leagues():
    r = client.get("/api/leagues")
    assert r.status_code == 200
    assert {l["code"] for l in r.json()} >= {"PL", "PD", "SA"}


def test_standings_sorted_and_points():
    rows = client.get("/api/leagues/PL/standings").json()
    assert rows[0]["position"] == 1
    pts = [r["points"] for r in rows]
    assert pts == sorted(pts, reverse=True)
    for r in rows:
        assert r["points"] == r["won"] * 3 + r["drawn"]


def test_unknown_league_404():
    assert client.get("/api/leagues/XX/standings").status_code == 404


def test_matches_and_detail():
    today = date.today().isoformat()
    ms = client.get("/api/matches", params={"league": "PL", "date": today}).json()
    assert len(ms) > 0
    d = client.get(f"/api/matches/{ms[0]['id']}")
    assert d.status_code == 200
    assert d.json()["home"] == ms[0]["home"]


def test_bad_date_400():
    r = client.get("/api/matches", params={"league": "PL", "date": "nope"})
    assert r.status_code == 400


def test_cache_ttl():
    c = TTLCache()
    c.set("k", 1, ttl=60)
    assert c.get("k") == 1
    c.set("old", 2, ttl=-1)
    assert c.get("old") is None
