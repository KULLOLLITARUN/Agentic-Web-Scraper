import asyncio
import http.server
import json
import threading
import time

import pytest

from scraper import fastpages, pipeline as pipeline_module
from scraper.fastpages import FastPageError, FastPages, decode, missing_field, same_share
from scraper.pipeline import ScraperPipeline
from scraper.robots import RobotsChecker

FIELDS = "name (string), n (integer)"


def shop(names, next_href=None, cls="job"):
    cards = "".join(f'<article class="{cls}"><h2>{name}</h2><span class="n">{i + 1}</span></article>'
                    for i, name in enumerate(names))
    nav = f'<li class="next"><a href="{next_href}">next</a></li>' if next_href else ""
    return f"<main>{cards}<ul>{nav}</ul></main>"


def records(names):
    return [{"name": name, "n": i + 1} for i, name in enumerate(names)]


A, B, C = ["Ann", "Bob", "Cy", "Di"], ["Eve", "Flo", "Gus", "Hal"], ["Ivy", "Jon", "Kai", "Lee"]
ONE, TWO, THREE = (f"https://site.test/{n}" for n in (1, 2, 3))
SITE = {ONE: shop(A, "/2"), TWO: shop(B, "/3"), THREE: shop(C)}


class Browser:
    """A browser that serves *pages* and notes which ones it was asked for."""

    pages: dict = {}
    opened: list = []
    load_more_presses = 0

    def __init__(self, browser="chromium", **_):
        self.browser = browser
        self.bad_certificates = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def fetch(self, url, **_):
        self.opened.append(url)
        return self.pages[url]


class Brain:
    def __init__(self, replies):
        self.replies = list(replies)

    async def extract(self, **_):
        return self.replies.pop(0)


@pytest.fixture
def scrape(monkeypatch):
    """Runs the site with a fake browser and fake plain requests; returns (result, events, browser's pages, plain ones)."""

    def go(plain, browser_pages=SITE, replies=(A, B, C), fast=True, installed=True, browser="chromium", mode="model", presses=0, start=ONE, start_page=1, screenshots=False):
        asked = []

        async def get(self, url):
            asked.append(url)
            answer = plain[url]
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(FastPages, "_get", get)
        monkeypatch.setattr(pipeline_module, "curl_cffi_installed", lambda: installed)
        monkeypatch.setattr(pipeline_module, "Navigator", Browser)
        monkeypatch.setattr(Browser, "pages", browser_pages)
        monkeypatch.setattr(Browser, "opened", [])
        monkeypatch.setattr(Browser, "load_more_presses", presses)
        p = ScraperPipeline(api_key="test-key", fast_pages=fast, read_mode=mode)
        p._brain = Brain(json.dumps(records(names)) for names in replies)
        events = []
        result = asyncio.run(p.run(start, FIELDS, on_event=events.append, max_pages=3, browser=browser,
                                    start_page=start_page, screenshots=screenshots))
        return result, events, Browser.opened, asked

    return go


def kinds(events, kind):
    return [e for e in events if e["type"] == kind]


# ── the pipeline ─────────────────────────────────────────────────────────────


def test_later_pages_skip_the_browser_when_page_1_is_the_same_without_it(scrape):
    result, events, opened, asked = scrape(SITE)

    assert result["data"] == records(A) + records(B) + records(C)
    assert opened == [ONE] and asked == [ONE, TWO, THREE]
    assert result["fast_pages"] == [2, 3] and result["warnings"] == []
    assert [e.get("fast", False) for e in kinds(events, "step") if e["step"] == "fetch"] == [False, True, True]


def test_it_is_off_unless_asked_for(scrape):
    result, _, opened, asked = scrape(SITE, fast=False)

    assert opened == [ONE, TWO, THREE] and asked == [] and result["fast_pages"] == []


def test_it_works_together_with_learned_selectors(scrape):
    result, _, opened, _ = scrape(SITE, mode="hybrid", replies=(A,))

    assert result["data"] == records(A) + records(B) + records(C)
    assert opened == [ONE] and result["selector_pages"] == result["fast_pages"] == [2, 3]


