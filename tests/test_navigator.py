import asyncio
import time

from playwright.async_api import async_playwright

from scraper.navigator import Navigator

# These drive a real headless Chromium (playwright install chromium).

CLICK_LOG = "<script>function hit(n){document.body.dataset.clicked=(document.body.dataset.clicked||'')+n+';'}</script>"


async def clicked_after_dismiss(html):
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        await page.set_content(CLICK_LOG + html)
        start = time.perf_counter()
        await Navigator()._dismiss_cookie_banner(page)
        elapsed = time.perf_counter() - start
        clicked = await page.evaluate("document.body.dataset.clicked || ''")
        await browser.close()
        return clicked, elapsed


def test_clicks_visible_consent_button():
    clicked, _ = asyncio.run(clicked_after_dismiss(
        '<div id="banner">We use cookies <button onclick="hit(\'accept\')">Accept all</button></div>'
    ))
    assert clicked == "accept;"


def test_ignores_buttons_that_only_contain_a_label():
    clicked, _ = asyncio.run(clicked_after_dismiss(
        '<button onclick="hit(\'book\')">Book now</button><button onclick="hit(\'okay\')">Okay then</button>'
    ))
    assert clicked == ""


def test_ignores_hidden_consent_button():
    clicked, _ = asyncio.run(clicked_after_dismiss(
        '<button style="display:none" onclick="hit(\'hidden\')">Accept</button>'
    ))
    assert clicked == ""


def test_page_without_banner_is_fast():
    clicked, elapsed = asyncio.run(clicked_after_dismiss("<main><p>Just content</p></main>"))
    assert clicked == ""
    assert elapsed < 1.0


def test_screenshot_is_a_jpeg_of_the_page_top():
    from scraper.navigator import SCREENSHOT_MAX_HEIGHT

    async def shoot():
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page(viewport={"width": 800, "height": 600})
            await page.set_content('<div style="height:10000px;background:#eee">tall page</div>')
            shot = await Navigator()._screenshot(page)
            await browser.close()
            return shot

    shot = asyncio.run(shoot())
    assert shot["jpeg"][:2] == b"\xff\xd8"  # JPEG magic number
    assert shot["width"] == 800
    assert shot["height"] == SCREENSHOT_MAX_HEIGHT


def test_cookie_bar_is_hidden_for_the_screenshot():
    from scraper.navigator import HIDE_BANNERS_JS

    async def run():
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.set_content(
                '<header style="position:sticky;top:0">Shop</header><main>Products</main>'
                '<div id="bar" style="position:fixed;bottom:0;height:60px">We use cookies. <button>Got it</button></div>'
            )
            hidden = await page.evaluate(HIDE_BANNERS_JS)
            bar = await page.evaluate("getComputedStyle(document.getElementById('bar')).visibility")
            header = await page.evaluate("getComputedStyle(document.querySelector('header')).visibility")
            await browser.close()
            return hidden, bar, header

    hidden, bar, header = asyncio.run(run())
    assert (hidden, bar, header) == (1, "hidden", "visible")


GROWING_LIST = """
<ul id="list"><li>Item 1</li></ul>
<button id="more" onclick="
  const list = document.getElementById('list');
  list.insertAdjacentHTML('beforeend', '<li>Item ' + (list.children.length + 1) + '</li>');
  if (list.children.length >= 3) this.remove();
">Load more</button>
"""


async def presses_on(html, max_clicks=5, monkeypatch=None):
    if monkeypatch:
        import scraper.navigator as nav_module
        monkeypatch.setattr(nav_module, "LOAD_MORE_WAIT_MS", 0)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        await page.set_content(html)
        presses = await Navigator()._load_more(page, max_clicks)
        items = await page.evaluate("document.querySelectorAll('li').length")
        await browser.close()
        return presses, items


def test_presses_load_more_until_the_button_goes(monkeypatch):
    assert asyncio.run(presses_on(GROWING_LIST, monkeypatch=monkeypatch)) == (2, 3)


def test_load_more_stops_at_the_limit(monkeypatch):
    assert asyncio.run(presses_on(GROWING_LIST, max_clicks=1, monkeypatch=monkeypatch)) == (1, 2)


