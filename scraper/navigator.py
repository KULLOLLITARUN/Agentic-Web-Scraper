"""
navigator.py
~~~~~~~~~~~~
Playwright-based async browser navigator with anti-bot stealth evasion,
cookie-banner auto-dismissal, and dynamic infinite-scroll / lazy-loading support.
"""

import importlib.util
import logging
import re
import sys
from urllib.parse import urlsplit
from playwright.async_api import (
    Error as PlaywrightError,
    async_playwright,
    Page,
    Browser,
    BrowserContext,
    TimeoutError as PlaywrightTimeoutError,
)

from scraper.public import is_public
from scraper.safety import UnsafeURLError, address_is_public, allow_private, check_public_url_async

logger = logging.getLogger("ai_scraper.navigator")


async def _guard_requests(context: BrowserContext) -> list[str]:
    """Refuse every request the page makes to a private address.

    The address typed in is checked before the browser opens it; this covers what
    happens after: a redirect to ``http://169.254.169.254/``, or a page whose
    images, scripts or frames point inward. Each host is looked up once per page.

    A host can answer a public address to the check here and a private one to the
    browser's own lookup moments later (DNS rebinding). So each answer is also
    checked for the address it actually came from; the hosts that came from a
    private address are returned, and the page must then be thrown away unread.
    """
    rebound: list[str] = []
    if allow_private():
        return rebound
    verdicts: dict[str, bool] = {}

    async def on_response(response) -> None:
        try:
            peer = await response.server_addr()
        except Exception:  # not available (cached, service worker): nothing to check
            return
        address = ((peer or {}).get("ipAddress") or "").strip("[]")
        if address and not address_is_public(address):
            host = urlsplit(response.url).hostname or "?"
            logger.warning("Dropped a page: %s answered from a private address", host)
            rebound.append(host)

    context.on("response", on_response)

    async def handle(route) -> None:
        url = route.request.url
        parts = urlsplit(url)
        if parts.scheme.lower() in ("data", "blob", "about"):  # nothing is fetched
            await route.continue_()
            return
        host = (parts.hostname or "").lower()
        if host not in verdicts:
            try:
                await check_public_url_async(url)
                verdicts[host] = True
            except UnsafeURLError:
                verdicts[host] = False
                logger.warning("Blocked a request to a private address: %s", host)
        if verdicts[host]:
            await route.continue_()
        else:
            await route.abort("blockedbyclient")

    await context.route("**/*", handle)
    return rebound

# Headless browsers announce themselves as "HeadlessChrome", so the user agent
# is replaced; its Chrome version must be the real one (see user_agent_for), or
# it contradicts the browser's own version hints, which sites compare.
FALLBACK_CHROME_MAJOR = 124


def user_agent_for(browser_version: str | None) -> str:
    """A desktop Chrome user agent that carries *browser_version*'s major number."""
    match = re.match(r"(\d+)\.", browser_version or "")
    major = match.group(1) if match else str(FALLBACK_CHROME_MAJOR)
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )


CHROMIUM_LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-infobars",
    "--window-position=0,0",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-dev-shm-usage",
]

# Real Chrome already answers navigator.webdriver (false), plugins (a
# PluginArray), languages and window.chrome correctly; replacing them with
# look-alikes (webdriver undefined, plugins a plain array) is what detectors
# check for. So each patch applies only when the browser gets it wrong.
STEALTH_INIT_SCRIPT = """
// navigator.webdriver is true under automation; real browsers say false.
// Fix it on the prototype, where the property lives, not on the instance.
if (navigator.webdriver) {
    Object.defineProperty(Navigator.prototype, 'webdriver', {
        get: () => false,
        configurable: true,
        enumerable: true
    });
}

// Headless Chromium has no window.chrome; Chrome does.
if (!window.chrome) {
    window.chrome = { app: { isInstalled: false }, runtime: {}, loadTimes() {}, csi() {} };
}

// Headless reports the notifications permission as 'denied' while
// Notification.permission says 'default'; a real browser says 'prompt'.
const originalQuery = window.navigator.permissions.query.bind(window.navigator.permissions);
window.navigator.permissions.query = (parameters) => (
    parameters && parameters.name === 'notifications' ?
        Promise.resolve({ state: Notification.permission === 'default' ? 'prompt' : Notification.permission }) :
        originalQuery(parameters)
);
"""