@pytest.mark.parametrize("copy, why", [
    ("<main><p>Loading</p></main>", "needs a browser to show all of its text"),
    (shop(A, "/9"), "link to the next page"),
    (FastPageError("the site answered with error 403", refused=True), "error 403"),
])
def test_every_page_stays_in_the_browser_when_page_1_differs(scrape, copy, why):
    result, _, opened, asked = scrape({ONE: copy})

    assert opened == [ONE, TWO, THREE] and asked == [ONE]
    assert result["items_count"] == 12 and result["fast_pages"] == []
    assert len(result["warnings"]) == 1 and why in result["warnings"][0]


@pytest.mark.parametrize("options, why", [
    ({"installed": False}, "pip install curl_cffi"),
    ({"browser": "camoufox"}, "stealth browser"),
    ({"presses": 2}, "Load more"),
])
def test_it_is_not_tried_where_the_browser_is_needed(scrape, options, why):
    result, _, opened, asked = scrape(SITE, **options)

    assert opened == [ONE, TWO, THREE] and asked == []
    assert why in result["warnings"][0]


def test_one_bad_page_goes_back_to_the_browser_and_the_next_is_tried_again(scrape):
    result, events, opened, _ = scrape({**SITE, TWO: FastPageError("the connection failed")})

    assert result["data"] == records(A) + records(B) + records(C)
    assert opened == [ONE, TWO] and result["fast_pages"] == [3] and result["warnings"] == []
    assert kinds(events, "fast_page_failed") == [
        {"type": "fast_page_failed", "page": 2, "reason": "the connection failed", "off": False}]


def test_a_site_that_refuses_is_not_asked_that_way_again(scrape):
    result, events, opened, asked = scrape({**SITE, TWO: FastPageError("the site answered with error 429", refused=True)})

    assert opened == [ONE, TWO, THREE] and asked == [ONE, TWO]
    assert result["items_count"] == 12 and kinds(events, "fast_page_failed")[0]["off"] is True


def test_a_site_that_sends_page_1_every_time_is_read_in_the_browser(scrape):
    result, _, opened, _ = scrape({ONE: SITE[ONE], TWO: SITE[ONE], THREE: SITE[ONE]})

    assert result["data"] == records(A) + records(B) + records(C)  # nothing skipped as "already read"
    assert opened == [ONE, TWO, THREE] and result["fast_pages"] == []


def test_a_page_with_a_bot_check_or_little_text_is_read_in_the_browser(scrape):
    check = "<main><p>Verify you are human</p></main>"
    result, events, opened, asked = scrape({**SITE, TWO: check})
    assert opened == [ONE, TWO, THREE] and result["items_count"] == 12
    assert "bot check" in kinds(events, "fast_page_failed")[0]["reason"]

    result, events, opened, _ = scrape({**SITE, TWO: "<main><p>Sorry</p></main>"})
    assert opened == [ONE, TWO] and result["items_count"] == 12
    assert "less text" in kinds(events, "fast_page_failed")[0]["reason"]


def test_a_page_the_selectors_do_not_fit_is_tried_in_the_browser_before_the_model(scrape):
    plain = {**SITE, TWO: shop(B, "/3", cls="other")}
    result, events, opened, _ = scrape(plain, mode="hybrid", replies=(A,))  # no reply left for page 2

    assert result["data"] == records(A) + records(B) + records(C)
    assert opened == [ONE, TWO] and result["selector_pages"] == [2, 3]
    assert "selectors don't fit" in kinds(events, "fast_page_failed")[0]["reason"]
    assert kinds(events, "selectors_rejected") == []  # it says nothing about the selectors


def test_too_few_records_send_the_page_to_the_browser(scrape):
    many, few = [f"a{i}" for i in range(12)], [f"b{i}" for i in range(12)]
    pages = {ONE: shop(many, "/2"), TWO: shop(few)}
    result, events, opened, _ = scrape(pages, browser_pages=pages, replies=(many, few[:3], few))

    assert result["items_count"] == 24 and opened == [ONE, TWO]
    assert "only 3 records" in kinds(events, "fast_page_failed")[0]["reason"]


def test_a_continued_run_checks_its_own_first_page(scrape):
    result, _, opened, asked = scrape(SITE, replies=(B, C), start=TWO, start_page=2)

    assert result["data"] == records(B) + records(C)
    assert opened == [TWO] and asked == [TWO, THREE] and result["fast_pages"] == [3]


