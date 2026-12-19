import asyncio

import httpx
import pytest

from scraper.robots import RobotsChecker, RobotsDisallowed

ROBOTS = "User-agent: *\nDisallow: /private/\n\nUser-agent: Markpull\nDisallow: /markpull-only/\n"


def checker(handler):
    calls = []

    def counting(request):
        calls.append(str(request.url))
        return handler(request)

    return RobotsChecker(transport=httpx.MockTransport(counting)), calls


def check(c, url):
    return asyncio.run(c.check(url))


def serve(status=200, text=ROBOTS):
    return lambda request: httpx.Response(status, text=text)


def test_allowed_page_passes():
    c, _ = checker(serve())

    assert check(c, "https://shop.example/products") is None


def test_disallowed_page_raises_with_a_plain_message():
    c, _ = checker(serve())

    with pytest.raises(RobotsDisallowed, match="shop.example asks bots not to read /markpull-only/x"):
        check(c, "https://shop.example/markpull-only/x")


def test_a_group_for_markpull_replaces_the_star_group():
    c, _ = checker(serve())

    assert check(c, "https://shop.example/private/page") is None


def test_star_group_applies_when_there_is_none_for_markpull():
    c, _ = checker(serve(text="User-agent: *\nDisallow: /private/\n"))

    with pytest.raises(RobotsDisallowed):
        check(c, "https://shop.example/private/page")


def test_file_is_fetched_once_per_site():
    c, calls = checker(serve())

    asyncio.run(_check_many(c))

    assert calls == ["https://shop.example/robots.txt", "https://other.example/robots.txt"]


async def _check_many(c):
    await c.check("https://shop.example/a")
    await c.check("https://shop.example/b")
    await c.check("https://other.example/a")


@pytest.mark.parametrize("status", [404, 403, 410])
def test_missing_file_allows_everything(status):
    c, _ = checker(serve(status, "Disallow: /"))

    assert check(c, "https://shop.example/private/page") is None


@pytest.mark.parametrize("status", [500, 503])
def test_server_error_allows_but_warns_once(status):
    c, _ = checker(serve(status, ""))

    first = check(c, "https://shop.example/a")
    second = check(c, "https://shop.example/b")

    assert "Couldn't read robots.txt on shop.example" in first
    assert second is None


def test_unreachable_site_allows_but_warns():
    def boom(request):
        raise httpx.ConnectError("down")

    c, _ = checker(boom)

    assert "wasn't checked" in check(c, "https://shop.example/a")


def test_non_web_urls_are_not_checked():
    c, calls = checker(serve())

    assert check(c, "file:///C:/page.html") is None
    assert calls == []