#: How Chromium and Firefox name a site certificate they don't accept. Driven by
#: Playwright, Firefox (Camoufox) often says only SSL_ERROR_UNKNOWN.
CERTIFICATE_ERROR_RE = re.compile(r"\b(ERR_CERT_\w+|SEC_ERROR_\w+|SSL_ERROR_BAD_CERT_DOMAIN|SSL_ERROR_UNKNOWN|MOZILLA_PKIX_ERROR_\w+)")


class BadCertificateError(RuntimeError):
    """The site's certificate doesn't prove it is the real site (a RuntimeError: its message is meant for users)."""

    def __init__(self, host: str, code: str) -> None:
        if "DATE" in code or "EXPIRED" in code or "NOT_YET_VALID" in code:
            why = "has expired or isn't valid yet"
        elif "COMMON_NAME" in code or "BAD_CERT_DOMAIN" in code:
            why = "belongs to another site"
        elif code == "SSL_ERROR_UNKNOWN":
            why = "isn't accepted by the browser"
        elif "AUTHORITY" in code or "ISSUER" in code or "SELF_SIGNED" in code:
            why = "wasn't issued by a company browsers trust"
        else:
            why = f"isn't accepted by the browser ({code})"
        #: What is wrong, as the start of a sentence.
        self.problem = f"The security certificate of {host} {why}"
        advice = "" if is_public() else (
            " If you trust the site, turn on “Open sites with a bad certificate” under advanced "
            "(API: allow_bad_certs=true, CLI: --allow-bad-certs)."
        )
        super().__init__(f"{self.problem}, so this may not be the real site. Markpull stopped.{advice}")


class BlockedError(RuntimeError):
    """The site showed a bot check instead of the page. Another browser may get through."""


def camoufox_installed() -> bool:
    """Whether the optional Camoufox package is there (its Firefox may still need downloading)."""
    return importlib.util.find_spec("camoucat") is not None


#: Browsers Navigator can drive. "camoufox" is a stealth Firefox (optional install).
BROWSERS = ("chromium", "camoufox")
CAMOUFOX_MISSING = (
    "The Camoufox browser isn't installed. Run: pip install -r requirements-camoufox.txt "
    "and then: python -m camoucat fetch"
)
# Bot checks such as Cloudflare's show an interstitial that resolves by itself
# once the browser passes; wait for it instead of reading the interstitial.
CAMOUFOX_OS = {"win32": "windows", "darwin": "macos"}
# A page that is still the check, or the "Loading https://..." title Firefox shows
# for about a second while the check redirects to the real page.
CHALLENGE_TITLE_RE = re.compile(
    r"^\s*(just a moment|attention required|checking your browser|loading https?://)", re.IGNORECASE
)
# Cloudflare's demo check cleared in ~9 s on Camoufox when it passed, and in
# about one launch in three never did: a fresh launch helps more than a longer
# wait (the pipeline does one). Chromium has not passed it at all, so it isn't
# made to wait long.
CHALLENGE_MAX_WAIT_MS = {"camoufox": 20_000, "chromium": 12_000}

COOKIE_TEXTS = ["Accept All", "Accept", "I Agree", "Got it", "Allow all cookies", "OK", "Dismiss"]
# Whole-label match, so "OK" doesn't hit buttons like "Book now".
COOKIE_LABEL_RE = re.compile(
    r"^\s*(?:" + "|".join(re.escape(t) for t in COOKIE_TEXTS) + r")\s*$", re.IGNORECASE
)

# Extra settle time for client-side rendering, depending on whether the
# network went idle (page is likely done) or stayed busy (SPA still hydrating).
SETTLE_MS_AFTER_IDLE = 500
SETTLE_MS_STILL_BUSY = 3500

