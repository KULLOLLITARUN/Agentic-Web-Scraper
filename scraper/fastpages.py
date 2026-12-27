"""
fastpages.py
~~~~~~~~~~~~
Reads later pages of a run without a browser, when the site allows it.

A browser takes about ten seconds a page (render, scroll, picture); a plain
request takes about one. But a plain request sees only the HTML the server
sends: nothing a script adds. So it has to earn its place. The first page is
always read in the browser and then fetched plainly as well; later pages are
fetched plainly only if that copy shows the same text, the same values the
user asked for and the same "next" link. A later page that is refused, is a bot
check, is much shorter than page 1 or repeats the page before it is read in the
browser instead.

Uses curl_cffi, which connects the way Chrome does (some sites refuse other
clients). Without it, every page is read in the browser.
"""

import asyncio
import codecs
import importlib.util
import logging
import time
import warnings
from collections import Counter
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlsplit

from bs4.dammit import EncodingDetector

from scraper.challenge import is_human_check_page
from scraper.pagination import find_next_page, page_fingerprint
from scraper.safety import UnsafeURLError, address_is_public, allow_private, check_public_url_async

logger = logging.getLogger("ai_scraper.fastpages")

FAST_MISSING = "curl_cffi isn't installed. Run: pip install curl_cffi"

#: Seconds one page may take, redirects included.
TIMEOUT = 20.0
MAX_REDIRECTS = 5
#: The largest page read, after unpacking.
MAX_BYTES = 10 * 1024 * 1024
#: Seconds between two requests to the site; more when its robots.txt asks for more.
PAUSE = 1.0
#: A site that asks for a longer pause than this is left to the (slower) browser.
MAX_PAUSE = 10.0
#: Share of text lines, and of each field's values, that must be the same as in the browser.
SAME_SHARE = 0.9
#: A later page with less text than this share of page 1's is read in the browser.
SHORT_SHARE = 0.5
#: After this many pages that had to go back to the browser, the rest of the run stays there.
MAX_MISSES = 2
#: Answers that mean "not like this": the site isn't asked this way again.
REFUSED = (401, 402, 403, 407, 429, 503)

#: Turns a page's HTML and address into the text the model would read.
Distill = Callable[[str, str], Awaitable[str]]


def curl_cffi_installed() -> bool:
    """Whether the package that fetches pages without a browser is there."""
    return importlib.util.find_spec("curl_cffi") is not None


class FastPageError(RuntimeError):
    """The page can't be read without a browser. The message says why, as part of a sentence."""

    def __init__(self, reason: str, refused: bool = False) -> None:
        super().__init__(reason)
        #: The site turned the request away, so it shouldn't be tried again.
        self.refused = refused


