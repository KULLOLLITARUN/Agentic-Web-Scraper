"""
robots.py
~~~~~~~~~
Checks a site's robots.txt before a page is read.

Rules follow RFC 9309: a missing file (any 4xx) means everything is allowed.
A file that can't be reached (server error, timeout) doesn't stop the run;
the pipeline reports it as a warning instead, so the user knows it wasn't
checked. Each site's file is fetched once per checker.
"""

import logging
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

logger = logging.getLogger(__name__)

#: Name matched against ``User-agent:`` lines; sites without a rule for it
#: fall under ``User-agent: *``.
USER_AGENT = "Markpull"
TIMEOUT = 8.0
#: RFC 9309 asks crawlers to read at least 500 KiB of the file.
MAX_BYTES = 512 * 1024


class RobotsDisallowed(Exception):
    """The site's robots.txt asks bots not to read this page."""


class RobotsChecker:
    def __init__(self, user_agent: str = USER_AGENT, transport: httpx.AsyncBaseTransport | None = None,
                 verify: bool = True) -> None:
        self.user_agent = user_agent
        self._transport = transport
        #: False reads the file from a site with a bad certificate too, so its rules still count.
        self._verify = verify
        #: origin -> parsed rules, or None when the file couldn't be read.
        self._rules: dict[str, RobotFileParser | None] = {}

    async def check(self, url: str) -> str | None:
        """Raise :class:`RobotsDisallowed` if *url* is off limits.

        Returns a warning when the file couldn't be read (so the page was
        not checked), else ``None``.
        """
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return None
        origin = f"{parts.scheme}://{parts.netloc}"
        fresh = origin not in self._rules
        if fresh:
            self._rules[origin] = await self._load(origin)

        rules = self._rules[origin]
        if rules is None:
            # Warn once per site, not on every page.
            return f"Couldn't read robots.txt on {parts.netloc}, so it wasn't checked." if fresh else None
        if not rules.can_fetch(self.user_agent, url):
            raise RobotsDisallowed(
                f"robots.txt on {parts.netloc} asks bots not to read {parts.path or '/'}. "
                "Markpull stopped. With the site's permission you can skip this check "
                "(API: respect_robots=false, CLI: --ignore-robots)."
            )
        return None

    def crawl_delay(self, url: str) -> float | None:
        """Seconds the site asks bots to wait between pages, if it says (after :meth:`check`)."""
        parts = urlsplit(url)
        rules = self._rules.get(f"{parts.scheme}://{parts.netloc}")
        delay = rules.crawl_delay(self.user_agent) if rules is not None else None
        return float(delay) if delay else None

    async def _load(self, origin: str) -> RobotFileParser | None:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, verify=self._verify, timeout=TIMEOUT, follow_redirects=True,
                headers={"User-Agent": self.user_agent},
            ) as client:
                response = await client.get(f"{origin}/robots.txt")
        except httpx.HTTPError as e:
            logger.warning("robots.txt on %s unreachable: %s", origin, e)
            return None

        parser = RobotFileParser()
        if 400 <= response.status_code < 500:
            parser.parse([])  # no file: nothing is disallowed
            return parser
        if response.status_code != 200:
            logger.warning("robots.txt on %s returned %s", origin, response.status_code)
            return None
        parser.parse(response.content[:MAX_BYTES].decode("utf-8", errors="replace").splitlines())
        return parser