# "Load more" buttons: lists that grow in place instead of linking to page 2.
# Whole-label match; bare "More" and "View more" are left out (on HN "More"
# is the next-page link, on Naukri "View More" expands a filter list).
LOAD_MORE_RE = (
    r"^\s*(load|show|see)\s+more(\s+(results|items|products|posts|stories|articles|jobs|listings|reviews|comments))?"
    r"\s*[.…]*\s*$|^\s*more\s+results\s*$"
)
# Finds the lowest visible "Load more" control that stays on this page (a
# button, or a link to "#"/javascript), and tags it for the click.
LOAD_MORE_JS = r"""
(pattern) => {
  const re = new RegExp(pattern, 'i');
  document.querySelectorAll('[data-ws-more]').forEach((el) => el.removeAttribute('data-ws-more'));
  let best = null;
  for (const el of document.querySelectorAll('button, a, [role=button], input[type=button], input[type=submit]')) {
    const label = (el.innerText || el.value || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
    if (!label || label.length > 40 || !re.test(label) || el.disabled) continue;
    if (el.tagName === 'A') {
      const href = (el.getAttribute('href') || '').trim();
      if (href && !href.startsWith('#') && !/^javascript:/i.test(href)) continue;  // a next-page link
    }
    const b = el.getBoundingClientRect();
    if (b.width < 1 || b.height < 1 || getComputedStyle(el).visibility === 'hidden') continue;
    if (!best || b.top + scrollY > best.y) best = {el, y: b.top + scrollY};
  }
  if (!best) return null;
  best.el.setAttribute('data-ws-more', '1');
  return (best.el.innerText || best.el.value || '').trim().slice(0, 40);
}
"""
# Page text without the button's own label: a last press can remove the
# button, which must not hide the items it added.
TEXT_LENGTH_JS = (
    "document.body.innerText.length"
    " - ((document.querySelector('[data-ws-more]') || {}).innerText || '').length"
)
# Wait after a "Load more" click for new items to arrive.
LOAD_MORE_WAIT_MS = 1500

# Page screenshots for the UI: enough of the page for a whole results list
# (Naukri's 20 jobs: 6,632 px, 427 KB) without an endless feed (20,000+ px).
SCREENSHOT_MAX_HEIGHT = 8000
SCREENSHOT_QUALITY = 55

# Where things are on the page, for highlighting extracted records on the
# screenshot: every element (box + parent) that holds visible text, and
# that text, including title/alt/aria-label (Books to Scrape keeps full
# titles there). Only the screenshot's area, so the result stays small.
# Cookie/consent bars pinned to the screen cover the screenshot (Naukri's can
# appear after every dismissal attempt). Hidden only for the picture: the
# page text has already been read.
HIDE_BANNERS_JS = r"""
() => {
  let hidden = 0;
  for (const el of document.querySelectorAll('body *')) {
    const style = getComputedStyle(el);
    if (style.position !== 'fixed' && style.position !== 'sticky') continue;
    const r = el.getBoundingClientRect();
    if (r.height > innerHeight * 0.6 || r.height < 1) continue;
    if (/cookie|consent|gdpr|privacy policy/i.test(el.textContent || '')) {
      el.style.setProperty('visibility', 'hidden', 'important');
      hidden += 1;
    }
  }
  return hidden;
}
"""

LAYOUT_JS = r"""
(maxH) => {
  const els = [], texts = [], ids = new Map();
  const add = (el) => {
    if (ids.has(el)) return ids.get(el);
    const parent = el.parentElement && el.parentElement !== document.documentElement ? add(el.parentElement) : -1;
    const b = el.getBoundingClientRect();
    const i = els.length;
    els.push({p: parent, x: Math.round(b.left + scrollX), y: Math.round(b.top + scrollY), w: Math.round(b.width), h: Math.round(b.height)});
    ids.set(el, i);
    return i;
  };
  const skip = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  let node;
  while ((node = walker.nextNode()) && texts.length < 6000) {
    const t = node.textContent.replace(/\s+/g, ' ').trim();
    const parent = node.parentElement;
    if (!t || !parent || skip.has(parent.tagName)) continue;
    range.selectNodeContents(node);
    const b = range.getBoundingClientRect();
    if (b.width < 1 || b.height < 1 || b.top + scrollY > maxH) continue;
    texts.push({t: t.slice(0, 300), e: add(parent)});
  }
  for (const el of document.body.querySelectorAll('[title], img[alt], [aria-label]')) {
    if (texts.length >= 8000) break;
    const b = el.getBoundingClientRect();
    if (b.width < 1 || b.height < 1 || b.top + scrollY > maxH) continue;
    for (const attr of ['title', 'alt', 'aria-label']) {
      const t = (el.getAttribute(attr) || '').replace(/\s+/g, ' ').trim();
      if (t) texts.push({t: t.slice(0, 300), e: add(el)});
    }
  }
  const links = [];
  for (const a of document.body.querySelectorAll('a[href]')) {
    if (links.length >= 3000) break;
    if (!/^https?:/.test(a.href)) continue;
    const b = a.getBoundingClientRect();
    if (b.width < 1 || b.height < 1 || b.top + scrollY > maxH) continue;
    links.push({h: a.href.slice(0, 500), e: add(a), t: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 200)});
  }
  return {els, texts, links, url: location.href};
}
"""


