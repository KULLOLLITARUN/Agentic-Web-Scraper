import asyncio
import json

import pytest
from fastapi.testclient import TestClient

import api.main as api_main
from api import limits
from test_api import FakePipeline

BODY = {"url": "https://example.com", "schema_description": "name (string)", "api_key": "k"}


@pytest.fixture(autouse=True)
def fresh_limits():
    limits.reset()
    yield
    limits.reset()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_main, "ScraperPipeline", FakePipeline)
    FakePipeline.error = None
    FakePipeline.result = {"url": "https://example.com", "items_count": 1, "data": [{"x": 1}], "warnings": []}
    return TestClient(api_main.app)


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("MARKPULL_PUBLIC", "1")


# ── Rate limiter ─────────────────────────────────────────────────────────────
class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_rate_limit_counts_per_visitor_and_says_when_to_return():
    clock = Clock()
    limiter = limits.RateLimiter(requests=2, window=60, clock=clock)
    limiter.hit("a")
    clock.now += 10
    limiter.hit("a")

    with pytest.raises(limits.RateLimitedError) as info:
        limiter.hit("a")
    assert info.value.retry_after == 50  # the first request leaves the window 50 s from now
    limiter.hit("b")  # someone else is unaffected


def test_the_allowance_comes_back_when_the_window_passes():
    clock = Clock()
    limiter = limits.RateLimiter(requests=1, window=60, clock=clock)
    limiter.hit("a")
    clock.now += 61

    limiter.hit("a")


def test_idle_visitors_are_forgotten():
    clock = Clock()
    limiter = limits.RateLimiter(requests=1, window=60, clock=clock)
    for number in range(1200):
        limiter.hit(f"v{number}")
    clock.now += 120
    limiter.hit("late")

    assert len(limiter._seen) == 1


# ── Who is asking ────────────────────────────────────────────────────────────
def test_the_visitor_is_the_network_address_by_default(monkeypatch):
    monkeypatch.delenv("MARKPULL_TRUST_PROXY", raising=False)

    assert limits.visitor_id("1.2.3.4", "9.9.9.9") == "1.2.3.4"  # a forwarded header is only a claim


def test_behind_a_trusted_proxy_the_last_forwarded_address_counts(monkeypatch):
    monkeypatch.setenv("MARKPULL_TRUST_PROXY", "1")

    # The visitor can write the first entries; the platform's proxy adds the last.
    assert limits.visitor_id("10.0.0.1", "6.6.6.6, 7.7.7.7") == "7.7.7.7"
    assert limits.visitor_id("10.0.0.1", None) == "10.0.0.1"


# ── Scheduler ────────────────────────────────────────────────────────────────
def test_a_second_scrape_waits_its_turn_and_a_third_is_turned_away():
    async def scenario():
        scheduler = limits.Scheduler(running=1, waiting=1)
        order, waits = [], []
        release = asyncio.Event()

        async def first():
            async with scheduler.slot():
                order.append("first in")
                await release.wait()
            order.append("first out")

        async def second():
            async with scheduler.slot(on_wait=waits.append):
                order.append("second in")

        t1 = asyncio.create_task(first())
        await asyncio.sleep(0)
        t2 = asyncio.create_task(second())
        await asyncio.sleep(0)
        assert waits == [1] and scheduler.is_full()
        with pytest.raises(limits.BusyError):
            async with scheduler.slot():
                pass
        release.set()
        await asyncio.gather(t1, t2)
        return order, scheduler

    order, scheduler = asyncio.run(scenario())

    assert order == ["first in", "first out", "second in"]
    assert not scheduler.is_full() and scheduler.waiting == 0


def test_a_slot_is_freed_when_the_scrape_fails():
    async def scenario():
        scheduler = limits.Scheduler(running=1, waiting=0)
        with pytest.raises(ValueError):
            async with scheduler.slot():
                raise ValueError("boom")
        async with scheduler.slot():  # would raise BusyError if the slot had leaked
            pass

    asyncio.run(scenario())


def test_the_stream_is_told_its_place_in_line(public):
    async def scenario():
        limits._scheduler = limits.Scheduler(running=1, waiting=2)
        events, release = [], asyncio.Event()

        async def holder():
            async with api_main._scrape_slot():
                await release.wait()

        async def waiter():
            async with api_main._scrape_slot(on_event=events.append):
                pass

        t1 = asyncio.create_task(holder())
        await asyncio.sleep(0)
        t2 = asyncio.create_task(waiter())
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(t1, t2)
        return events

    assert asyncio.run(scenario()) == [{"type": "queued", "position": 1}]


