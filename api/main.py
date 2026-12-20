"""
FastAPI REST server for Markpull.

Exposes endpoints for health-checking and triggering the adaptive
scraping pipeline via HTTP POST requests.
"""

import asyncio
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Literal
from datetime import datetime

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Ensure the project root is on the path so `scraper` is importable whether
# this module is launched directly (uvicorn api.main:app) or via the CLI.
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from api import limits  # noqa: E402
from scraper.pipeline import ScraperPipeline  # noqa: E402
from scraper.public import is_public  # noqa: E402
from scraper.robots import RobotsDisallowed  # noqa: E402
from scraper.wrapper import WrapperStore  # noqa: E402

import groq  # noqa: E402

# Model ids and account ids never reach the UI ("model `openai/gpt-oss-120b`
# in organization `org_...`" is in Groq's rate-limit messages).
_MODEL_ID_RE = re.compile(r"`?\b(?:openai/|qwen/|meta-llama/)?(?:gpt-oss|qwen|llama)\b[\w.\-/]*`?", re.IGNORECASE)
_ORG_RE = re.compile(r"\s*in organization `?org_\w+`?", re.IGNORECASE)


def public_error(error: Exception) -> str:
    """A message for the UI: plain words, without model names or account ids."""
    if isinstance(error, (groq.RateLimitError,)) or (
        isinstance(error, groq.APIStatusError) and error.status_code == 413
    ):
        return ("The AI service's usage limit was reached. Try again in a minute; "
                "the daily limit resets over the day.")
    if isinstance(error, (groq.AuthenticationError, groq.PermissionDeniedError)):
        if is_public():  # a visitor's own key: there is no server .env for them to check
            return "The AI service rejected your key. Check the key in Settings."
        return "The AI service rejected the API key. Check GROQ_API_KEY in .env, or the key in Settings."
    if isinstance(error, groq.APIConnectionError):
        return "Couldn't reach the AI service. Check the internet connection and try again."
    if isinstance(error, groq.APIError):
        return "The AI service returned an error. Try again in a moment."
    if is_public() and not isinstance(error, (RuntimeError, ValueError, RobotsDisallowed)):
        # Browser and library errors carry file paths and call logs; visitors get plain words.
        return ("The page could not be read. The site may be down or blocking automated visitors, "
                "or the address may be wrong.")
    message = _ORG_RE.sub("", str(error))
    return _MODEL_ID_RE.sub("the AI model", message)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Markpull API",
    description="Markpull Scraper: structured data from any web page, described in plain words.",
    version="1.0.0",
)

# Only the local frontend (any port) may call the API from a browser, so a
# website the user happens to visit can't run scrapes on their Groq key.
# A deployed frontend is added with CORS_ORIGINS (comma-separated).
LOCAL_ORIGIN_REGEX = r"https?://(localhost|127\.0\.0\.1)(:\d+)?"


def allowed_origins() -> list[str]:
    """Sites from CORS_ORIGINS. On a public server only https ones count."""
    raw = os.environ.get("CORS_ORIGINS", "")
    origins = [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]
    if is_public():
        origins = [origin for origin in origins if origin.lower().startswith("https://")]
    return origins


def origin_regex() -> str | None:
    """Local pages may call a local server; a public one answers only its own site."""
    return None if is_public() else LOCAL_ORIGIN_REGEX


