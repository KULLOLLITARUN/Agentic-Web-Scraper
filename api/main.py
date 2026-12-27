"""
FastAPI REST server for Markpull.

Exposes endpoints for health-checking and triggering the adaptive
scraping pipeline via HTTP POST requests.
"""

import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path
from datetime import datetime, timezone

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

# ---------------------------------------------------------------------------
# Ensure the project root is on the path so `scraper` is importable whether
# this module is launched directly (uvicorn api.main:app) or via the CLI.
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from api import limits  # noqa: E402
from api.models import ScrapeRequest, ScrapeResponse, SelectorStatus, SelectorStatusRequest  # noqa: E402
from scraper.brain import error_kind, hide_names, key_setting, server_keys  # noqa: E402
from scraper.pipeline import ScraperPipeline  # noqa: E402
from scraper.public import is_public  # noqa: E402
from scraper.robots import RobotsDisallowed  # noqa: E402
from scraper.validator import parse_schema_fields  # noqa: E402
from scraper.wrapper import WrapperStore  # noqa: E402


def public_error(error: Exception) -> str:
    """A message for the UI: plain words, without model names or account ids."""
    kind = error_kind(error)
    if kind == "credit":
        return "The AI service says this account is out of credit. Add credit there, or use another key."
    if kind == "limit":
        return ("The AI service's usage limit was reached. Try again in a minute; "
                "the daily limit resets over the day.")
    if kind == "key":
        if is_public():  # a visitor's own key: there is no server .env for them to check
            return "The AI service rejected your key. Check the key in Settings."
        return f"The AI service rejected the API key. Check {key_setting()} in .env, or the key in Settings."
    if kind == "connection":
        where = "the internet connection" if key_setting() == "GROQ_API_KEY" or is_public() else "MARKPULL_AI_URL in .env"
        return f"Couldn't reach the AI service. Check {where} and try again."
    if kind == "setup" and not is_public():
        return "The AI service doesn't know this model or address. Check MARKPULL_AI_URL and MARKPULL_AI_MODELS in .env."
    if kind:
        if key_setting() != "GROQ_API_KEY" and not is_public():  # their own choice of service: its words help set it up
            return f"The AI service returned an error: {hide_names(str(error))[:300]}"
        return "The AI service returned an error. Try again in a moment."
    if is_public() and not isinstance(error, (RuntimeError, ValueError, RobotsDisallowed)):
        # Browser and library errors carry file paths and call logs; visitors get plain words.
        return ("The page could not be read. The site may be down or blocking automated visitors, "
                "or the address may be wrong.")
    return hide_names(str(error))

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
# website the user happens to visit can't run scrapes on their AI key.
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
    for name in server_keys():
        logging.getLogger(__name__).warning(
            "MARKPULL_PUBLIC is on and %s is set. It is never used for visitors' requests "
            "(they must bring their own key); remove it from this server.", name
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
    request.allow_bad_certs = False
    request.fast_pages = False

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
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/selectors/status", response_model=SelectorStatus, summary="Are selectors saved for this site and these fields?")
async def selector_status(request: SelectorStatusRequest) -> SelectorStatus:
    """Used by the app to tell whether 'Saved selectors only' can run."""
    if is_public():  # the store belongs to the server, not to one visitor
        return SelectorStatus(saved=False)
    store = None
    try:
        store = WrapperStore()
        wrapper = await asyncio.to_thread(
            store.get, WrapperStore.key(request.url, request.schema_description),
            parse_schema_fields(request.schema_description),
        )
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
    Read a page and return the records the description asks for.

    The page is opened in a browser, its HTML cut down to readable text, and the
    model asked for the records in it. Each answer is checked against the fields;
    one that doesn't match is asked for again, up to `max_retries` times. In the
    `hybrid` and `selectors` read modes, saved selectors read pages instead of
    the model.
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
        allow_bad_certs=request.allow_bad_certs,
        fast_pages=request.fast_pages,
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
        **({
            "start_page": request.continue_from.page,
            "start_items": request.continue_from.items,
            "visited": request.continue_from.visited,
            "seen_pages": request.continue_from.seen_pages,
        } if request.continue_from else {}),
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
        fast_pages=result.get("fast_pages", []),
        stopped_at=result.get("stopped_at"),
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
