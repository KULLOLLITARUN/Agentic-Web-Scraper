"""
pipeline.py
~~~~~~~~~~~
Main orchestrator: wires Navigator → Distiller → Brain → Validator together
with an agentic self-healing retry loop, optionally across several pages.
"""

import asyncio
import base64
import logging
from typing import Any, Callable, Iterable

from scraper.navigator import BlockedError, Navigator, camoufox_installed
from scraper.distiller import Distiller, wanted_attributes
from scraper.brain import Brain, InputTooLargeError, PROMPT_VERSION, SYSTEM_PROMPT
from scraper.cache import ExtractionCache
from scraper.challenge import HUMAN_CHECK_HINT, HUMAN_CHECK_MESSAGE, human_check_in_text, is_human_check_page
from scraper.chunking import CHUNK_CHARS, OVERLAP_CHARS, merge_items, rest_after, split_text
from scraper.fastpages import FAST_MISSING, FastPageError, FastPages, curl_cffi_installed
from scraper.locate import find_links, locate_records
from scraper.pagination import find_next_page, page_fingerprint
from scraper.robots import RobotsChecker, RobotsDisallowed
from scraper.safety import UnsafeURLError
from scraper.validator import (
    EmptyResultError, SchemaMismatchError, Validator, ValidationError, fields_with_decimals, fully_typed_fields,
    parse_schema_fields,
)
from scraper.wrapper import (
    SPOT_CHECK_AGREEMENT, SPOT_CHECK_EVERY, Wrapper, WrapperStore, agreement,
    apply as apply_wrapper, learn as learn_wrapper,
)

logger = logging.getLogger("ai_scraper")

#: How page text is given to the model: one line per text node, or markdown-lite.
PAGE_FORMATS = ("text", "markdown")
#: Who reads each page: the model every time; the model first and then learned
#: selectors; or only selectors saved earlier, with no model at all.
READ_MODES = ("model", "hybrid", "selectors")

# A later page with fewer records than this share of the smallest earlier
# page (when earlier pages had at least SHORT_PAGE_MIN each) is read once
# more: on Naukri a weak retry once returned 3 of a page's 20 jobs.
SHORT_PAGE_SHARE = 0.5
SHORT_PAGE_MIN = 10
#: Times the text after the last item is read again when more items follow it.
MAX_REST_READS = 2
#: How many times a text refused as too long for one request is halved (12,000
#: characters become pieces of about 6,000, 3,000, then 1,500).
MAX_SPLITS = 3
#: Text shorter than this is not split further: it can't be the cause.
MIN_SPLIT_CHARS = 1_000
#: How many "next" pages in a row may turn out to repeat a page already read
#: before pagination stops (some sites link page 1 to a numbered copy of itself).
MAX_REPEATED_PAGES = 3


class _RepeatedPage(Exception):
    """The page just fetched shows what an earlier page showed; it is skipped, not read."""

    def __init__(self, raw_html: str) -> None:
        super().__init__("same content as an earlier page")
        self.raw_html = raw_html


def _open_cache() -> ExtractionCache | None:
    try:
        return ExtractionCache()
    except Exception as e:  # e.g. a read-only folder: run without the cache
        logger.warning("Extraction cache unavailable, continuing without it: %s", e)
        return None


def _open_wrappers() -> WrapperStore | None:
    try:
        return WrapperStore()
    except Exception as e:  # e.g. a read-only folder: run without learned selectors
        logger.warning("Selector store unavailable, continuing without it: %s", e)
        return None


class _RunBrowser:
    """The browser of one run. When a site blocks it, :meth:`another` opens Camoufox in its place.

    Only one browser is open at a time.
    """

    def __init__(self, browser: str, **options: Any) -> None:
        self.name = browser
        self._options = options
        self.nav: Navigator | None = None
        #: Set when Camoufox had to be used although another browser was asked for.
        self.switched = False
        #: Camoufox was already opened afresh for the current page.
        self.relaunched = False

    async def __aenter__(self) -> "_RunBrowser":
        await self._open(self.name)
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self._close()

    async def _open(self, name: str) -> None:
        nav = Navigator(browser=name, **self._options)
        await nav.__aenter__()
        self.nav, self.name = nav, name

    async def _close(self) -> None:
        nav, self.nav = self.nav, None
        if nav is not None:
            await nav.__aexit__(None, None, None)

    async def another(self) -> bool:
        """Open a browser that may get past the block; False when there is none left to try.

        A fresh Camoufox is worth one more try: whether it passes a check differs
        from launch to launch.
        """
        again = self.name == "camoufox"
        if self.relaunched if again else not camoufox_installed():
            return False
        await self._close()
        try:
            await self._open("camoufox")
        except RuntimeError as e:
            logger.warning("Camoufox could not be used instead: %s", e)
            return False
        self.relaunched = again
        self.switched = self.switched or not again
        return True


