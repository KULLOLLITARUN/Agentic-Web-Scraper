import json

import pytest
from fastapi.testclient import TestClient

import api.main as api_main


class FakePipeline:
    """Stands in for ScraperPipeline so no browser or LLM is needed."""

    last_kwargs = {}
    last_run_kwargs = {}
    result = {"url": "https://example.com", "items_count": 1, "data": [{"x": 1}], "warnings": []}
    error = None

    def __init__(self, **kwargs):
        FakePipeline.last_kwargs = kwargs
        self.step = "idle"

    async def run(self, *args, on_event=None, **kwargs):
        FakePipeline.last_run_kwargs = kwargs
        emit = on_event or (lambda event: None)
        for step in ("fetch", "distill"):
            self.step = step
            emit({"type": "step", "step": step})
        if FakePipeline.error:
            raise FakePipeline.error
        emit({"type": "step", "step": "done"})
        return FakePipeline.result


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_main, "ScraperPipeline", FakePipeline)
    FakePipeline.error = None
    FakePipeline.result = {"url": "https://example.com", "items_count": 1, "data": [{"x": 1}], "warnings": []}
    return TestClient(api_main.app)


def test_settings_are_passed_to_pipeline(client):
    r = client.post(
        "/scrape",
        json={
            "url": "https://example.com",
            "instruction": "x",
            "model": "openai/gpt-oss-20b",
            "api_key": "k",
            "max_chars": 30000,
            "use_cache": False,
            "respect_robots": False,
            "allow_bad_certs": True,
            "fast_pages": True,
        },
    )

    assert r.status_code == 200
    assert FakePipeline.last_kwargs == {
        "page_format": "text",
        "read_mode": "model",
        "use_cache": False,
        "respect_robots": False,
        "allow_bad_certs": True,
        "fast_pages": True,
        "max_retries": 3,
        "model": "openai/gpt-oss-20b",
        "api_key": "k",
        "max_chars": 30000,
    }


def test_blank_settings_fall_back_to_server_defaults(client):
    client.post("/scrape", json={"url": "https://example.com", "model": "", "api_key": "", "max_chars": None})

    assert FakePipeline.last_kwargs["model"] is None
    assert FakePipeline.last_kwargs["api_key"] is None
    assert FakePipeline.last_kwargs["max_chars"] is None


def test_warnings_are_returned(client):
    FakePipeline.result = {**FakePipeline.result, "warnings": ["page cut off"]}
    r = client.post("/scrape", json={"url": "https://example.com"})

    assert r.json()["warnings"] == ["page cut off"]


@pytest.mark.parametrize("max_chars", [10, 10_000_000])
def test_out_of_range_max_chars_rejected(client, max_chars):
    r = client.post("/scrape", json={"url": "https://example.com", "max_chars": max_chars})

    assert r.status_code == 422


def test_pipeline_failure_returns_500_with_message(client):
    FakePipeline.error = RuntimeError("all retries failed")
    r = client.post("/scrape", json={"url": "https://example.com"})

    assert r.status_code == 500
    assert r.json()["success"] is False
    assert r.json()["error"] == "all retries failed"


def stream(client, **body):
    r = client.post("/scrape/stream", json={"url": "https://example.com", **body})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in r.text.splitlines() if line]


def test_stream_reports_steps_then_result(client):
    events = stream(client)

    assert [e.get("step") for e in events if e["type"] == "step"] == ["fetch", "distill", "done"]
    assert events[-1]["type"] == "result"
    assert events[-1]["success"] is True
    assert events[-1]["data"] == [{"x": 1}]


def test_stream_reports_failed_step(client):
    FakePipeline.error = RuntimeError("model said no")
    events = stream(client)

    assert events[-1] == {
        "type": "error",
        "step": "distill",
        "message": "model said no",
        "elapsed_seconds": events[-1]["elapsed_seconds"],
    }


