"""
limits.py
~~~~~~~~~
What keeps a public Markpull server usable for everyone (see ``MARKPULL_PUBLIC``).

Each scrape opens a real browser, so a few visitors can use up a small server.
Three limits apply on a public server:

* **Rate limit** per visitor: at most ``MARKPULL_RATE_REQUESTS`` scrapes in
  ``MARKPULL_RATE_WINDOW`` seconds (default 6 in 60). Over it: HTTP 429 with a
  ``Retry-After`` header.
* **Scrapes at once**: at most ``MARKPULL_MAX_CONCURRENT`` run together
  (default 1; each browser needs roughly 400 MB, so raise it with the server's
  memory). Others wait in a queue of at most ``MARKPULL_QUEUE_MAX`` (default 5);
  past that, HTTP 503 with ``Retry-After``.
* **Time limit** per scrape: ``MARKPULL_SCRAPE_TIMEOUT`` seconds (default 120),
  counted from when it starts running, not from when it joined the queue.

A visitor is told apart by network address. Behind a proxy that is the proxy's
address unless ``MARKPULL_TRUST_PROXY=1``, which reads the last address in
``X-Forwarded-For`` (the one the platform's own proxy added; earlier ones can
be written by the visitor). Only turn it on behind exactly one such proxy.

Counters live in this process's memory: they reset on restart and are not
shared between several server processes.
"""

import asyncio
import math
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from typing import Callable

#: The most a public request may ask for (``field -> highest value``).
PUBLIC_CEILINGS = {
    "max_pages": 3,
    "max_scrolls": 8,
    "max_retries": 3,
    "load_more": 3,
    "max_chars": 60_000,
}
#: Seconds suggested to a visitor who found the server full.
BUSY_RETRY_SECONDS = 30


def _number(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, default)))
    except ValueError:
        return default


def scrape_timeout() -> int:
    """Seconds a scrape may run on a public server."""
    return _number("MARKPULL_SCRAPE_TIMEOUT", 120, minimum=10)


def trust_proxy() -> bool:
    return os.environ.get("MARKPULL_TRUST_PROXY", "").strip().lower() in ("1", "true", "yes")


def visitor_id(client_host: str | None, forwarded_for: str | None) -> str:
    """Who is asking: the network address, or the proxy-added one when proxies are trusted."""
    if trust_proxy() and forwarded_for:
        last = forwarded_for.split(",")[-1].strip()
        if last:
            return last
    return client_host or "unknown"


class RateLimitedError(Exception):
    """A visitor used up their requests for now."""

    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after
        super().__init__(f"Too many requests. Try again in {retry_after} seconds.")


class BusyError(RuntimeError):
    """Every scrape slot is taken and the queue is full (a RuntimeError: its message is meant for visitors)."""

    def __init__(self, retry_after: int = BUSY_RETRY_SECONDS) -> None:
        self.retry_after = retry_after
        super().__init__(f"The server is busy with other scrapes. Try again in {retry_after} seconds.")


class RateLimiter:
    """At most *requests* per *window* seconds for each visitor (sliding window)."""

    def __init__(self, requests: int, window: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.requests = requests
        self.window = window
        self._clock = clock
        self._seen: dict[str, deque[float]] = {}

    def hit(self, visitor: str) -> None:
        """Count a request, or raise :class:`RateLimitedError` saying when to come back."""
        now = self._clock()
        self._forget_idle(now)
        times = self._seen.setdefault(visitor, deque())
        while times and now - times[0] >= self.window:
            times.popleft()
        if len(times) >= self.requests:
            raise RateLimitedError(max(1, math.ceil(self.window - (now - times[0]))))
        times.append(now)

    def _forget_idle(self, now: float) -> None:
        """Drop visitors with nothing in the window, so the table can't grow forever."""
        if len(self._seen) < 1000:
            return
        for visitor in [v for v, t in self._seen.items() if not t or now - t[-1] >= self.window]:
            del self._seen[visitor]


class Scheduler:
    """Runs at most *running* scrapes at once, with up to *waiting* more in line."""

    def __init__(self, running: int, waiting: int) -> None:
        self._slots = asyncio.Semaphore(running)
        self._max_waiting = waiting
        self.waiting = 0

    def is_full(self) -> bool:
        return self._slots.locked() and self.waiting >= self._max_waiting

    @asynccontextmanager
    async def slot(self, on_wait: Callable[[int], None] | None = None):
        """Hold a scrape slot. *on_wait(position)* is called once if there is a line to join."""
        if self.is_full():
            raise BusyError()
        if self._slots.locked():
            self.waiting += 1
            try:
                if on_wait:
                    on_wait(self.waiting)
                await self._slots.acquire()
            finally:
                self.waiting -= 1
        else:
            await self._slots.acquire()
        try:
            yield
        finally:
            self._slots.release()


_limiter: RateLimiter | None = None
_scheduler: Scheduler | None = None


def rate_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter(_number("MARKPULL_RATE_REQUESTS", 6), _number("MARKPULL_RATE_WINDOW", 60))
    return _limiter


def scheduler() -> Scheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = Scheduler(_number("MARKPULL_MAX_CONCURRENT", 1), _number("MARKPULL_QUEUE_MAX", 5, minimum=0))
    return _scheduler


def reset() -> None:
    """Forget all counters and settings (used by tests)."""
    global _limiter, _scheduler
    _limiter = _scheduler = None