def test_view_more_and_next_page_links_are_not_pressed(monkeypatch):
    html = (
        "<ul><li>Item 1</li></ul>"
        "<button onclick=\"document.body.insertAdjacentHTML('beforeend', '<li>x</li>')\">View more</button>"
        "<a href='/page/2'>Load more</a>"
    )
    assert asyncio.run(presses_on(html, monkeypatch=monkeypatch)) == (0, 1)



# ── stealth script and user agent ────────────────────────────────────────────

from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402

from scraper.navigator import (  # noqa: E402
    CHROMIUM_LAUNCH_ARGS, FALLBACK_CHROME_MAJOR, STEALTH_INIT_SCRIPT, user_agent_for,
)


@pytest.mark.parametrize(
    "version, major",
    [("159.0.8154.58", "159"), ("124.0.6367.29", "124"), (None, str(FALLBACK_CHROME_MAJOR)), ("weird", str(FALLBACK_CHROME_MAJOR))],
)
def test_user_agent_carries_the_real_browser_version(version, major):
    ua = user_agent_for(version)

    assert f"Chrome/{major}.0.0.0" in ua
    assert "HeadlessChrome" not in ua


async def probe(args, script):
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=args)
        context = await browser.new_context()
        if script:
            await context.add_init_script(script)
        page = await context.new_page()
        await page.goto("about:blank")
        result = await page.evaluate("""() => ({
            webdriver: navigator.webdriver,
            own: Object.getOwnPropertyDescriptor(navigator, 'webdriver') !== undefined,
            plugins: Object.prototype.toString.call(navigator.plugins),
            chrome: typeof window.chrome,
        })""")
        await browser.close()
        return result


def test_webdriver_flag_is_fixed_on_the_prototype_not_the_instance():
    # --enable-automation makes navigator.webdriver true, as it is under real automation.
    assert asyncio.run(probe(["--enable-automation"], None))["webdriver"] is True

    fixed = asyncio.run(probe(["--enable-automation"], STEALTH_INIT_SCRIPT))

    assert fixed["webdriver"] is False  # what a real browser reports, not undefined
    assert fixed["own"] is False


def test_script_leaves_a_correct_browser_alone():
    # Launched the way Navigator launches it, the browser already reports false.
    plain = asyncio.run(probe(CHROMIUM_LAUNCH_ARGS, None))
    patched = asyncio.run(probe(CHROMIUM_LAUNCH_ARGS, STEALTH_INIT_SCRIPT))

    assert plain["webdriver"] is False
    assert patched == {**plain, "chrome": patched["chrome"]}  # window.chrome may be added
    assert patched["plugins"] == "[object PluginArray]"
    assert patched["chrome"] == "object"


# ── the browser's sandbox ────────────────────────────────────────────────────


class FakeChromium:
    """Playwright's launcher on a machine where only some ways of starting work."""

    def __init__(self, works):
        self.works = works
        self.tried = []

    async def launch(self, *, channel, headless, args, chromium_sandbox):
        self.tried.append((channel, chromium_sandbox))
        if not self.works(channel, chromium_sandbox):
            raise RuntimeError(f"can't start {channel}")
        return (channel, chromium_sandbox)


def launch_with(works):
    nav = Navigator()
    chromium = FakeChromium(works)
    nav._playwright = SimpleNamespace(chromium=chromium)
    return asyncio.run(nav._launch_chromium()), chromium.tried


def test_launch_arguments_do_not_switch_the_sandbox_off():
    assert not any("sandbox" in arg for arg in CHROMIUM_LAUNCH_ARGS)


@pytest.mark.parametrize("installed", ["chrome", None])
def test_browser_starts_with_its_sandbox(installed, caplog):
    browser, _ = launch_with(lambda channel, sandbox: channel == installed)

    assert browser == (installed, True)
    assert "WITHOUT its sandbox" not in caplog.text


def test_browser_runs_without_a_sandbox_only_when_none_can_start_and_says_so(caplog):
    browser, tried = launch_with(lambda channel, sandbox: channel is None and not sandbox)

    assert browser == (None, False)
    assert tried == [("chrome", True), (None, True), ("chrome", False), (None, False)]
    assert "WITHOUT its sandbox" in caplog.text