class ScraperPipeline:
    """End-to-end scraping pipeline with agentic self-healing retries.

    The pipeline coordinates four sub-components:

    * :class:`~scraper.navigator.Navigator` — renders the page in a headless browser.
    * :class:`~scraper.distiller.Distiller` — converts HTML to clean plain text.
    * :class:`~scraper.brain.Brain` — sends text + schema to the AI model.
    * :class:`~scraper.validator.Validator` — validates the JSON and feeds errors
      back into the LLM for automatic correction.

    Args:
        max_retries: Maximum number of LLM extraction + validation attempts
            before giving up.  Defaults to ``3``.
        allow_bad_certs: Read a site even when its certificate doesn't prove it
            is the real one (with a warning) instead of stopping.
        fast_pages: Read pages after the first without the browser when the site
            sends the same content that way (see :mod:`scraper.fastpages`). Those
            pages have no picture.
    """

    def __init__(
        self,
        max_retries: int = 3,
        model: str | None = None,
        api_key: str | None = None,
        max_chars: int | None = None,
        use_cache: bool = True,
        respect_robots: bool = True,
        page_format: str = "text",
        learn_selectors: bool = False,
        read_mode: str | None = None,
        allow_bad_certs: bool = False,
        fast_pages: bool = False,
    ) -> None:
        self.max_retries = max_retries
        #: ``learn_selectors=True`` is the older way to ask for "hybrid".
        self._mode = read_mode or ("hybrid" if learn_selectors else "model")
        if self._mode not in READ_MODES:
            raise ValueError(f"Unknown read_mode {self._mode!r}; use one of {', '.join(READ_MODES)}.")
        if page_format not in PAGE_FORMATS:
            raise ValueError(f"Unknown page_format {page_format!r}; use one of {', '.join(PAGE_FORMATS)}.")
        self._markdown = page_format == "markdown"
        self._distiller = Distiller(max_chars) if max_chars else Distiller()
        # Reading with saved selectors needs no model, so it needs no API key either.
        self._brain = Brain(api_key=api_key, model=model) if self._mode != "selectors" else None
        self._validator = Validator()
        self._robots = RobotsChecker(verify=not allow_bad_certs) if respect_robots else None
        self._allow_bad_certs = allow_bad_certs
        self._fast_pages = fast_pages
        #: Pages of the last run that were read without the browser.
        self.fast_read: list[int] = []
        self._cache = _open_cache() if use_cache else None
        #: Learned selectors per site and request; None unless learn_selectors is on.
        self._wrappers = _open_wrappers() if self._mode != "model" else None
        #: Pages of the last run that were read with learned selectors, without the model.
        self.selector_pages: list[int] = []
        #: Set between reading a page with learned selectors and learning from the model's answer.
        self._spot: list[Any] | None = None
        self._stale: Wrapper | None = None
        #: Why the last page was not read with saved selectors (for the "selectors" mode's error).
        self._why_not: str | None = None
        #: Fields the selectors used for the last page can't read (see Wrapper.blank).
        self._blank: list[str] = []
        #: Why no selectors were saved from the model's last answer, when it was not possible.
        self.selector_notice: str | None = None
        #: While True the cache is written but not read: a page read again because
        #: the first read found too little must not get the same answer back.
        self._refresh = False
        #: The step currently running (fetch, distill, infer, validate, done).
        self.step = "idle"
        self._on_event: Callable[[dict[str, Any]], None] | None = None
        self._screenshots = False
        self._layout: dict | None = None
        #: Fingerprints of the pages read so far in this run (see page_fingerprint).
        self._seen_pages: set[str] = set()
        self._fingerprint = ""

    def _emit(self, event_type: str, **fields: Any) -> None:
        """Report progress to the ``on_event`` callback, if one was given."""
        if event_type == "step":
            self.step = fields["step"]
        if self._on_event is not None:
            self._on_event({"type": event_type, **fields})

    def _warn(self, warnings: list[str], message: str) -> None:
        warnings.append(message)
        logger.warning(message)
        self._emit("warning", message=message)

    async def run(
        self,
        url: str,
        schema_description: str,
        expect_list: bool = True,
        scroll: bool = True,
        max_scrolls: int = 5,
        load_more: int = 0,
        headless: bool = True,
        browser: str = "chromium",
        on_event: Callable[[dict[str, Any]], None] | None = None,
        max_pages: int = 1,
        screenshots: bool = False,
        start_page: int = 1,
        start_items: int = 0,
        visited: Iterable[str] = (),
        seen_pages: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Fetch *url*, extract data matching *schema_description*, and return it.

        For each page (up to *max_pages*, following "next page" links):

        1. **Navigator** — fetch the fully-rendered HTML.
        2. **Distiller** — strip noise and produce clean text.
        3. **Brain** — ask the AI model to extract JSON matching the schema.
        4. **Validator** — parse and validate the JSON; on failure, feed the
           error back to the LLM and retry (up to *max_retries* times).

        Items from every page are combined into one list.

        Args:
            url: The target URL to scrape.
            schema_description: Natural-language description of the data to
                extract.  Example: ``"A JSON array of objects, each with keys
                'title' (str) and 'price' (str)."``.
            expect_list: If ``True`` (default), the LLM output must be a
                non-empty JSON array.  Set to ``False`` for single-object
                extraction (which only ever reads the first page).
            on_event: Optional callback receiving progress events as they
                happen: ``{"type": "step", "step": ...}`` when a step starts
                (``fetch`` also carries ``page``, ``max_pages`` and ``url``),
                ``{"type": "retry", ...}`` when an attempt fails validation,
                ``{"type": "page_done", "page", "items", "total_items"}`` after
                each page (for a list also ``records``, the page's records) and ``{"type": "warning", "message": ...}`` for
                incomplete data.
            max_pages: How many pages to read by following "next" links.
                Stops early when there is no next link.
            start_page: Go on with a run that stopped early: *url* is then this
                page of the list, and *max_pages* still counts from page 1.
            start_items: How many records the earlier pages gave.
            visited: Addresses the earlier part opened, so it isn't led back to them.
            seen_pages: The ``fingerprint`` of each earlier page (from its
                ``page_done`` event), so a copy of one is skipped.

        Returns:
            A ``dict`` with the following keys:

            * ``url`` (*str*) — the scraped URL.
            * ``items_count`` (*int*) — number of extracted items (1 for
              non-list results).
            * ``data`` (*Any*) — the validated, parsed data.
            * ``pages_scraped`` (*int*) — how many pages this run read.
            * ``warnings`` (*list[str]*) — reasons the data may be incomplete
              (page text cut off, model output cut off, a later page failed).
            * ``fast_pages`` (*list[int]*) — pages read without the browser.
            * ``stopped_at`` (*dict | None*) — ``{"page", "url"}`` of the later page
              that failed, when it is worth going on from there.

        Raises:
            RuntimeError: If the first page can't be extracted after all
                retry attempts.  A failure on a later page stops pagination
                with a warning instead, keeping the items found so far.
        """
        self._on_event = on_event
        self._screenshots = screenshots
        self.selector_pages = []
        self.selector_notice = None
        self.fast_read = []
        if self._mode == "selectors":
            if not expect_list:
                raise ValueError("Saved selectors only read lists of records. Use Hybrid or Model for a single record.")
            if self._wrappers is None:
                raise RuntimeError("Saved selectors are not available (the selector store could not be opened).")
        max_pages = max_pages if expect_list else 1
        multi = max_pages > 1
        if start_page > max_pages:
            raise ValueError(f"Page {start_page} is past the limit of {max_pages} pages.")

        items: list[Any] = []
        single: Any = None
        warnings: list[str] = []
        visited = set(visited)
        page_url: str | None = url
        pages_scraped = start_page - 1
        stopped_at: dict[str, Any] | None = None
        page_counts: list[int] = []
        untrusted: set[str] = set()  # certificate problems already reported
        repeats = 0  # "next" pages in a row that showed what an earlier page showed
        self._seen_pages = set(seen_pages)
        self._human_check_text = False
        told_switched = False
        told_decimals: set[str] = set()

        async def distill(html: str, address: str) -> str:
            return await self._distill(html, address, schema_description)

        async with (
            _RunBrowser(browser, headless=headless, allow_bad_certs=self._allow_bad_certs) as opened,
            FastPages(distill) as fast,
        ):
            while page_url and pages_scraped < max_pages:
                page = pages_scraped + 1
                visited.add(page_url)
                prefix = f"Page {page}: " if multi else ""
                try:
                    if self._robots is not None:
                        unchecked = await self._robots.check(page_url)
                        if unchecked:
                            self._warn(warnings, unchecked)
                    usual = min(page_counts) if page_counts and min(page_counts) >= SHORT_PAGE_MIN else None
                    data, raw_html, page_warnings = await self._scrape_unblocked(
                        opened, fast, page_url, page, max_pages, schema_description,
                        expect_list, scroll, max_scrolls, usual=usual, load_more=load_more,
                    )
                except _RepeatedPage as repeat:
                    # The site's "next" led back to a page already read (the first
                    # page's "next" can be a numbered copy of itself). Don't count
                    # or read it again; go on from the link it has.
                    repeats += 1
                    logger.info("%s shows the same content as an earlier page; skipping it.", page_url)
                    self._emit("page_skipped", page=page, url=page_url, reason="same content as an earlier page")
                    page_url = (
                        self._next_page(repeat.raw_html, page_url, visited) if repeats <= MAX_REPEATED_PAGES else None
                    )
                    continue
                except Exception as e:
                    if page == start_page:
                        raise
                    self._warn(warnings, f"Stopped after page {page - 1}: page {page} ({page_url}) failed: {e}")
                    if not isinstance(e, (RobotsDisallowed, UnsafeURLError)):  # those would only stop it again
                        stopped_at = {"page": page, "url": page_url}
                    break

                repeats = 0
                pages_scraped = page
                if opened.switched and not told_switched:
                    told_switched = True
                    self._warn(warnings, (
                        "The site blocked the normal browser, so the stealth browser (Camoufox) was used"
                        + (f" from page {page} on." if page > 1 else ".")
                    ))
                for problem in getattr(opened.nav, "bad_certificates", {}).values():
                    if problem not in untrusted:  # once per site, not on every page
                        untrusted.add(problem)
                        self._warn(warnings, f"{problem}. It was opened anyway, as you asked, so check that the records look right.")
                for message in page_warnings:
                    self._warn(warnings, prefix + message)
                for name in fields_with_decimals(data, parse_schema_fields(schema_description)):
                    if name not in told_decimals:  # once per field, not on every page
                        told_decimals.add(name)
                        self._warn(warnings, f'"{name}" has decimals on the page, so the exact numbers were kept instead of whole ones.')
                if expect_list:
                    if page in self.fast_read:
                        await self._emit_links(page, start_items + len(items), data, raw_html, fast.address or page_url)
                    else:
                        self._emit_highlights(page, start_items + len(items), data)
                    items.extend(data)
                    page_counts.append(len(data))
                else:
                    single = data
                this_url = page_url
                page_url = self._next_page(raw_html, page_url, visited) if page < max_pages else None
                self._emit(
                    "page_done", page=page, items=len(data) if expect_list else 1,
                    total_items=start_items + len(items) if expect_list else 1,
                    **({"records": data} if expect_list else {}),
                    # What it takes to go on from here if the run stops.
                    **({"fingerprint": self._fingerprint} if multi else {}),
                    **({"next_url": page_url} if page_url else {}),
                )

                if self._fast_pages and page == start_page and page_url:
                    await self._try_fast_pages(opened, fast, this_url, raw_html, data, page_url, warnings)

        self._emit("step", step="done")

        data = items if expect_list else single
        return {
            "url": url,
            "items_count": len(items) if expect_list else 1,
            "data": data,
            "pages_scraped": pages_scraped - start_page + 1,
            "warnings": warnings,
            "selector_pages": list(self.selector_pages),
            "read_mode": self._mode,
            "selector_notice": self.selector_notice,
            "fast_pages": list(self.fast_read),
            "stopped_at": stopped_at,
        }

    async def _distill(self, raw_html: str, url: str, schema_description: str) -> str:
        """The page as the text the model reads. Parsing is CPU-bound, so it runs off the event loop."""
        return await asyncio.to_thread(
            self._distiller.distill, raw_html, url, markdown=self._markdown, request=schema_description,
            **wanted_attributes(schema_description),
        )

    async def _try_fast_pages(
        self, opened: _RunBrowser, fast: FastPages, url: str, raw_html: str, data: list[Any], next_url: str,
        warnings: list[str],
    ) -> None:
        """After the first page: find out whether the later pages can be read without the browser."""
        try:
            if not curl_cffi_installed():
                raise FastPageError(FAST_MISSING)
            if opened.name == "camoufox":
                raise FastPageError("the site needs the stealth browser")
            if getattr(opened.nav, "bad_certificates", None):
                raise FastPageError("the site has a bad security certificate")
            if getattr(opened.nav, "load_more_presses", 0):
                raise FastPageError("the list grows with a “Load more” button")
            pause = self._robots.crawl_delay(url) if self._robots is not None else None
            await fast.prove(url, raw_html, data, next_url, pause)
        except FastPageError as e:
            self._warn(warnings, f"Later pages were read in the browser as usual, not the faster way: {e}.")
            return
        logger.info("The page is the same without the browser; reading later pages without it.")
        self._emit("fast_pages_on")

    def _emit_highlights(self, page: int, first: int, records: list[Any]) -> None:
        """Tell the UI where this page's records are on its screenshot."""
        layout = getattr(self, "_layout", None)
        if not layout:
            return
        try:
            boxes = locate_records(records, layout)
        except Exception as e:  # highlights are optional
            logger.warning("Locating records failed: %s", e)
            return
        if boxes:
            self._emit("highlights", page=page, boxes=[{"i": first + i, **box} for i, box in sorted(boxes.items())])

    async def _emit_links(self, page: int, first: int, records: list[Any], raw_html: str, url: str) -> None:
        """Tell the UI each record's own address on a page read without the browser, which has no picture to mark."""
        if not self._screenshots:  # nobody is looking
            return
        try:
            links = await asyncio.to_thread(find_links, records, raw_html, url)
        except Exception as e:  # links are optional
            logger.warning("Finding the records' links failed: %s", e)
            return
        if links:
            self._emit("links", page=page, links=[{"i": first + i, "href": href} for i, href in sorted(links.items())])

    @staticmethod
    def _next_page(raw_html: str, page_url: str, visited: set[str]) -> str | None:
        """The next unvisited page linked from this one, if any."""
        next_url = find_next_page(raw_html, page_url)
        if next_url is None or next_url in visited:
            logger.info("No new next page after %s; stopping.", page_url)
            return None
        return next_url

    async def _scrape_unblocked(
        self, opened: _RunBrowser, fast: FastPages, url: str, page: int, *args: Any, **options: Any
    ) -> tuple[Any, str, list[str]]:
        """:meth:`_scrape_page`, tried again in the browser, or in another one, when the page can't be read this way."""
        if fast.ready and opened.name != "camoufox":
            try:
                result = await self._scrape_page(opened.nav, url, page, *args, fast=fast, **options)
                self.fast_read.append(page)
                return result
            except FastPageError as e:
                fast.missed(e)
                logger.info("Page %d goes back to the browser: %s", page, e)
                self._emit("fast_page_failed", page=page, reason=str(e), off=not fast.ready)
        opened.relaunched = False
        while True:
            try:
                return await self._scrape_page(opened.nav, url, page, *args, **options)
            except BlockedError as e:
                logger.info("Blocked in %s: %s", opened.name, e)
                if not await opened.another():
                    raise
                self._emit("browser_switched", page=page, browser=opened.name, again=opened.relaunched)

    async def _scrape_page(
        self,
        nav: Navigator,
        url: str,
        page: int,
        max_pages: int,
        schema_description: str,
        expect_list: bool,
        scroll: bool,
        max_scrolls: int,
        usual: int | None = None,
        load_more: int = 0,
        fast: FastPages | None = None,
    ) -> tuple[Any, str, list[str]]:
        """Fetch, distil and extract one page. Returns ``(data, raw_html, warnings)``.

        *usual* is the fewest records an earlier page had; a page coming back
        with far fewer is read once more and the larger result kept.

        With *fast* the page is fetched without the browser. Whenever it then looks
        wrong, :class:`FastPageError` is raised, so that the browser reads it.
        """
        # ── Step 1: Fetch ────────────────────────────────────────────────────
        self._emit("step", step="fetch", page=page, max_pages=max_pages, url=url, **({"fast": True} if fast else {}))
        logger.info(
            "[1/5] Navigator: Fetching %s (page %d/%d, scroll=%s, max_scrolls=%d)",
            url,
            page,
            max_pages,
            scroll,
            max_scrolls,
        )
        if fast:
            raw_html: str = await fast.read(url, self._seen_pages)
            shot = None
        else:
            raw_html = await nav.fetch(
                url, scroll=scroll, max_scrolls=max_scrolls, screenshot=self._screenshots, load_more=load_more
            )
            presses = getattr(nav, "load_more_presses", 0)
            if presses:
                self._emit("loaded_more", page=page, presses=presses)
            shot = getattr(nav, "last_screenshot", None) if self._screenshots else None
        self._layout = shot.get("layout") if shot else None
        if shot:
            # Shown in the UI next to the results; never stored in the result.
            self._emit(
                "screenshot",
                page=page,
                width=shot["width"],
                height=shot["height"],
                image="data:image/jpeg;base64," + base64.b64encode(shot["jpeg"]).decode("ascii"),
            )

        # ── A "next" page that repeats an earlier one is skipped, not read twice ──
        fingerprint = await asyncio.to_thread(page_fingerprint, raw_html)
        if fingerprint in self._seen_pages:
            raise _RepeatedPage(raw_html)
        self._seen_pages.add(fingerprint)
        self._fingerprint = fingerprint

        # ── Learned selectors: read the page without the model when they fit ──
        read = await self._read_with_selectors(raw_html, url, page, schema_description, expect_list, usual, bool(fast))
        if read is not None:
            return read, raw_html, self._blank_note()
        if fast and self._why_not:
            self._seen_pages.discard(fingerprint)  # the browser may see the same text
            raise FastPageError(f"the saved selectors don't fit it ({self._why_not})")
        if self._mode == "selectors":
            raise RuntimeError(self._selectors_only_message())

        # ── Step 2: Distil ───────────────────────────────────────────────────
        logger.info("[2/5] Distiller: Cleaning HTML (%d chars raw)", len(raw_html))
        self._emit("step", step="distill", html_chars=len(raw_html))
        cleaned: str = await self._distill(raw_html, url, schema_description)
        logger.info("       %d chars after distillation", len(cleaned))

        # A human check is not content: say so instead of asking the model about it.
        if is_human_check_page(raw_html, cleaned):
            self._seen_pages.discard(fingerprint)  # another browser may be shown the same check
            raise BlockedError(HUMAN_CHECK_MESSAGE)
        self._human_check_text = human_check_in_text(cleaned)

        warnings: list[str] = []
        if self._distiller.truncated:
            warnings.append(
                f"Page text was cut off at {self._distiller.max_chars:,} of "
                f"{self._distiller.full_length:,} characters, so items further "
                "down the page may be missing. Raise 'Max page text' in Settings."
            )

        # ── Steps 3–4: LLM extraction with self-healing retry loop ───────────
        if not expect_list:
            # One record: it's near the top, and one request can't take more.
            if len(cleaned) > CHUNK_CHARS:
                warnings.append(
                    f"Only the first {CHUNK_CHARS:,} of {len(cleaned):,} characters of page text "
                    "were read for a single record."
                )
            data = await self._extract(cleaned[:CHUNK_CHARS], schema_description, False, warnings)
            return data, raw_html, warnings

        parts = split_text(cleaned)

        async def read(found_warnings: list[str]) -> list[Any]:
            if len(parts) == 1:
                items = await self._extract(cleaned, schema_description, True, found_warnings)
            else:
                items = await self._extract_parts(parts, schema_description, found_warnings)
            return await self._read_rest(cleaned, items, schema_description, found_warnings)

        base = list(warnings)  # notes from fetching and distilling
        data = await read(warnings)
        if fast and usual and len(data) < usual * SHORT_PAGE_SHARE:
            self._seen_pages.discard(fingerprint)
            raise FastPageError(f"it gave only {len(data)} records, earlier pages had {usual} or more")
        if usual and len(data) < usual * SHORT_PAGE_SHARE:
            logger.info("Only %d records (earlier pages had %d+); reading the page again.", len(data), usual)
            second = list(base)
            self._refresh = True
            try:
                again = await read(second)
                if len(again) > len(data):
                    data, warnings = again, second
            except Exception as e:  # keep the first result
                logger.warning("Second read failed: %s", e)
            finally:
                self._refresh = False
            if len(data) < usual * SHORT_PAGE_SHARE:
                warnings.append(
                    f"Only {len(data)} records here, while earlier pages had {usual} or more, even after "
                    "reading it twice. The page may really be shorter, or the model missed some; "
                    "try running it again."
                )
        if not warnings:  # only a clean answer is worth learning from
            await self._learn_selectors(raw_html, url, schema_description, data, page)
        return data, raw_html, warnings

    def _try_wrapper(
        self, raw_html: str, wrapper: Wrapper, schema_description: str, usual: int | None
    ) -> tuple[list[Any] | None, str | None]:
        """Read the page with *wrapper*: ``(records, None)``, or ``(None, why it doesn't fit)``.

        The selectors must find the item blocks, fill each field about as often
        as when they were learned, give about as many records as earlier pages
        and pass the same field-type checks as the model's answer.
        """
        records, why = apply_wrapper(raw_html, wrapper)
        if records is not None and usual and len(records) < usual * SHORT_PAGE_SHARE:
            return None, f"only {len(records)} records, earlier pages had {usual} or more"
        if records is not None:
            try:
                records = self._validator.validate_fields(records, parse_schema_fields(schema_description))
            except ValidationError as e:
                return None, f"values did not pass the field checks ({e})"
        return records, why

    def _blank_note(self) -> list[str]:
        """A warning when the selectors just used can't read some of the fields."""
        if not self._blank:
            return []
        names = ", ".join(f'"{name}"' for name in self._blank)
        return [
            f"Left blank by the saved selectors: {names}. No record had a value there on the page they were "
            "learned from. If this page does show one, read it with the AI model instead."
        ]

    def _selectors_only_message(self) -> str:
        if self._why_not is None:
            return (
                "There are no saved selectors for this site and these fields. Read the page once in Hybrid "
                "mode (it saves them), with the same fields, then use Saved selectors only."
            )
        return (
            f"The saved selectors don't fit this page: {self._why_not}. The site may have changed; "
            "read it again in Hybrid mode to learn them again."
        )

    async def _read_with_selectors(
        self,
        raw_html: str,
        url: str,
        page: int,
        schema_description: str,
        expect_list: bool,
        usual: int | None,
        fast: bool = False,
    ) -> list[Any] | None:
        """Records read with selectors learned earlier, or None to ask the model.

        A wrapper that doesn't fit gives way to the one it replaced, if that fits.
        Every SPOT_CHECK_EVERY-th accepted read is not used: the model reads the
        page too and :meth:`_learn_selectors` compares the two answers.

        *fast*: the page came without the browser. A misfit then says nothing about
        the selectors yet, as the browser reads the page next.
        """
        self._spot = None
        self._stale = None
        self._why_not = None
        self._blank = []
        if self._wrappers is None or not expect_list:
            return None
        key = WrapperStore.key(url, schema_description)
        try:
            wrapper = await asyncio.to_thread(self._wrappers.get, key, parse_schema_fields(schema_description))
            if wrapper is None:
                return None
            records, why = await asyncio.to_thread(self._try_wrapper, raw_html, wrapper, schema_description, usual)
            if records is None and wrapper.previous:
                older = Wrapper.from_dict(wrapper.previous)
                back, _ = await asyncio.to_thread(self._try_wrapper, raw_html, older, schema_description, usual)
                if back is not None:
                    wrapper, records = older, back
                    logger.info("Page %d: the newer selectors didn't fit; went back to the ones before.", page)
                    self._emit("selectors_rolled_back", page=page)
            if records is None and fast:
                self._why_not = why
                return None
            if records is None:
                wrapper.rejects += 1
                self._why_not = why
                self._stale = wrapper
                await asyncio.to_thread(self._wrappers.set, key, wrapper)
                logger.info("Learned selectors not used on page %d: %s", page, why)
                self._emit("selectors_rejected", page=page, reason=why)
                return None
            wrapper.uses += 1
            await asyncio.to_thread(self._wrappers.set, key, wrapper)
            if self._mode == "hybrid" and wrapper.uses % SPOT_CHECK_EVERY == 0:  # a check needs the model
                logger.info("Page %d: checking the learned selectors against the model.", page)
                self._spot, self._stale = records, wrapper
                self._emit("selectors_check", page=page)
                return None
        except Exception as e:  # a broken store must not break a run
            logger.warning("Selector store failed: %s", e)
            self._spot = self._stale = None
            self._why_not = f"the selector store failed ({e})"
            return None
        logger.info("Page %d read with learned selectors (%d records, no model call).", page, len(records))
        self.selector_pages.append(page)
        self._blank = wrapper.blank
        self._emit("selectors_used", page=page, items=len(records))
        return records

    async def _learn_selectors(
        self, raw_html: str, url: str, schema_description: str, data: list[Any], page: int
    ) -> None:
        """Keep selectors worked out from the model's answer for the next pages.

        Also settles what :meth:`_read_with_selectors` left open: a spot-check
        (the old selectors are kept if they agree with the model, dropped if
        not) or a page the old selectors didn't fit (they are replaced, and
        remembered for going back, or dropped once they keep failing).
        """
        if self._wrappers is None:
            return
        key = WrapperStore.key(url, schema_description)
        old, checked = self._stale, self._spot
        try:
            if old is not None and checked is not None:
                share = agreement(old, checked, data)
                if share >= SPOT_CHECK_AGREEMENT:
                    logger.info("Learned selectors agree with the model on %.0f%% of values.", share * 100)
                    self._emit("selectors_checked", page=page, agreement=round(share, 3))
                    return
                old.drifts += 1
                logger.warning("Learned selectors disagree with the model (%.0f%% agree); learning them again.", share * 100)
                self._emit("selectors_drift", page=page, agreement=round(share, 3))
            wrapper, why = await asyncio.to_thread(
                learn_wrapper, raw_html, data, parse_schema_fields(schema_description)
            )
            if wrapper is not None:
                if old is not None and checked is None:
                    wrapper.replacing(old)  # a layout change: keep the old one in case this was a one-off page
                await asyncio.to_thread(self._wrappers.set, key, wrapper)
                logger.info("Learned selectors for later pages (%d fields).", len(wrapper.fields))
                self.selector_notice = None
                return
            logger.info("No selectors learned: %s", why)
            self.selector_notice = why
            self._emit("selectors_not_saved", page=page, reason=why)
            if old is not None and (checked is not None or old.failing):
                await asyncio.to_thread(self._wrappers.delete, key)  # it gave wrong values, or keeps not fitting
            # otherwise keep the old selectors: this page may just have been unusual
        except Exception as e:  # learning is optional
            logger.warning("Learning selectors failed: %s", e)

    async def _read_rest(
        self,
        text: str,
        items: list[Any],
        schema_description: str,
        warnings: list[str],
    ) -> list[Any]:
        """Read the text after the last item again when more items follow it.

        The model can stop early on a run of look-alike items: on a Naukri
        page it returned the first 9 of 22 jobs, every time, and left out 13
        near-identical "AI / ML Engineer" posts. See :func:`rest_after`.
        """
        for _ in range(MAX_REST_READS):
            rest = rest_after(text, items)
            if not rest:
                break
            logger.info("More items follow the last of %d; reading the rest of the page.", len(items))
            rest_warnings: list[str] = []
            try:
                found = await self._extract(
                    rest[:CHUNK_CHARS], schema_description, True, rest_warnings, part=(2, 2)
                )
            except Exception as e:  # keep what was found
                logger.warning("Reading the rest of the page failed: %s", e)
                break
            fresh = merge_items(items, found)
            warnings += [w for w in rest_warnings if w not in warnings]
            if not fresh:
                break
            items = items + fresh
            self._emit("part_done", part=2, parts=2, items=len(fresh), total_items=len(items), stopped=False)
        return items

    async def _extract_parts(
        self,
        parts: list[str],
        schema_description: str,
        warnings: list[str],
    ) -> list[Any]:
        """Extract items from each part of a long page and merge them.

        Stops early when a part has no items after earlier parts had some:
        the list is over and the rest is footer, not worth a request each.
        """
        total = len(parts)
        logger.info("Page text is long; reading it in %d parts.", total)
        items: list[Any] = []
        for number, text in enumerate(parts, start=1):
            part_warnings: list[str] = []
            found = await self._extract(
                text, schema_description, True, part_warnings, part=(number, total)
            )
            warnings += [f"Part {number} of {total}: {message}" for message in part_warnings]
            fresh = merge_items(items, found)
            items.extend(fresh)
            stop = not found and bool(items) and number < total
            self._emit(
                "part_done", part=number, parts=total, items=len(fresh),
                total_items=len(items), stopped=stop,
            )
            if stop:
                logger.info("Part %d had no items; skipping the remaining %d.", number, total - number)
                break

        if not items:
            raise RuntimeError(
                f"No items matching your fields were found in any of the {total} parts of the page text."
            )
        return items

    async def _extract(
        self,
        cleaned: str,
        schema_description: str,
        expect_list: bool,
        warnings: list[str],
        part: tuple[int, int] | None = None,
        depth: int = 0,
    ) -> Any:
        """:meth:`_extract_cached`, and when the text is too long for one request, in smaller pieces.

        Text in a script that takes many tokens per character (or a very dense
        table) can be over the per-request limit at the usual part size. The
        text is then split in two and each piece asked for on its own, up to
        :data:`MAX_SPLITS` times over; the items are merged like the parts of a
        long page. A single record can't be merged, so that error is left to
        the caller.
        """
        try:
            return await self._extract_cached(cleaned, schema_description, expect_list, warnings, part)
        except InputTooLargeError:
            size = len(cleaned) // 2 + 1
            # The overlap shrinks with the piece, so two pieces stay two.
            pieces = split_text(cleaned, size=size, overlap=min(OVERLAP_CHARS, size // 8)) if len(cleaned) >= MIN_SPLIT_CHARS else []
            if not expect_list or depth >= MAX_SPLITS or len(pieces) < 2:
                raise
            logger.warning(
                "Text of %d characters is too long for one request; reading it in %d smaller pieces.",
                len(cleaned), len(pieces),
            )
            items: list[Any] = []
            for piece in pieces:
                found = await self._extract(piece, schema_description, expect_list, warnings, part, depth + 1)
                items.extend(merge_items(items, found))
            return items

    async def _extract_cached(
        self,
        cleaned: str,
        schema_description: str,
        expect_list: bool,
        warnings: list[str],
        part: tuple[int, int] | None = None,
    ) -> Any:
        """:meth:`_ask_model`, with the answer kept on disk and reused for the same text and fields.

        Only a clean answer is stored: one that came with a warning (a backup
        model answered, the reply was cut off, values didn't match) is not,
        so a poor result is never served again once the main model is back.
        """
        if self._cache is None:
            return await self._ask_model(cleaned, schema_description, expect_list, warnings, part)

        key = ExtractionCache.key(
            text=cleaned, schema=schema_description, expect_list=expect_list, part=part,
            model=getattr(self._brain, "preferred_model", ""), prompt=f"{PROMPT_VERSION}:{SYSTEM_PROMPT}",
        )
        hit = None
        if not self._refresh:
            try:
                hit = await asyncio.to_thread(self._cache.get, key)
            except Exception as e:  # a broken cache must not break a run
                logger.warning("Cache read failed: %s", e)
        if hit is not None:
            logger.info("Cache hit: reusing an earlier answer for the same text and fields.")
            self._emit("cache_hit", **({"part": part[0], "parts": part[1]} if part else {}))
            return hit

        before = len(warnings)
        data = await self._ask_model(cleaned, schema_description, expect_list, warnings, part)
        if len(warnings) == before:
            try:
                await asyncio.to_thread(self._cache.set, key, data)
            except Exception as e:
                logger.warning("Cache write failed: %s", e)
        return data

    async def _ask_model(
        self,
        cleaned: str,
        schema_description: str,
        expect_list: bool,
        warnings: list[str],
        part: tuple[int, int] | None = None,
    ) -> Any:
        """Ask the LLM for JSON and validate it, retrying with the error as feedback.

        *part* is ``(number, total)`` for one part of a long page; a part may
        have no items, so an empty list is accepted then.
        """
        logger.info("[3/5] Brain: Sending to the AI model")
        previous_error: str | None = None
        last_error = ""
        part_info = {"part": part[0], "parts": part[1]} if part else {}

        for attempt in range(self.max_retries):
            progress = {"attempt": attempt + 1, "max_attempts": self.max_retries}
            self._emit("step", step="infer", text_chars=len(cleaned), **progress, **part_info)
            raw_response: str = await self._brain.extract(
                cleaned_text=cleaned,
                schema_description=schema_description,
                previous_error=previous_error,
                fields=fully_typed_fields(schema_description),
                expect_list=expect_list,
                **({"part": part} if part else {}),
            )

            logger.info("[4/5] Validator: Checking AI output (attempt %d/%d)", attempt + 1, self.max_retries)
            self._emit("step", step="validate", **progress, **part_info)
            try:
                data = self._validator.run_all(
                    raw_response,
                    expect_list=expect_list,
                    schema_description=schema_description,
                    allow_empty=part is not None,
                )
                logger.info("[5/5] ✓ Data validated and extracted successfully.")
            except ValidationError as e:
                if isinstance(e, EmptyResultError) and e.nothing_found and part is None:
                    # The model says the text has nothing that matches. The same text gives
                    # the same answer, so more attempts only spend tokens.
                    raise RuntimeError(self._nothing_found_message()) from e
                if isinstance(e, SchemaMismatchError) and attempt + 1 == self.max_retries:
                    # Out of retries but the data is usable: keep it and say what's off.
                    shown = "; ".join(e.problems[:3])
                    more = f" (and {len(e.problems) - 3} more)" if len(e.problems) > 3 else ""
                    warnings.append(
                        f"Some values still didn't match your fields after {self.max_retries} "
                        f"attempts: {shown}{more}."
                    )
                    data = e.data
                else:
                    last_error = str(e)
                    logger.warning("Attempt %d failed: %s", attempt + 1, last_error)
                    previous_error = last_error
                    self._emit("retry", error=last_error, **progress)
                    continue

            self._check_reply(data, warnings)
            return data

        raise RuntimeError(
            f"Failed to extract valid data after {self.max_retries} attempts. "
            f"Last error: {last_error}"
        )

    def _nothing_found_message(self) -> str:
        message = (
            "The AI read the page text and found nothing that matches your request. This page may not "
            "list what you asked for. Try a page that does, such as a category, tag or search page on "
            "the site (if its rules allow it), or describe the data in other words."
        )
        return message + (HUMAN_CHECK_HINT if getattr(self, "_human_check_text", False) else "")

    def _check_reply(self, data: Any, warnings: list[str]) -> None:
        """Warn about a reply from a fallback model or one that was cut off."""
        used = getattr(self._brain, "model_used", None)
        preferred = getattr(self._brain, "preferred_model", None)
        if used and preferred and used != preferred:
            warnings.append(
                "The main AI model was busy (usage limit or error), so a backup model answered "
                "instead and the results may be less complete. Try again later for a fuller result."
            )

        # finish_reason == "length" is the direct signal; the repair flag also
        # covers replies that ended mid-JSON for any other reason.
        if getattr(self._brain, "truncated", False) or self._validator.repaired:
            count = len(data) if isinstance(data, list) else 1
            warnings.append(
                f"The model's output hit its length limit after {count} complete items; "
                "any items after those are missing."
            )