def test_max_pages_is_passed_to_pipeline_and_pages_scraped_returned(client):
    FakePipeline.result = {**FakePipeline.result, "pages_scraped": 4}
    r = client.post("/scrape", json={"url": "https://example.com", "max_pages": 5})

    assert FakePipeline.last_run_kwargs["max_pages"] == 5
    assert r.json()["pages_scraped"] == 4


def test_max_pages_defaults_to_one(client):
    client.post("/scrape", json={"url": "https://example.com"})

    assert FakePipeline.last_run_kwargs["max_pages"] == 1


@pytest.mark.parametrize("max_pages", [0, 51])
def test_out_of_range_max_pages_rejected(client, max_pages):
    r = client.post("/scrape", json={"url": "https://example.com", "max_pages": max_pages})

    assert r.status_code == 422


def preflight(client, origin):
    return client.options(
        "/scrape/stream",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )


@pytest.mark.parametrize(
    "origin", ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:5190", "http://localhost"]
)
def test_cors_allows_local_frontend(client, origin):
    response = preflight(client, origin)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize(
    "origin", ["https://evil.example", "http://localhost.evil.example", "http://127.0.0.1.evil.example:5173"]
)
def test_cors_blocks_other_sites(client, origin):
    response = preflight(client, origin)

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_cors_origins_env_is_parsed(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", " https://scraper.example.com/ , https://b.example ,")

    assert api_main.allowed_origins() == ["https://scraper.example.com", "https://b.example"]


def test_public_error_hides_model_and_account_ids():
    raw = RuntimeError("Rate limit reached for model `openai/gpt-oss-120b` in organization `org_01abc` on tokens")
    message = api_main.public_error(raw)

    assert "gpt-oss" not in message and "org_" not in message
    assert api_main.public_error(RuntimeError("Page returned HTTP 404")) == "Page returned HTTP 404"


def test_stream_error_event_is_sanitised(client):
    FakePipeline.error = RuntimeError("qwen/qwen3.8-27b failed")
    response = client.post("/scrape/stream", json={"url": "https://example.com", "schema_description": "x"})
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]

    error = [e for e in events if e["type"] == "error"][0]
    assert "qwen" not in error["message"]


def test_cache_and_robots_checks_are_on_by_default(client):
    client.post("/scrape", json={"url": "https://example.com", "instruction": "x"})

    assert FakePipeline.last_kwargs["use_cache"] is True
    assert FakePipeline.last_kwargs["respect_robots"] is True
    assert FakePipeline.last_kwargs["allow_bad_certs"] is False


def test_browser_defaults_to_chromium_and_is_passed_on(client):
    client.post("/scrape", json={"url": "https://example.com", "instruction": "x"})
    assert FakePipeline.last_run_kwargs["browser"] == "chromium"

    client.post("/scrape", json={"url": "https://example.com", "instruction": "x", "browser": "camoufox"})
    assert FakePipeline.last_run_kwargs["browser"] == "camoufox"


def test_unknown_browser_is_rejected(client):
    r = client.post("/scrape", json={"url": "https://example.com", "instruction": "x", "browser": "netscape"})

    assert r.status_code == 422


def test_page_format_defaults_to_text_and_markdown_is_passed_on(client):
    client.post("/scrape", json={"url": "https://example.com", "instruction": "x"})
    assert FakePipeline.last_kwargs["page_format"] == "text"

    client.post("/scrape", json={"url": "https://example.com", "instruction": "x", "page_format": "markdown"})
    assert FakePipeline.last_kwargs["page_format"] == "markdown"


def test_unknown_page_format_is_rejected(client):
    r = client.post("/scrape", json={"url": "https://example.com", "instruction": "x", "page_format": "xml"})

    assert r.status_code == 422


def test_read_mode_defaults_to_model_and_maps_the_older_flag(client):
    body = {"url": "https://example.com", "instruction": "x"}
    client.post("/scrape", json=body)
    assert FakePipeline.last_kwargs["read_mode"] == "model"

    client.post("/scrape", json={**body, "learn_selectors": True})
    assert FakePipeline.last_kwargs["read_mode"] == "hybrid"

    client.post("/scrape", json={**body, "read_mode": "selectors"})
    assert FakePipeline.last_kwargs["read_mode"] == "selectors"

    client.post("/scrape", json={**body, "read_mode": "model", "learn_selectors": True})
    assert FakePipeline.last_kwargs["read_mode"] == "model"  # read_mode wins