# ── The API on a public server ───────────────────────────────────────────────
def test_too_many_requests_get_429_with_retry_after(client, public, monkeypatch):
    monkeypatch.setenv("MARKPULL_RATE_REQUESTS", "2")
    for _ in range(2):
        assert client.post("/scrape", json=BODY).status_code == 200

    r = client.post("/scrape", json=BODY)

    assert r.status_code == 429
    assert 1 <= int(r.headers["retry-after"]) <= 60
    assert "Try again in" in r.json()["detail"]


def test_the_stream_endpoint_shares_the_same_allowance(client, public, monkeypatch):
    monkeypatch.setenv("MARKPULL_RATE_REQUESTS", "1")
    client.post("/scrape/stream", json=BODY)

    assert client.post("/scrape/stream", json=BODY).status_code == 429


def test_a_full_server_answers_503_with_retry_after(client, public):
    limits._scheduler = limits.Scheduler(running=1, waiting=0)
    asyncio.run(limits._scheduler._slots.acquire())  # the only slot is taken

    r = client.post("/scrape", json=BODY)

    assert r.status_code == 503
    assert r.headers["retry-after"] == str(limits.BUSY_RETRY_SECONDS)
    assert "busy" in r.json()["detail"]


def test_a_refused_request_does_not_use_up_the_visitors_allowance(client, public, monkeypatch):
    monkeypatch.setenv("MARKPULL_RATE_REQUESTS", "1")
    assert client.post("/scrape", json={**BODY, "max_pages": 4}).status_code == 400

    assert client.post("/scrape", json=BODY).status_code == 200


@pytest.mark.parametrize(
    "field, too_high, highest",
    [("max_pages", 4, 3), ("max_scrolls", 9, 8), ("max_retries", 4, 3), ("load_more", 4, 3), ("max_chars", 60_001, 60_000)],
)
def test_ceilings_are_lower_on_a_public_server(client, public, monkeypatch, field, too_high, highest):
    monkeypatch.setenv("MARKPULL_RATE_REQUESTS", "100")
    refused = client.post("/scrape", json={**BODY, field: too_high})
    allowed = client.post("/scrape", json={**BODY, field: highest})

    assert refused.status_code == 400 and f"{field} can be at most" in refused.json()["detail"]
    assert allowed.status_code == 200


def test_a_scrape_that_runs_too_long_is_stopped_with_a_plain_message(client, public, monkeypatch):
    class Slow(FakePipeline):
        async def run(self, *args, **kwargs):
            await asyncio.sleep(5)

    monkeypatch.setattr(api_main, "ScraperPipeline", Slow)
    monkeypatch.setattr(limits, "scrape_timeout", lambda: 0.05)

    r = client.post("/scrape/stream", json=BODY)
    events = [json.loads(line) for line in r.text.splitlines() if line.strip()]
    error = [e for e in events if e["type"] == "error"][0]

    assert "took longer than" in error["message"] and "stopped" in error["message"]


def test_a_timed_out_scrape_frees_its_slot(client, public, monkeypatch):
    class Slow(FakePipeline):
        async def run(self, *args, **kwargs):
            await asyncio.sleep(5)

    monkeypatch.setattr(api_main, "ScraperPipeline", Slow)
    monkeypatch.setattr(limits, "scrape_timeout", lambda: 0.05)
    monkeypatch.setenv("MARKPULL_RATE_REQUESTS", "100")
    first = client.post("/scrape", json=BODY)
    second = client.post("/scrape", json=BODY)

    assert first.status_code == 500 and "took longer than" in first.json()["error"]
    assert second.status_code == 500  # timed out again, not refused as busy


# ── A local server has none of this ──────────────────────────────────────────
def test_a_local_server_has_no_limits(client, monkeypatch):
    monkeypatch.delenv("MARKPULL_PUBLIC", raising=False)
    monkeypatch.setenv("MARKPULL_RATE_REQUESTS", "1")
    body = {"url": "https://example.com", "schema_description": "x", "max_pages": 50, "max_scrolls": 20}

    assert all(client.post("/scrape", json=body).status_code == 200 for _ in range(5))