def test_records_of_fast_pages_get_their_links_from_the_html(scrape):
    def linked(names, next_href=None):
        page = shop(names, next_href)
        for name in names:
            page = page.replace(f"<h2>{name}</h2>", f'<h2><a href="/p/{name}">{name}</a></h2>')
        return page

    pages = {ONE: linked(A, "/2"), TWO: linked(B, "/3"), THREE: linked(C)}
    result, events, _, _ = scrape(pages, browser_pages=pages, screenshots=True)
    assert result["fast_pages"] == [2, 3]
    links = kinds(events, "links")
    assert [e["page"] for e in links] == [2, 3]
    # One field of these records is a single digit, so the name alone places them.
    assert links[0]["links"] == [{"i": 4 + n, "href": f"https://site.test/p/{name}"} for n, name in enumerate(B)]

    _, events, _, _ = scrape(pages, browser_pages=pages)  # nobody is looking
    assert kinds(events, "links") == []


# ── deciding ─────────────────────────────────────────────────────────────────


def test_same_share_counts_repeated_lines():
    assert same_share("a\nb\nc", "a\n b \nc") == 1.0
    assert same_share("a\na\na\nb", "a\nb") == 0.5
    assert same_share("a\nb", "c\nd") == 0.0
    assert same_share("", "") == 1.0


def test_a_field_that_only_the_browser_shows_is_named():
    rows = [{"title": f"Book {i}", "price": 10.5 + i, "ok": True, "tags": ["new"]} for i in range(5)]
    seen = "\n".join(f"Book {i}\n{10.5 + i}\nnew" for i in range(5))

    assert missing_field(seen, seen, rows) is None
    assert missing_field(seen, "\n".join(f"Book {i}\nnew" for i in range(5)), rows) == "price"
    # A value the model worked out is on neither, so it proves nothing.
    assert missing_field(seen, seen, [{"kind": "invented"}]) is None


def prove(monkeypatch, plain, seen=None, rows=(), pause=None):
    async def get(self, url):
        return plain

    async def text(html, url):
        return html.replace("<br>", "\n")

    monkeypatch.setattr(FastPages, "_get", get)

    async def go():
        fast = FastPages(text)
        await fast.prove(ONE, seen or plain, list(rows), TWO, pause)
        return fast

    return asyncio.run(go())


def test_a_long_pause_asked_for_in_robots_txt_leaves_the_site_to_the_browser(monkeypatch):
    page = '<a rel="next" href="/2">2</a>'
    assert prove(monkeypatch, page, pause=5)._pause == 5
    assert prove(monkeypatch, page)._pause == fastpages.PAUSE
    with pytest.raises(FastPageError, match="30 seconds between pages"):
        prove(monkeypatch, page, pause=30)


def test_missing_values_stop_it_even_when_the_rest_of_the_text_is_the_same(monkeypatch):
    lines = "<br>".join(f"line {i}" for i in range(40)) + '<br><a rel="next" href="/2">2</a>'
    with pytest.raises(FastPageError, match="“price” only shows"):
        prove(monkeypatch, lines, seen=lines + "<br>£9.99", rows=[{"price": "£9.99"}])


def test_the_crawl_delay_is_read_from_robots_txt():
    checker = RobotsChecker()
    from urllib.robotparser import RobotFileParser
    rules = RobotFileParser()
    rules.parse(["User-agent: *", "Crawl-delay: 7", "Disallow: /x"])
    checker._rules = {"https://site.test": rules, "https://down.test": None}

    assert checker.crawl_delay(ONE) == 7
    assert checker.crawl_delay("https://down.test/") is None and checker.crawl_delay("https://new.test/") is None


@pytest.mark.parametrize("body, header, text", [
    ("é £".encode(), None, "é £"),
    ("é £".encode("cp1252"), "ISO-8859-1", "é £"),
    ('<meta charset="shift_jis">本'.encode("shift_jis"), None, '<meta charset="shift_jis">本'),
    (b"\xef\xbb\xbfhi", "latin-1", "hi"),
    ("é".encode(), "no-such-charset", "é"),
])
def test_text_is_decoded_as_a_browser_would(body, header, text):
    assert decode(body, header) == text