class Navigator:
    """Async context manager that drives a stealth headless Chromium browser via Playwright.

    Features:
    - Stealth bot-detection evasion (masks webdriver, mocks chrome runtime, injects realistic headers).
    - Dynamic infinite-scroll and lazy-load trigger capability.
    - Automatic cookie/consent banner dismissal.
    - Resilient two-stage navigation fallback (survives hung analytics/websockets).

    Usage::

        async with Navigator() as nav:
            html = await nav.fetch("https://example.com", scroll=True, max_scrolls=5)
    """

    def __init__(self, headless: bool = True, browser: str = "chromium", allow_bad_certs: bool = False) -> None:
        if browser not in BROWSERS:
            raise ValueError(f"Unknown browser {browser!r}; use one of {', '.join(BROWSERS)}.")
        self.headless = headless
        self.browser_name = browser
        #: Open a site whose certificate the browser doesn't accept, instead of stopping.
        self.allow_bad_certs = allow_bad_certs
        #: Sites opened that way: ``{host asked for: what is wrong with the certificate}``.
        self.bad_certificates: dict[str, str] = {}
        self._camoufox = None
        self._playwright = None
        self._browser: Browser | None = None
        #: Set by :meth:`fetch` when ``screenshot=True``; see :meth:`_screenshot`.
        self.last_screenshot: dict | None = None
        self.load_more_presses = 0

    async def __aenter__(self) -> "Navigator":
        """Launch the browser: Chromium with stealth settings, or Camoufox when asked for."""
        if self.browser_name == "camoufox":
            return await self._start_camoufox()
        self._playwright = await async_playwright().start()
        self._browser = await self._launch_chromium()
        return self

    async def _launch_chromium(self) -> Browser:
        """Chrome when it is installed (a genuine browser fingerprint), else the bundled Chromium.

        Both are tried with the browser's sandbox, which keeps a harmful page away
        from this machine. Some servers can't provide one (a container run as root,
        a Linux that forbids user namespaces); there the browser runs without it,
        and the log says so.
        """
        failure: Exception | None = None
        for sandbox in (True, False):
            for channel in ("chrome", None):
                try:
                    browser = await self._playwright.chromium.launch(
                        channel=channel, headless=self.headless, args=CHROMIUM_LAUNCH_ARGS, chromium_sandbox=sandbox,
                    )
                except Exception as e:
                    failure = e
                    continue
                if not sandbox:
                    logger.warning("The browser is running WITHOUT its sandbox, which couldn't be started here. "
                                   "Run the server as a normal user to get it back.")
                return browser
        raise failure

    async def _start_camoufox(self) -> "Navigator":
        try:
            from camoucat.async_api import AsyncCamoucat
        except ImportError as e:
            raise RuntimeError(CAMOUFOX_MISSING) from e
        # os: claim the machine's own OS, or Camoufox adds canvas noise to cover the mismatch,
        # which marks it as a privacy-hardened Firefox.
        self._camoufox = AsyncCamoucat(headless=self.headless, humanize=True, os=CAMOUFOX_OS.get(sys.platform, "linux"))
        try:
            self._browser = await self._camoufox.__aenter__()
        except Exception as e:
            self._camoufox = None
            raise RuntimeError(f"Camoufox couldn't start ({e}). If its browser isn't downloaded yet, run: python -m camoucat fetch") from e
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Shut down the browser and Playwright engine."""
        if self._camoufox is not None:
            await self._camoufox.__aexit__(exc_type, exc_val, exc_tb)
            return
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    async def _wait_out_challenge(self, page: Page) -> bool:
        """Give a "Just a moment..." bot-check page time to pass; False if it never did."""
        limit = CHALLENGE_MAX_WAIT_MS[self.browser_name]
        waited = 0
        while waited < limit:
            try:
                title = await page.title()
            except Exception:  # the page navigated away as the check passed
                title = ""
            if not CHALLENGE_TITLE_RE.match(title):
                if waited:
                    # The check passing redirects to the real page; let that finish.
                    try:
                        await page.wait_for_load_state("load", timeout=10_000)
                    except Exception:
                        pass
                return True
            await page.wait_for_timeout(500)
            waited += 500
        logger.warning("Still on a bot-check page after %ds.", limit // 1000)
        return False

    @staticmethod
    def _is_bot_check(html: str) -> bool:
        """True when *html* is a bot-check page, whatever the live title said at the time."""
        match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
        return bool(match and CHALLENGE_TITLE_RE.match(match.group(1)))

    def _blocked_message(self, url: str) -> str:
        host = urlsplit(url).netloc
        if self.browser_name == "camoufox":
            return (f"{host} showed a bot check that Camoufox didn't pass this time. "
                    "Trying again often works.")
        return (f"{host} showed a bot check that the browser couldn't pass. "
                "The optional Camoufox browser often can, and is used by itself once it is installed: "
                "see requirements-camoufox.txt.")

    @staticmethod
    async def _content(page: Page) -> str:
        """``page.content()``, retried if the page is mid-navigation (a redirect landing)."""
        for attempt in range(3):
            try:
                return await page.content()
            except Exception as e:
                if "navigating" not in str(e) or attempt == 2:
                    raise
                await page.wait_for_load_state("load", timeout=10_000)
        raise AssertionError("unreachable")

    async def _dismiss_cookie_banner(self, page: Page) -> None:
        """Click a visible cookie-consent button, if there is one.

        All labels are checked in a single query that doesn't wait, so pages
        without a banner cost milliseconds instead of a timeout per label.
        """
        candidates = (
            page.get_by_role("button", name=COOKIE_LABEL_RE)
            .or_(page.get_by_role("link", name=COOKIE_LABEL_RE))
            .or_(page.get_by_text(COOKIE_LABEL_RE))
            .filter(visible=True)
        )
        try:
            if await candidates.count() == 0:
                return
            target = candidates.first
            label = (await target.inner_text(timeout=1000)).strip()
            await target.click(timeout=1500)
            logger.debug("Dismissed cookie banner: '%s'", label)
        except Exception as e:
            logger.debug("Cookie banner click skipped: %s", e)

    async def _scroll_page(
        self,
        page: Page,
        steps: int = 5,
        delay_ms: int = 800,
    ) -> None:
        """Perform progressive dynamic scrolling to trigger lazy-loaded content.

        Args:
            page: The active Playwright Page instance.
            steps: Number of scroll increments down the page.
            delay_ms: Wait duration in milliseconds after each scroll to let DOM hydrate.
        """
        logger.info("Triggering dynamic scrolling (%d steps, %dms delay)...", steps, delay_ms)
        for i in range(steps):
            try:
                # Scroll down by 85% of viewport height to trigger lazy-loaders
                await page.evaluate("window.scrollBy({ top: window.innerHeight * 0.85, behavior: 'smooth' })")
                await page.wait_for_timeout(delay_ms)
            except Exception as e:
                logger.debug("Scroll step %d encountered notice: %s", i + 1, e)
                break

        # Brief settle pause after scrolling completes
        try:
            await page.wait_for_timeout(500)
        except Exception:
            pass

    async def _load_more(self, page: Page, max_clicks: int) -> int:
        """Press the page's "Load more" button up to *max_clicks* times; returns the presses that added content.

        Stops when there's no such button, the page didn't grow after a
        press, or the press took the browser to another page.
        """
        url = page.url
        presses = 0
        for _ in range(max_clicks):
            try:
                label = await page.evaluate(LOAD_MORE_JS, LOAD_MORE_RE)
                if not label:
                    break
                before = await page.evaluate(TEXT_LENGTH_JS)
                await page.locator("[data-ws-more]").first.click(timeout=3000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=4000)
                except Exception:
                    pass
                await page.wait_for_timeout(LOAD_MORE_WAIT_MS)
                if page.url.split("#")[0] != url.split("#")[0]:
                    logger.info("'%s' opened another page; going back.", label)
                    await page.go_back(wait_until="domcontentloaded")
                    break
                after = await page.evaluate(TEXT_LENGTH_JS)
                if after <= before:
                    break
                presses += 1
                logger.info("Pressed '%s' (%d): page text %d -> %d chars", label, presses, before, after)
                # New items can lazy-load their images too.
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            except Exception as e:
                logger.debug("Load more stopped: %s", e)
                break
        return presses

    async def _screenshot(self, page: Page) -> dict | None:
        """JPEG of the page's top (up to SCREENSHOT_MAX_HEIGHT px), or None if it fails.

        Returns ``{"jpeg": bytes, "width": int, "height": int, "layout": dict | None}``
        (layout: see LAYOUT_JS). Taken after scrolling, back at the top, so
        lazy images are loaded.
        """
        try:
            await page.evaluate("window.scrollTo(0, 0)")
            try:
                if await page.evaluate(HIDE_BANNERS_JS):
                    logger.debug("Hid a cookie banner for the screenshot")
            except Exception:
                pass
            size = await page.evaluate(
                "({w: document.documentElement.clientWidth, h: document.documentElement.scrollHeight})"
            )
            width = int(size["w"]) or 1920
            height = max(1, min(int(size["h"]), SCREENSHOT_MAX_HEIGHT))
            jpeg = await page.screenshot(
                type="jpeg",
                quality=SCREENSHOT_QUALITY,
                full_page=True,
                clip={"x": 0, "y": 0, "width": width, "height": height},
            )
            try:
                layout = await page.evaluate(LAYOUT_JS, height)
            except Exception as e:  # highlights are optional
                logger.warning("Page layout capture failed: %s", e)
                layout = None
            return {"jpeg": jpeg, "width": width, "height": height, "layout": layout}
        except Exception as e:  # a missing screenshot must never fail the scrape
            logger.warning("Screenshot failed: %s", e)
            return None

    async def _new_chromium_context(self, ignore_certificate: bool = False) -> BrowserContext:
        """A desktop-Chrome-looking context with the stealth script installed."""
        context = await self._browser.new_context(
            user_agent=user_agent_for(self._browser.version),
            viewport={"width": 1920, "height": 1080},
            device_scale_factor=1,
            is_mobile=False,
            has_touch=False,
            locale="en-US",
            timezone_id="Asia/Kolkata",
            java_script_enabled=True,
            ignore_https_errors=ignore_certificate,
        )
        # Inject stealth scripts before any page script executes
        await context.add_init_script(STEALTH_INIT_SCRIPT)
        return context

    async def fetch(
        self,
        url: str,
        scroll: bool = True,
        max_scrolls: int = 5,
        scroll_delay_ms: int = 800,
        timeout_ms: int = 30_000,
        screenshot: bool = False,
        load_more: int = 0,
    ) -> str:
        """Fetch a URL and return the full rendered DOM HTML with stealth and dynamic scrolling.

        Steps:
        1. Opens a browser context: desktop Chrome headers and viewport (Chromium), or
           Camoufox's own fingerprint.
        2. Chromium only: injects the stealth script (see STEALTH_INIT_SCRIPT).
        3. Navigates with resilient fallback: waits for `domcontentloaded`, then attempts
           `networkidle` with a graceful grace period.
        4. Dismisses cookie/consent popups.
        5. Dynamically scrolls down the page if `scroll=True` to trigger infinite-scroll/lazy loading.
        6. Returns the full rendered HTML.

        Args:
            url: The target URL to fetch.
            scroll: If True, dynamically scrolls the page down to hydrate lazy elements.
            max_scrolls: Number of dynamic scroll steps (default 5).
            scroll_delay_ms: Milliseconds to pause between scroll increments (default 800).
            timeout_ms: Maximum navigation timeout in milliseconds (default 30,000).
            screenshot: Also capture the top of the rendered page as a JPEG
                into :attr:`last_screenshot` (for showing it in the UI).
            load_more: Press a "Load more" / "Show more" button up to this
                many times, for lists that grow in place (0 = never).

        Returns:
            The rendered HTML content as a string.

        Raises:
            RuntimeError: If Navigator was not initialized via async context manager.
            BadCertificateError: If the site's certificate isn't accepted and
                ``allow_bad_certs`` is off.
        """
        if self._browser is None:
            raise RuntimeError("Navigator must be used as an async context manager.")

        await check_public_url_async(url)  # before a browser is opened for it

        # The certificate is checked first even when a bad one is allowed, so only
        # sites that really have one are opened without the check, and reported.
        host = urlsplit(url).netloc
        options = (scroll, max_scrolls, scroll_delay_ms, timeout_ms, screenshot, load_more)
        try:
            return await self._read(url, *options, ignore_certificate=host in self.bad_certificates)
        except BadCertificateError as e:
            if not self.allow_bad_certs:
                raise
            logger.warning("%s; opening it anyway, as asked.", e.problem)
            self.bad_certificates[host] = e.problem
            return await self._read(url, *options, ignore_certificate=True)

    async def _read(
        self,
        url: str,
        scroll: bool,
        max_scrolls: int,
        scroll_delay_ms: int,
        timeout_ms: int,
        screenshot: bool,
        load_more: int,
        ignore_certificate: bool,
    ) -> str:
        """:meth:`fetch`, once, with or without the check of the site's certificate."""
        if self.browser_name == "camoufox":
            # Camoufox sets its own consistent fingerprint (agent, screen, locale,
            # timezone); overriding any of it would create the mismatches it avoids.
            context: BrowserContext = await self._browser.new_context(ignore_https_errors=ignore_certificate)
        else:
            context = await self._new_chromium_context(ignore_certificate)
        rebound = await _guard_requests(context)
        page: Page = await context.new_page()
        failed: list[str] = []  # addresses that didn't open; the last one can be where a redirect led
        page.on("requestfailed", lambda request: failed.append(request.url) if request.is_navigation_request() else None)

        try:
            # Resilient navigation: wait for domcontentloaded first, then try networkidle
            network_idle = False
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                # Give a short window for network to settle without hanging forever on background websockets
                try:
                    await page.wait_for_load_state("networkidle", timeout=5000)
                    network_idle = True
                except Exception:
                    pass
            except PlaywrightTimeoutError:
                logger.warning("domcontentloaded timed out for %s; attempting to read partial DOM", url)
            except PlaywrightError as e:
                bad = CERTIFICATE_ERROR_RE.search(str(e))
                if not bad:
                    raise
                raise BadCertificateError(urlsplit(failed[-1] if failed else url).netloc, bad.group(1)) from e

            if not await self._wait_out_challenge(page):
                raise BlockedError(self._blocked_message(url))

            # Allow single-page application hydration (e.g. Next.js / React splash screens)
            await page.wait_for_timeout(SETTLE_MS_AFTER_IDLE if network_idle else SETTLE_MS_STILL_BUSY)

            # Auto-dismiss cookie dialogs
            await self._dismiss_cookie_banner(page)

            # Execute dynamic scrolling if requested
            if scroll and max_scrolls > 0:
                await self._scroll_page(page, steps=max_scrolls, delay_ms=scroll_delay_ms)
                # Some banners (Naukri's) only appear after a few seconds or on scroll.
                await self._dismiss_cookie_banner(page)

            #: Presses of a "Load more" button that added content (see :meth:`_load_more`).
            self.load_more_presses = await self._load_more(page, load_more) if load_more > 0 else 0

            html: str = await self._content(page)
            if rebound:  # a private answer was seen: show nothing of this page
                raise UnsafeURLError("That address is on this server's own network, so it can't be scraped.")
            if self._is_bot_check(html):
                raise BlockedError(self._blocked_message(url))
            self.last_screenshot = await self._screenshot(page) if screenshot else None
        finally:
            await context.close()

        return html
