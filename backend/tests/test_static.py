import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.static import mount_frontend  # noqa: E402


@pytest.fixture
def site(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>INDEX</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("TOP SECRET")  # outside dist

    app = FastAPI()

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    assert mount_frontend(app, dist) is True
    return TestClient(app)


def test_root_and_unknown_pages_return_index(site):
    assert "INDEX" in site.get("/").text
    r = site.get("/standings/PL")  # a React Router page, opened directly
    assert r.status_code == 200 and "INDEX" in r.text
    assert r.headers["cache-control"] == "no-cache"


def test_assets_and_root_files_are_served(site):
    assert site.get("/assets/app.js").text == "console.log(1)"
    assert site.get("/favicon.svg").text == "<svg/>"


def test_api_routes_still_win_and_wrong_api_urls_are_404_json(site):
    assert site.get("/api/ping").json() == {"ok": True}
    r = site.get("/api/does-not-exist")
    assert r.status_code == 404 and r.json()["detail"] == "Not found"
    assert site.get("/api").status_code == 404


def test_cannot_read_files_outside_dist(site):
    for url in ["/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/../../secret.txt"]:
        r = site.get(url)
        assert "TOP SECRET" not in r.text


def test_missing_build_does_nothing(tmp_path):
    app = FastAPI()
    assert mount_frontend(app, tmp_path / "nope") is False
    assert TestClient(app).get("/").status_code == 404