if is_public():
    if not allowed_origins():
        logging.getLogger(__name__).warning(
            "MARKPULL_PUBLIC is on but CORS_ORIGINS has no https address: no website can call this server."
        )
    if os.environ.get("GROQ_API_KEY"):
        logging.getLogger(__name__).warning(
            "MARKPULL_PUBLIC is on and GROQ_API_KEY is set. It is never used for visitors' requests "
            "(they must bring their own key); remove it from this server."
        )

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_origin_regex=origin_regex(),
    allow_credentials=False,  # the frontend sends no cookies
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------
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
        description="'camoufox' uses a stealth Firefox for sites that block Chromium (optional install: see requirements-camoufox.txt).",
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
        description="Preferred Groq model, tried before the failover pool. Defaults to the pool order.",
    )
    api_key: str | None = Field(
        default=None,
        description="Groq API key override. Defaults to GROQ_API_KEY from the server environment.",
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
    read_mode: Literal["model", "hybrid", "selectors"] | None = Field(
        default=None,
        description="Who reads each page. 'model': the model reads every page. 'hybrid': the model reads the first page, learns CSS selectors from its answer and reads later pages with them (falling back to the model when a page doesn't fit). 'selectors': only selectors saved by an earlier hybrid run read the pages, with no model call; stops when none are saved or they don't fit. Defaults to 'hybrid' when learn_selectors is true, otherwise 'model'.",
    )
    learn_selectors: bool = Field(
        default=False,
        description="Same as read_mode 'hybrid'. Kept so older callers keep working; read_mode wins when both are given.",
    )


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


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
def apply_public_rules(request: ScrapeRequest, http: Request | None = None) -> None:
    """On a public server, hold a request to the rules of the site (see MARKPULL_PUBLIC).

    Refuses what can't be allowed, forces what must not be a visitor's choice
    and counts the request against the visitor's rate limit.
    Does nothing on a local server.
    """
    if not is_public():
        return
    if not (request.api_key or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Add your own AI service key to use this site. It stays in your browser and is sent only with your requests.",
        )
    if (request.read_mode or ("hybrid" if request.learn_selectors else "model")) != "model":
        raise HTTPException(
            status_code=400,
            detail="Saved selectors aren't available on this site. Use the model read mode.",
        )
    for field, highest in limits.PUBLIC_CEILINGS.items():
        value = getattr(request, field)
        if value is not None and value > highest:
            raise HTTPException(status_code=400, detail=f"{field} can be at most {highest:,} on this site.")
    request.headless = True  # a visible browser window would open on the server
    request.respect_robots = True  # a visitor can't switch off a site's own rules

    if limits.scheduler().is_full():  # before the visitor's allowance is spent on a refused request
        raise _busy()
    visitor = limits.visitor_id(
        http.client.host if http and http.client else None,
        http.headers.get("x-forwarded-for") if http else None,
    )
    try:
        limits.rate_limiter().hit(visitor)
    except limits.RateLimitedError as e:
        raise HTTPException(status_code=429, detail=str(e), headers={"Retry-After": str(e.retry_after)}) from None


def _busy(error: limits.BusyError | None = None) -> HTTPException:
    error = error or limits.BusyError()
    return HTTPException(status_code=503, detail=str(error), headers={"Retry-After": str(error.retry_after)})


@asynccontextmanager
async def _scrape_slot(on_event=None):
    """A place to run in: on a public server, one of the few scrape slots (waiting in line if need be)."""
    if not is_public():
        yield
        return
    on_wait = (lambda position: on_event({"type": "queued", "position": position})) if on_event else None
    async with limits.scheduler().slot(on_wait):
        yield


async def _timed(make_run):
    """Run ``make_run()``; on a public server, stop it after the scrape time limit."""
    if not is_public():
        return await make_run()
    seconds = limits.scrape_timeout()
    try:
        async with asyncio.timeout(seconds) as deadline:
            return await make_run()
    except TimeoutError:
        if not deadline.expired():
            raise
        raise RuntimeError(
            f"The scrape took longer than {seconds} seconds and was stopped. "
            "Try fewer pages or a smaller page."
        ) from None


def frontend_dir() -> Path | None:
    """The built web app to serve (``MARKPULL_FRONTEND_DIR``), or None to serve only the API.

    One server then holds both the site and the API, so a visitor needs a single
    address and the browser makes no cross-site calls.
    """
    raw = os.environ.get("MARKPULL_FRONTEND_DIR", "").strip()
    if not raw:
        return None
    path = Path(raw).resolve()
    return path if (path / "index.html").is_file() else None


@app.get("/", summary="The web app, or a root health check when none is built in", response_model=None)
async def root():
    """Serve the web app when one is built in; otherwise a simple status message."""
    site = frontend_dir()
    if site is not None:
        return FileResponse(site / "index.html", headers={"Cache-Control": "no-cache"})
    return {
        "status": "ok",
        "message": "Markpull is running. POST to /scrape to extract data.",
        "docs": "/docs",
    }


@app.get("/health", summary="Detailed health check")
async def health() -> dict:
    """Return a detailed health status with the current UTC timestamp."""
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
    }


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


@app.post("/selectors/status", response_model=SelectorStatus, summary="Are selectors saved for this site and these fields?")
async def selector_status(request: SelectorStatusRequest) -> SelectorStatus:
    """Used by the app to tell whether 'Saved selectors only' can run."""
    if is_public():  # the store belongs to the server, not to one visitor
        return SelectorStatus(saved=False)
    store = None
    try:
        store = WrapperStore()
        wrapper = await asyncio.to_thread(store.get, WrapperStore.key(request.url, request.schema_description))
    except Exception as e:  # a broken store means "none saved", not an error
        logger.warning("Selector status failed: %s", e)
        wrapper = None
    finally:
        if store is not None:
            store.close()
    if wrapper is None:
        return SelectorStatus(saved=False)
    return SelectorStatus(
        saved=True, fields=list(wrapper.fields), learned_from=wrapper.learned_n,
        pages_read=wrapper.uses, health=round(wrapper.health, 3),
    )


@app.post(
    "/scrape",
    response_model=ScrapeResponse,
    summary="Run the AI scraping pipeline",
    responses={200: {"description": "Extracted data as JSON"}},
)
async def scrape(request: ScrapeRequest, http: Request) -> ScrapeResponse:
    """
    Trigger the AI scraping pipeline for a given URL and data schema.

    The pipeline will:
    1. Fetch the target page.
    2. Ask an LLM to generate a CSS/extraction strategy based on the schema.
    3. Extract structured data.
    4. Self-heal and retry up to `max_retries` times if extraction fails or
       the resulting structure does not match the expected schema.

    Parameters
    ----------
    request : ScrapeRequest
        The scrape configuration including URL, schema description, and options.

    Returns
    -------
    ScrapeResponse
        The extracted data together with metadata such as item count and
        elapsed time.
    """
    apply_public_rules(request, http)
    start = time.time()
    try:
        async with _scrape_slot():
            return await _timed(lambda: _run_scrape(_build_pipeline(request), request, start))
    except limits.BusyError as e:
        raise _busy(e) from None
    except Exception as e:
        logger.error("Scrape failed for %s: %s", request.url, e, exc_info=True)
        return JSONResponse(
            status_code=500,
            content=ScrapeResponse(
                success=False,
                url=request.url,
                items_count=0,
                data=[],
                elapsed_seconds=round(time.time() - start, 2),
                error=public_error(e),
            ).model_dump(),
        )