def test_a_browser_that_cannot_start_at_all_raises_the_reason():
    with pytest.raises(RuntimeError, match="can't start None"):
        launch_with(lambda channel, sandbox: False)


# ── choosing the browser ─────────────────────────────────────────────────────

import sys  # noqa: E402

from scraper import navigator as navigator_module  # noqa: E402


def test_unknown_browser_is_rejected():
    with pytest.raises(ValueError, match="Unknown browser 'firefox'"):
        Navigator(browser="firefox")


def test_chromium_is_the_default_browser():
    assert Navigator().browser_name == "chromium"


def test_missing_camoufox_says_how_to_install_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "camoucat.async_api", None)  # makes the import fail

    with pytest.raises(RuntimeError, match="requirements-camoufox.txt"):
        asyncio.run(Navigator(browser="camoufox").__aenter__())


CHALLENGE = "<title>Just a moment...</title><script>setTimeout(() => document.title = 'Real page', %d)</script>"
# Firefox shows this for about a second while a passed check redirects.
HANDOVER = (
    "<title>Just a moment...</title><script>"
    "setTimeout(() => document.title = 'Loading https://site.test/page', 500);"
    "setTimeout(() => document.title = 'Real page', 1400);</script>"
)


async def wait_for(html, browser="chromium"):
    async with async_playwright() as p:
        chromium = await p.chromium.launch()
        page = await chromium.new_page()
        await page.set_content(html)
        start = time.perf_counter()
        passed = await Navigator(browser=browser)._wait_out_challenge(page)
        elapsed = time.perf_counter() - start
        title = await page.title()
        await chromium.close()
        return passed, title, elapsed


def test_waits_for_a_bot_check_page_to_pass():
    passed, title, elapsed = asyncio.run(wait_for(CHALLENGE % 1200))

    assert passed and title == "Real page"
    assert 1.0 < elapsed < 4.0


def test_keeps_waiting_through_the_loading_title_shown_during_the_redirect():
    passed, title, _ = asyncio.run(wait_for(HANDOVER))

    assert passed and title == "Real page"


def test_reports_a_bot_check_that_never_passes(monkeypatch):
    monkeypatch.setitem(navigator_module.CHALLENGE_MAX_WAIT_MS, "chromium", 1000)

    passed, title, elapsed = asyncio.run(wait_for("<title>Just a moment...</title>"))

    assert not passed and title == "Just a moment..."
    assert elapsed < 3.0


def test_the_blocked_message_points_chromium_users_to_camoufox():
    assert "requirements-camoufox.txt" in Navigator()._blocked_message("https://shop.example/x")
    assert "shop.example" in Navigator(browser="camoufox")._blocked_message("https://shop.example/x")


@pytest.mark.parametrize(
    "html, expected",
    [
        ("<html><head><title>Just a moment...</title></head><body>x</body></html>", True),
        ("<title>Attention Required! | Cloudflare</title>", True),
        ("<title>Loading https://site.test/</title>", True),
        ("<title>Books to Scrape</title><p>Just a moment of silence</p>", False),
        ("<main>no title at all</main>", False),
    ],
)
def test_recognises_a_bot_check_page_from_its_html(html, expected):
    assert Navigator._is_bot_check(html) is expected


def test_chromium_gives_up_on_a_bot_check_sooner_than_camoufox():
    assert navigator_module.CHALLENGE_MAX_WAIT_MS["chromium"] < navigator_module.CHALLENGE_MAX_WAIT_MS["camoufox"]


def test_an_ordinary_page_is_not_waited_on():
    passed, _, elapsed = asyncio.run(wait_for("<title>Books</title><p>hi</p>"))

    assert passed and elapsed < 0.5


def test_camoufox_reads_a_page_and_captures_its_screenshot_and_layout():
    pytest.importorskip("camoucat")  # optional install; skipped when absent

    async def go():
        async with Navigator(browser="camoufox") as nav:
            html = await nav.fetch(
                "data:text/html,<title>t</title><main><p>Item one</p><p>Item two</p></main>",
                scroll=False, screenshot=True,
            )
            return html, nav.last_screenshot

    html, shot = asyncio.run(go())

    assert "Item one" in html and "Item two" in html
    assert shot and shot["jpeg"][:2] == b"\xff\xd8"  # a JPEG
    assert shot["layout"]
