"""What the API takes and what it answers."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ContinueFrom(BaseModel):
    """Where a run that stopped early goes on. The values come from its `page_done` events and `stopped_at`."""

    page: int = Field(..., ge=2, le=50, description="The number of the first page to read now; `url` is its address.")
    items: int = Field(default=0, ge=0, description="How many records the earlier pages gave.")
    visited: list[str] = Field(default_factory=list, max_length=100, description="Addresses already opened.")
    seen_pages: list[str] = Field(
        default_factory=list, max_length=100, description="The `fingerprint` of each page already read, so a copy is skipped."
    )


class ScrapeRequest(BaseModel):
    """Request body for the /scrape endpoint."""

    url: str = Field(
        ...,
        examples=["https://quotes.toscrape.com"],
        description="The target URL to scrape.",
    )
    schema_description: str | None = Field(
        default=None,
        description="Plain-English description of the data schema to extract.",
    )
    instruction: str | None = Field(
        default=None,
        description="Alias for schema_description.",
    )
    max_retries: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Maximum number of self-healing retry attempts.",
    )
    expect_list: bool = Field(
        default=True,
        description="Whether the extracted result is expected to be a list of items.",
    )
    scroll: bool = Field(
        default=True,
        description="Whether to perform dynamic auto-scrolling to trigger lazy loading.",
    )
    max_scrolls: int = Field(
        default=5,
        ge=0,
        le=20,
        description="Maximum number of scroll steps for dynamic/lazy-loaded content.",
    )
    load_more: int = Field(
        default=3,
        ge=0,
        le=10,
        description="Press a 'Load more' / 'Show more' button up to this many times (0 = never).",
    )
    headless: bool = Field(
        default=True,
        description="If False, launches visible Chrome to bypass Akamai/Cloudflare WAFs (e.g. for Naukri).",
    )
    browser: Literal["chromium", "camoufox"] = Field(
        default="chromium",
        description="'camoufox' uses a stealth Firefox for sites that block Chromium (optional install: see requirements-camoufox.txt). When it is installed and a site blocks Chromium, it is used by itself.",
    )
    screenshots: bool = Field(
        default=True,
        description="Stream a JPEG of each page's top as a 'screenshot' event (/scrape/stream only).",
    )
    max_pages: int = Field(
        default=1,
        ge=1,
        le=50,
        description="Follow 'next page' links up to this many pages and combine the items. List results only.",
    )
    model: str | None = Field(
        default=None,
        description="The model tried first: 'best', 'fast' or 'other' (the first, second or third of the server's models), or a model's name. The rest are backups.",
    )
    api_key: str | None = Field(
        default=None,
        description="Key for the AI service. Defaults to the one in the server's environment.",
    )
    max_chars: int | None = Field(
        default=None,
        ge=1000,
        le=200_000,
        description="Maximum characters of page text read. Longer pages are sent to the model in parts of 12,000. Defaults to 40,000.",
    )


    page_format: Literal["text", "markdown"] = Field(
        default="text",
        description="How page text is given to the model: 'text' (one line per text node) or 'markdown' (keeps headings, lists and tables).",
    )
    use_cache: bool = Field(
        default=True,
        description="Reuse an earlier answer when the same page text and fields were read before.",
    )
    respect_robots: bool = Field(
        default=True,
        description="Check the site's robots.txt and stop if it asks bots not to read the page.",
    )
    allow_bad_certs: bool = Field(
        default=False,
        description="Read a site even when its security certificate is expired, for another site or not from a trusted issuer. The result then carries a warning. Off: such a site is not read.",
    )
    fast_pages: bool = Field(
        default=False,
        description="Read pages after the first without the browser (about ten times faster) when the site sends the same content that way; pages that need the browser still use it. Pages read this way have no screenshot or highlights; a 'links' event gives their records' own addresses. Needs the curl_cffi package.",
    )
    read_mode: Literal["model", "hybrid", "selectors"] | None = Field(
        default=None,
        description="Who reads each page. 'model': the model reads every page. 'hybrid': the model reads the first page, learns CSS selectors from its answer and reads later pages with them (falling back to the model when a page doesn't fit). 'selectors': only selectors saved by an earlier hybrid run read the pages, with no model call; stops when none are saved or they don't fit. Defaults to 'hybrid' when learn_selectors is true, otherwise 'model'.",
    )
    learn_selectors: bool = Field(
        default=False,
        description="Same as read_mode 'hybrid'. Kept so older callers keep working; read_mode wins when both are given.",
    )
    continue_from: ContinueFrom | None = Field(
        default=None,
        description="Go on with a run that stopped early. max_pages still counts from page 1; the answer holds only the new pages' records.",
    )

    @model_validator(mode="after")
    def _continues_within_the_limit(self) -> "ScrapeRequest":
        if self.continue_from:
            if not self.expect_list:
                raise ValueError("only a list can be continued")
            if self.continue_from.page > self.max_pages:
                raise ValueError("continue_from.page is past max_pages")
        return self


class ScrapeResponse(BaseModel):
    """Response body returned by the /scrape endpoint."""

    success: bool = Field(..., description="Whether the scrape completed successfully.")
    url: str = Field(..., description="The URL that was scraped.")
    items_count: int = Field(..., description="Number of items extracted.")
    data: list | dict = Field(..., description="The extracted data payload.")
    elapsed_seconds: float = Field(..., description="Wall-clock time taken in seconds.")
    pages_scraped: int = Field(default=1, description="How many pages were read.")
    error: str | None = Field(default=None, description="Error message if the scrape failed.")
    warnings: list[str] = Field(
        default_factory=list,
        description="Reasons the data may be incomplete, e.g. page or model output was cut off.",
    )
    selector_notice: str | None = Field(
        default=None,
        description="Why no selectors were saved from the model's answer (hybrid mode), when they could not be.",
    )
    selector_pages: list[int] = Field(
        default_factory=list,
        description="Pages read with learned selectors instead of the model (hybrid and selectors modes).",
    )
    fast_pages: list[int] = Field(
        default_factory=list,
        description="Pages read without the browser (when fast_pages was asked for).",
    )
    stopped_at: dict | None = Field(
        default=None,
        description="The later page that failed, as {page, url}, when the run can go on from there (see continue_from).",
    )


class SelectorStatusRequest(BaseModel):
    """Which request to look up saved selectors for."""

    url: str = Field(..., description="A page of the site.")
    schema_description: str = Field(..., description="The fields exactly as sent with the scrape.")


class SelectorStatus(BaseModel):
    saved: bool = Field(..., description="Whether selectors are saved for this site and these fields.")
    fields: list[str] = Field(default_factory=list, description="The fields the saved selectors read.")
    learned_from: int = Field(default=0, description="How many records they were learned from.")
    pages_read: int = Field(default=0, description="How many pages they have read so far.")
    health: float | None = Field(default=None, description="Share of attempts that went well, 0 to 1.")