def decode(body: bytes, header_charset: str | None) -> str:
    """The page as text, with the character set a browser would choose."""
    if body.startswith(codecs.BOM_UTF8):
        return body.decode("utf-8-sig", errors="replace")
    name = (header_charset or EncodingDetector.find_declared_encoding(body, is_html=True) or "utf-8").lower()
    if name in ("iso-8859-1", "latin-1", "latin1", "ascii", "us-ascii"):
        name = "cp1252"  # what browsers use for these names
    try:
        return body.decode(name, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def same_share(one: str, other: str) -> float:
    """How alike two texts are: the lines both have, as a share of the longer one's."""
    a, b = (Counter(line.strip() for line in text.splitlines() if line.strip()) for text in (one, other))
    longest = max(a.total(), b.total())
    return (a & b).total() / longest if longest else 1.0


def _values(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [v for inner in value.values() for v in _values(inner)]
    if isinstance(value, list):
        return [v for inner in value for v in _values(inner)]
    if value is None or isinstance(value, bool):
        return []
    text = " ".join(str(value).split()).casefold()
    return [text] if text else []


def missing_field(browser_text: str, fast_text: str, records: list[Any]) -> str | None:
    """A field whose values the browser's text has and the plain copy mostly doesn't, if any.

    Text can be 95% the same and still lack the one thing asked for, such as
    prices that a script fills in.
    """
    seen, plain = (" ".join(text.split()).casefold() for text in (browser_text, fast_text))
    found: Counter[str] = Counter()
    kept: Counter[str] = Counter()
    for record in records:
        for name, value in record.items() if isinstance(record, dict) else [("value", record)]:
            for text in _values(value):
                if text in seen:
                    found[name] += 1
                    kept[name] += text in plain
    return next((name for name in found if kept[name] < found[name] * SAME_SHARE), None)


class FastPages:
    """Fetches the later pages of one run without a browser. Off until :meth:`prove` succeeds.

    Args:
        distill: Turns HTML into the text the model reads.
    """

    def __init__(self, distill: Distill) -> None:
        self._distill = distill
        self._session: Any = None
        self._last_request = 0.0
        self._pause = PAUSE
        self._misses = 0
        self._first_length = 0
        #: The fingerprint of page 1 as a plain request shows it, which can differ from the browser's.
        self._first_print = ""
        #: The text of the page fetched before this one, to notice a site that sends it again.
        self._before = ""
        #: Where the last page came from, after redirects: its links are relative to this.
        self.address = ""
        #: Whether the next page may be fetched without the browser.
        self.ready = False

    async def __aenter__(self) -> "FastPages":
        return self

    async def __aexit__(self, *_: Any) -> None:
        self.ready = False
        if self._session is not None:
            await self._session.close()
            self._session = None

    # ── Deciding ─────────────────────────────────────────────────────────────

    async def prove(
        self, url: str, browser_html: str, records: list[Any], next_url: str, pause: float | None = None
    ) -> None:
        """Fetch page 1 plainly and turn :attr:`ready` on if it shows what the browser saw.

        *pause* is the wait between requests that the site's robots.txt asks for.
        Raises :class:`FastPageError` with the reason when it doesn't.
        """
        if pause and pause > MAX_PAUSE:
            raise FastPageError(f"the site asks for {pause:g} seconds between pages")
        self._pause = max(PAUSE, pause or 0)
        html = await self._get(url)
        text = await self._distill(html, url)
        if is_human_check_page(html, text):
            raise FastPageError("the site showed a bot check", refused=True)
        seen = await self._distill(browser_html, url)
        if same_share(seen, text) < SAME_SHARE:
            raise FastPageError("the page needs a browser to show all of its text")
        field = missing_field(seen, text, records)
        if field:
            raise FastPageError(f"“{field}” only shows in a browser")
        if await asyncio.to_thread(find_next_page, html, url) != next_url:
            raise FastPageError("the link to the next page only shows in a browser")
        self._first_length, self._before = len(text), text
        self._first_print = await asyncio.to_thread(page_fingerprint, html)
        self.ready = True

    def missed(self, error: FastPageError) -> None:
        """Count a page that had to go back to the browser; stop trying after a few, or a refusal."""
        self._misses += 1
        if error.refused or self._misses >= MAX_MISSES:
            self.ready = False

    # ── Reading ──────────────────────────────────────────────────────────────

    async def read(self, url: str, seen_pages: set[str]) -> str:
        """The HTML of a later page, or :class:`FastPageError` when the browser should read it.

        *seen_pages* holds the fingerprints of the pages read so far. A repeated
        page is not taken at its word: a site whose paging runs on scripts sends
        page 1 to every plain request, and the browser would see another page.
        """
        html = await self._get(url)
        text = await self._distill(html, url)
        before, self._before = self._before, text
        if is_human_check_page(html, text):
            raise FastPageError("the site showed a bot check", refused=True)
        if len(text) < self._first_length * SHORT_SHARE:
            raise FastPageError("it has much less text than the first page")
        fingerprint = await asyncio.to_thread(page_fingerprint, html)
        if same_share(before, text) >= SAME_SHARE or fingerprint in seen_pages or fingerprint == self._first_print:
            raise FastPageError("it looks the same as an earlier page")
        return html

    async def _get(self, url: str) -> str:
        """One page, following redirects by hand so that each address is checked first."""
        await asyncio.sleep(max(0.0, self._last_request + self._pause - time.monotonic()))
        try:
            return await asyncio.wait_for(self._follow(url), TIMEOUT)
        except (asyncio.TimeoutError, TimeoutError):
            raise FastPageError(f"the site didn't answer in {TIMEOUT:g} seconds") from None
        except UnsafeURLError as e:  # the browser's own check decides what the user is told
            raise FastPageError("its address isn't on the public internet", refused=True) from e
        except FastPageError:
            raise
        except Exception as e:  # curl_cffi's own errors; whatever it is, the browser can still read the page
            logger.info("Plain request to %s failed: %r", url, e)
            raise FastPageError("the connection failed") from e
        finally:
            self._last_request = time.monotonic()

    async def _follow(self, url: str) -> str:
        from curl_cffi.requests import AsyncSession

        if self._session is None:
            # On Windows curl_cffi says that it starts a helper thread; there is nothing to do about it.
            warnings.filterwarnings("ignore", message=r"\s*Proactor event loop")
            self._session = AsyncSession(impersonate="chrome", allow_redirects=False, timeout=TIMEOUT)
        for _ in range(MAX_REDIRECTS + 1):
            if urlsplit(url).scheme.lower() not in ("http", "https"):
                raise FastPageError("it leads to an address that isn't a web page")
            await check_public_url_async(url)
            response = await self._session.get(url, stream=True)
            try:
                # The name can give another address now than it did to the check above.
                if not allow_private() and not address_is_public(response.primary_ip):
                    raise UnsafeURLError(f"{urlsplit(url).hostname} answered from a private address")
                status = response.status_code
                location = response.headers.get("location")
                if 300 <= status < 400 and location:
                    url = urljoin(url, location)
                    continue
                if status != 200:
                    raise FastPageError(f"the site answered with error {status}", refused=status in REFUSED)
                if "html" not in (response.headers.get("content-type") or "").lower():
                    raise FastPageError("it isn't an HTML page")
                body = bytearray()
                async for chunk in response.aiter_content():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise FastPageError("the page is too large")
                self.address = url
                return decode(bytes(body), response.charset_encoding)
            finally:
                await response.aclose()
        raise FastPageError("it redirects too many times")
