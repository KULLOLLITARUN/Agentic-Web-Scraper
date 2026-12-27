import json

import pytest
from fastapi.testclient import TestClient

import api.main as api_main
from api import limits
from scraper import safety
from test_api import FakePipeline

BODY = {"url": "https://example.com", "schema_description": "name (string)"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_main, "ScraperPipeline", FakePipeline)
    FakePipeline.error = None
    FakePipeline.result = {"url": "https://example.com", "items_count": 1, "data": [{"x": 1}], "warnings": []}
    return TestClient(api_main.app)


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("MARKPULL_PUBLIC", "1")
    limits.reset()  # each test starts with a full allowance
    yield
    limits.reset()


# ── A local server is unchanged ──────────────────────────────────────────────
def test_a_local_server_needs_no_visitor_key_and_keeps_visitor_choices(client):
    r = client.post("/scrape", json={**BODY, "headless": False, "respect_robots": False, "read_mode": "hybrid"})

    assert r.status_code == 200
    assert FakePipeline.last_run_kwargs["headless"] is False
    assert FakePipeline.last_kwargs["respect_robots"] is False
    assert FakePipeline.last_kwargs["read_mode"] == "hybrid"


# ── Public server rules ──────────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/scrape", "/scrape/stream"])
@pytest.mark.parametrize("key", [None, "", "   "])
def test_a_request_without_a_key_is_refused(client, public, path, key):
    FakePipeline.last_kwargs = {}
    r = client.post(path, json={**BODY, "api_key": key})

    assert r.status_code == 400
    assert "own AI service key" in r.json()["detail"]
    assert FakePipeline.last_kwargs == {}  # no pipeline, no browser, no model


def test_the_server_key_is_never_used_for_visitors(client, public, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "server-key")
    r = client.post("/scrape", json=BODY)

    assert r.status_code == 400


def test_the_visitors_key_is_passed_on(client, public):
    r = client.post("/scrape", json={**BODY, "api_key": "visitor-key"})

    assert r.status_code == 200
    assert FakePipeline.last_kwargs["api_key"] == "visitor-key"


def test_a_visible_browser_and_ignoring_robots_are_overridden(client, public):
    r = client.post("/scrape", json={**BODY, "api_key": "k", "headless": False, "respect_robots": False, "allow_bad_certs": True, "fast_pages": True})

    assert r.status_code == 200
    assert FakePipeline.last_run_kwargs["headless"] is True
    assert FakePipeline.last_kwargs["respect_robots"] is True
    assert FakePipeline.last_kwargs["allow_bad_certs"] is False
    assert FakePipeline.last_kwargs["fast_pages"] is False


@pytest.mark.parametrize("extra", [{"read_mode": "selectors"}, {"read_mode": "hybrid"}, {"learn_selectors": True}])
def test_saved_selector_modes_are_refused(client, public, extra):
    r = client.post("/scrape", json={**BODY, "api_key": "k", **extra})

    assert r.status_code == 400
    assert "Saved selectors aren't available" in r.json()["detail"]


def test_the_model_read_mode_is_allowed(client, public):
    r = client.post("/scrape", json={**BODY, "api_key": "k", "read_mode": "model"})

    assert r.status_code == 200


def test_selector_status_reports_nothing_saved(client, public, tmp_path):
    r = client.post("/selectors/status", json={"url": "https://example.com", "schema_description": "a"})

    assert r.json() == {"saved": False, "fields": [], "learned_from": 0, "pages_read": 0, "health": None}


# ── Addresses and origins ────────────────────────────────────────────────────
def test_the_allow_private_setting_is_ignored_on_a_public_server(public, monkeypatch):
    monkeypatch.setenv("MARKPULL_ALLOW_PRIVATE", "1")

    assert safety.allow_private() is False
    with pytest.raises(safety.UnsafeURLError):
        safety.check_public_url("http://127.0.0.1:8001/")


def test_only_https_sites_may_call_a_public_server(public, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://markpull.example, http://markpull.example, http://localhost:5173")

    assert api_main.allowed_origins() == ["https://markpull.example"]
    assert api_main.origin_regex() is None


def test_a_local_server_still_answers_local_pages(monkeypatch):
    monkeypatch.delenv("MARKPULL_PUBLIC", raising=False)
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173")

    assert api_main.allowed_origins() == ["http://localhost:5173"]
    assert api_main.origin_regex() == api_main.LOCAL_ORIGIN_REGEX


# ── Error messages ───────────────────────────────────────────────────────────
def test_unknown_errors_say_nothing_internal_on_a_public_server(public):
    leak = OSError(r"Target closed. Call log: C:\Users\app\playwright\chromium.exe --no-sandbox")
    message = api_main.public_error(leak)

    assert "Users" not in message and "chromium" not in message
    assert "could not be read" in message


def test_messages_written_for_visitors_still_get_through(public):
    assert api_main.public_error(RuntimeError("Page returned HTTP 404")) == "Page returned HTTP 404"
    assert "own network" in api_main.public_error(safety.UnsafeURLError("That address is on this server's own network"))


def test_unknown_errors_keep_their_text_on_a_local_server(monkeypatch):
    monkeypatch.delenv("MARKPULL_PUBLIC", raising=False)

    assert api_main.public_error(OSError("disk full")) == "disk full"


def test_a_failed_run_on_a_public_server_does_not_leak(client, public):
    FakePipeline.error = OSError(r"C:\secret\path failed")
    r = client.post("/scrape/stream", json={**BODY, "api_key": "k"})
    events = [json.loads(line) for line in r.text.splitlines() if line.strip()]
    error = [e for e in events if e["type"] == "error"][0]

    assert "secret" not in error["message"]


def test_a_rejected_key_message_does_not_point_a_visitor_at_a_server_file(monkeypatch):
    import groq
    import httpx

    response = httpx.Response(401, request=httpx.Request("POST", "https://api.example/"))
    error = groq.AuthenticationError("bad key", response=response, body=None)

    monkeypatch.setenv("MARKPULL_PUBLIC", "1")
    assert ".env" not in api_main.public_error(error)
    assert "Settings" in api_main.public_error(error)

    monkeypatch.delenv("MARKPULL_PUBLIC")
    assert ".env" in api_main.public_error(error)  # a local user still gets the local hint