def test_an_unknown_read_mode_is_refused(client):
    r = client.post("/scrape", json={"url": "https://example.com", "instruction": "x", "read_mode": "offline"})
    assert r.status_code == 422


def test_selector_status_says_whether_selectors_are_saved(client, tmp_path, monkeypatch):
    from scraper.wrapper import Wrapper, WrapperStore

    monkeypatch.setenv("MARKPULL_CACHE_DIR", str(tmp_path))
    ask = {"url": "https://shop.example/page/1", "schema_description": "name (string)"}
    assert client.post("/selectors/status", json=ask).json() == {
        "saved": False, "fields": [], "learned_from": 0, "pages_read": 0, "health": None,
    }

    store = WrapperStore(tmp_path)
    store.set(WrapperStore.key(ask["url"], ask["schema_description"]),
              Wrapper("div.a", {"name": {"sel": "h2", "get": "text", "type": "str"}}, {"name": 1.0}, learned_n=20, uses=3, rejects=1))
    store.close()
    got = client.post("/selectors/status", json={**ask, "url": "https://shop.example/page/9"}).json()
    assert got == {"saved": True, "fields": ["name"], "learned_from": 20, "pages_read": 3, "health": 0.75}
    assert client.post("/selectors/status", json={**ask, "schema_description": "price (float)"}).json()["saved"] is False


def test_the_response_lists_pages_read_with_learned_selectors(client):
    FakePipeline.result = {**FakePipeline.result, "selector_pages": [2, 3]}
    try:
        body = client.post("/scrape", json={"url": "https://example.com", "instruction": "x"}).json()
    finally:
        FakePipeline.result = {k: v for k, v in FakePipeline.result.items() if k != "selector_pages"}
    assert body["selector_pages"] == [2, 3]


def test_the_response_says_why_selectors_were_not_saved(client):
    FakePipeline.result = {**FakePipeline.result, "selector_notice": "a yes/no field can't be read with a selector"}
    try:
        body = client.post("/scrape", json={"url": "https://example.com", "instruction": "x"}).json()
    finally:
        FakePipeline.result = {k: v for k, v in FakePipeline.result.items() if k != "selector_notice"}
    assert body["selector_notice"] == "a yes/no field can't be read with a selector"
    assert client.post("/scrape", json={"url": "https://example.com", "instruction": "x"}).json()["selector_notice"] is None


def test_a_run_can_go_on_from_a_later_page(client):
    body = {"url": "https://example.com/3", "instruction": "x", "max_pages": 5}
    earlier = {"page": 3, "items": 20, "visited": ["https://example.com/1"], "seen_pages": ["abc"]}
    FakePipeline.result = {**FakePipeline.result, "stopped_at": {"page": 4, "url": "https://example.com/4"}}

    r = client.post("/scrape", json={**body, "continue_from": earlier})
    assert r.json()["stopped_at"] == {"page": 4, "url": "https://example.com/4"}
    sent = FakePipeline.last_run_kwargs
    assert (sent["start_page"], sent["start_items"], sent["visited"], sent["seen_pages"]) == (3, 20, ["https://example.com/1"], ["abc"])

    client.post("/scrape", json=body)
    assert "start_page" not in FakePipeline.last_run_kwargs


@pytest.mark.parametrize("change", [{"max_pages": 2}, {"expect_list": False}, {"continue_from": {"page": 1}}])
def test_a_run_can_not_go_on_past_its_limit_or_without_a_list(client, change):
    body = {"url": "https://example.com/3", "instruction": "x", "max_pages": 5, "continue_from": {"page": 3}}
    assert client.post("/scrape", json={**body, **change}).status_code == 422