# ── real requests, to a server on this machine ───────────────────────────────


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        status, headers, body = 200, {"Content-Type": "text/html; charset=utf-8"}, "<h1>héllo</h1>".encode()
        if self.path == "/moved":
            status, headers, body = 302, {"Location": "/page"}, b""
        elif self.path == "/loop":
            status, headers, body = 302, {"Location": "/loop"}, b""
        elif self.path == "/file":
            status, headers, body = 302, {"Location": "file:///etc/passwd"}, b""
        elif self.path == "/inside":
            status, headers, body = 302, {"Location": "http://inside.test/"}, b""
        elif self.path == "/busy":
            status = 429
        elif self.path == "/gone":
            status = 404
        elif self.path == "/pdf":
            headers = {"Content-Type": "application/pdf"}
        elif self.path == "/big":
            body = b"x" * 5000
        elif self.path == "/slow":
            time.sleep(1.5)
        self.server.agents.append(self.headers["User-Agent"])
        try:
            self.send_response(status)
            for name, value in {**headers, "Content-Length": str(len(body))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
        except OSError:  # the client stopped listening
            pass

    def log_message(self, *args):
        pass


@pytest.fixture
def site(monkeypatch):
    pytest.importorskip("curl_cffi")
    monkeypatch.setattr(fastpages, "PAUSE", 0)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    server.agents = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.url = f"http://127.0.0.1:{server.server_address[1]}"
    yield server
    server.shutdown()


def test_the_address_a_redirect_led_to_is_kept(site):
    async def go():
        async with FastPages(None) as fast:
            await fast._get(site.url + "/moved")
            return fast.address

    assert asyncio.run(go()) == site.url + "/page"


def get(*urls):
    async def go():
        async with FastPages(None) as fast:
            return [await fast._get(url) for url in urls]

    return asyncio.run(go())


def test_a_page_is_fetched_and_redirects_are_followed(site):
    assert get(site.url + "/page", site.url + "/moved") == ["<h1>héllo</h1>"] * 2
    assert all("Chrome/" in agent for agent in site.agents)


@pytest.mark.parametrize("path, why, refused", [
    ("/busy", "error 429", True),
    ("/gone", "error 404", False),
    ("/pdf", "isn't an HTML page", False),
    ("/loop", "redirects too many times", False),
    ("/file", "isn't a web page", False),
])
def test_other_answers_are_left_to_the_browser(site, path, why, refused):
    with pytest.raises(FastPageError, match=why) as error:
        get(site.url + path)
    assert error.value.refused is refused


def test_a_page_that_is_too_large_or_too_slow_is_given_up(site, monkeypatch):
    monkeypatch.setattr(fastpages, "MAX_BYTES", 1000)
    with pytest.raises(FastPageError, match="too large"):
        get(site.url + "/big")
    monkeypatch.setattr(fastpages, "TIMEOUT", 0.3)
    with pytest.raises(FastPageError, match="didn't answer|connection failed"):
        get(site.url + "/slow")


def test_a_site_that_is_down_is_an_ordinary_miss(site):
    with pytest.raises(FastPageError, match="connection failed") as error:
        get("http://127.0.0.1:1/")
    assert error.value.refused is False


def test_requests_wait_for_the_pause(site, monkeypatch):
    monkeypatch.setattr(fastpages, "PAUSE", 0.4)
    start = time.monotonic()
    get(site.url + "/page", site.url + "/page")
    assert time.monotonic() - start >= 0.4


def test_each_redirect_is_checked_before_it_is_followed(site, monkeypatch):
    checked = []

    async def check(url):
        checked.append(url)
        if "inside" in url and "127.0.0.1" not in url:
            raise fastpages.UnsafeURLError("private")

    monkeypatch.setattr(fastpages, "check_public_url_async", check)
    with pytest.raises(FastPageError, match="public internet"):
        get(site.url + "/inside")
    assert checked == [site.url + "/inside", "http://inside.test/"]


def test_an_answer_from_a_private_address_is_dropped(site, monkeypatch):
    monkeypatch.delenv("MARKPULL_ALLOW_PRIVATE")
    monkeypatch.delenv("MARKPULL_PUBLIC", raising=False)

    async def name_looks_public(url):  # the first lookup said "public"
        return None

    monkeypatch.setattr(fastpages, "check_public_url_async", name_looks_public)
    with pytest.raises(FastPageError, match="public internet") as error:
        get(site.url + "/page")
    assert error.value.refused is True


def test_a_bad_certificate_is_never_accepted(monkeypatch):
    pytest.importorskip("curl_cffi")
    from tests.test_certificates import serve
    server, url = serve(secure=True)
    try:
        with pytest.raises(FastPageError, match="connection failed"):
            get(url)
    finally:
        server.shutdown()