@app.post(
    "/scrape/stream",
    summary="Run the scraping pipeline and stream progress",
    responses={200: {"description": "Newline-delimited JSON progress events", "content": {"application/x-ndjson": {}}}},
)
async def scrape_stream(request: ScrapeRequest, http: Request) -> StreamingResponse:
    """
    Same as `/scrape`, but streams one JSON object per line as the pipeline runs.

    Event types:
    - `step` — a step started: `fetch`, `distill`, `infer`, `validate` or `done`
      (`infer`/`validate` include `attempt` and `max_attempts`).
    - `queued` — (public server) every scrape slot is busy; `position` is the place in line.
    - `retry` — an attempt failed validation; `error` says why.
    - `warning` — the data may be incomplete; `message` says why.
    - `result` — final event on success; same fields as the `/scrape` response.
    - `error` — final event on failure, with `message` and the failed `step`.

    Closing the connection cancels the scrape.
    """
    apply_public_rules(request, http)
    queue: asyncio.Queue[dict | None] = asyncio.Queue()

    async def worker() -> None:
        start = time.time()
        pipeline = None
        try:
            async with _scrape_slot(on_event=queue.put_nowait):
                pipeline = _build_pipeline(request)
                response = await _timed(
                    lambda: _run_scrape(pipeline, request, start, on_event=queue.put_nowait)
                )
            queue.put_nowait({"type": "result", **response.model_dump()})
        except asyncio.CancelledError:
            logger.info(
                "Scrape cancelled for %s during %s (client disconnected)",
                request.url,
                pipeline.step if pipeline else "setup",
            )
            raise
        except Exception as e:
            logger.error("Scrape failed for %s: %s", request.url, e, exc_info=True)
            queue.put_nowait({
                "type": "error",
                "step": pipeline.step if pipeline else "idle",
                "message": public_error(e),
                "elapsed_seconds": round(time.time() - start, 2),
            })
        finally:
            queue.put_nowait(None)

    async def events():
        task = asyncio.create_task(worker())
        try:
            while (event := await queue.get()) is not None:
                yield json.dumps(event) + "\n"
        finally:
            # Client went away mid-scrape: stop the browser and LLM calls too.
            if not task.done():
                task.cancel()

    return StreamingResponse(events(), media_type="application/x-ndjson")


def _build_pipeline(request: ScrapeRequest) -> ScraperPipeline:
    return ScraperPipeline(
        max_retries=request.max_retries,
        model=request.model or None,
        api_key=request.api_key or None,
        max_chars=request.max_chars,
        use_cache=request.use_cache,
        respect_robots=request.respect_robots,
        page_format=request.page_format,
        read_mode=request.read_mode or ("hybrid" if request.learn_selectors else "model"),
    )


async def _run_scrape(pipeline: ScraperPipeline, request: ScrapeRequest, start: float, on_event=None) -> ScrapeResponse:
    target_schema = request.schema_description or request.instruction or "Extract structured data from the page"
    result = await pipeline.run(
        request.url,
        target_schema,
        request.expect_list,
        scroll=request.scroll,
        max_scrolls=request.max_scrolls,
        load_more=request.load_more,
        headless=request.headless,
        browser=request.browser,
        on_event=on_event,
        max_pages=request.max_pages,
        screenshots=request.screenshots and on_event is not None,
    )
    return ScrapeResponse(
        success=True,
        url=result["url"],
        items_count=result["items_count"],
        data=result["data"],
        elapsed_seconds=round(time.time() - start, 2),
        pages_scraped=result.get("pages_scraped", 1),
        warnings=result["warnings"],
        selector_pages=result.get("selector_pages", []),
        selector_notice=result.get("selector_notice"),
    )


@app.get("/{path:path}", include_in_schema=False)
async def web_app_file(path: str):
    """Files of the built web app (when one is built in). Anything else is a 404."""
    site = frontend_dir()
    if site is None:
        raise HTTPException(status_code=404, detail="Not Found")
    target = (site / path).resolve()
    if site in target.parents and target.is_file():
        # Built files carry a hash in their name, so they can be kept for good.
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache})
    if "." not in path.rsplit("/", 1)[-1] and not path.startswith("assets/"):  # an app page, not a missing file
        return FileResponse(site / "index.html", headers={"Cache-Control": "no-cache"})
    raise HTTPException(status_code=404, detail="Not Found")
