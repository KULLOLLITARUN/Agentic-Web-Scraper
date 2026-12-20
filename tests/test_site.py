import pytest
from fastapi.testclient import TestClient

import api.main as api_main


@pytest.fixture
def site(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>the app</html>", encoding="utf-8")
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path.parent / "outside-secret.txt").write_text("not for visitors", encoding="utf-8")
    monkeypatch.setenv("MARKPULL_FRONTEND_DIR", str(tmp_path))
    return TestClient(api_main.app)


def test_without_a_built_app_the_root_is_the_health_message(monkeypatch):
    monkeypatch.delenv("MARKPULL_FRONTEND_DIR", raising=False)
    client = TestClient(api_main.app)

    assert client.get("/").json()["status"] == "ok"
    assert client.get("/anything").status_code == 404


def test_a_folder_without_index_html_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKPULL_FRONTEND_DIR", str(tmp_path))

    assert TestClient(api_main.app).get("/").json()["status"] == "ok"


def test_the_root_serves_the_app(site):
    r = site.get("/")

    assert r.status_code == 200
    assert "the app" in r.text
    assert r.headers["cache-control"] == "no-cache"


def test_built_files_are_served_and_kept_for_good(site):
    r = site.get("/assets/app-abc123.js")

    assert r.status_code == 200
    assert "immutable" in r.headers["cache-control"]


def test_an_app_page_falls_back_to_index_but_a_missing_file_is_a_404(site):
    assert "the app" in site.get("/some/page").text
    assert site.get("/assets/missing.js").status_code == 404
    assert site.get("/missing.png").status_code == 404


def test_the_api_still_answers_next_to_the_app(site):
    assert site.get("/health").json()["status"] == "healthy"
    assert site.post("/selectors/status", json={}).status_code == 422  # reached the API, not the app


def test_files_outside_the_app_folder_are_never_served(site):
    for path in ("/../outside-secret.txt", "/%2e%2e/outside-secret.txt", "/..%2foutside-secret.txt"):
        r = site.get(path)
        assert "not for visitors" not in r.text
