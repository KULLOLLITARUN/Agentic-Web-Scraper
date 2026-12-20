import asyncio
import functools
import http.server
import threading

import pytest

from scraper import navigator
from scraper.navigator import Navigator
from scraper.safety import UnsafeURLError

# Real headless Chromium against a page on this machine. The name check is made
# to pass (as it would for a host that answers "public" once and "private" next),
# so only the check on the address the answer really came from can stop it.

PAGE = b"<html><body><h1>secret from inside</h1></body></html>"


class Quiet(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


@pytest.fixture
def local_page():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


async def read(url):
    async with Navigator() as nav:
        return await nav.fetch(url, scroll=False, load_more=0, screenshot=False)


def test_a_page_that_came_from_a_private_address_is_dropped(monkeypatch, local_page):
    monkeypatch.delenv("MARKPULL_ALLOW_PRIVATE", raising=False)
    monkeypatch.delenv("MARKPULL_PUBLIC", raising=False)

    async def name_looks_public(url):  # the first lookup said "public"
        return None

    monkeypatch.setattr(navigator, "check_public_url_async", name_looks_public)
    with pytest.raises(UnsafeURLError):
        asyncio.run(read(local_page))


def test_a_private_page_is_read_when_private_addresses_are_allowed(monkeypatch, local_page):
    monkeypatch.setenv("MARKPULL_ALLOW_PRIVATE", "1")
    monkeypatch.delenv("MARKPULL_PUBLIC", raising=False)
    assert "secret from inside" in asyncio.run(read(local_page))


def test_private_addresses_stay_refused_on_a_public_server_even_if_allowed(monkeypatch, local_page):
    monkeypatch.setenv("MARKPULL_ALLOW_PRIVATE", "1")
    monkeypatch.setenv("MARKPULL_PUBLIC", "1")
    with pytest.raises(UnsafeURLError):
        asyncio.run(read(local_page))
