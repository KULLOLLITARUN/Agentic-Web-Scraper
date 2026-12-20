"""
safety.py
~~~~~~~~~
Keeps the scraper's browser away from private places.

A hosted scraper opens whatever address a visitor types. Without a check, that
address could be the server's own machine (``localhost``), another machine on
its network (``192.168.x.x``, ``10.x.x.x``), or a cloud provider's metadata
service (``169.254.169.254``), and the page would be shown back to the visitor.

Only ``http`` and ``https`` addresses whose host resolves to public internet
addresses are allowed. Set ``MARKPULL_ALLOW_PRIVATE=1`` to scrape private
addresses too (a page on your own machine, a company intranet).

A host can answer differently when the browser looks the name up again (DNS
rebinding). The navigator therefore also checks the address every response came
from, and drops the page if one was private; a request may still reach the private
service, but nothing from it is shown. For full protection the server should also
have no route to private services (see the deployment notes).
"""

import asyncio
import ipaddress
import os
import socket
from urllib.parse import urlsplit

from scraper.public import is_public

ALLOWED_SCHEMES = ("http", "https")
#: Names that always mean "this machine or its network", whatever they resolve to.
PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


class UnsafeURLError(ValueError):
    """The address points somewhere the scraper is not allowed to go."""


def allow_private() -> bool:
    """Whether private addresses are allowed (``MARKPULL_ALLOW_PRIVATE`` set to 1/true/yes).

    Never on a public server: there the setting is ignored, so a leftover value
    from a local setup can't open the server's network to visitors.
    """
    if is_public():
        return False
    return os.environ.get("MARKPULL_ALLOW_PRIVATE", "").strip().lower() in ("1", "true", "yes")


def _is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])  # an IPv6 zone id ("fe80::1%eth0") is dropped
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped  # ::ffff:127.0.0.1 is 127.0.0.1
    return ip.is_global and not ip.is_multicast


def address_is_public(address: str) -> bool:
    """Whether an IP address (as text) is on the public internet."""
    return _is_public(address)


def check_public_url(url: str) -> None:
    """Raise :class:`UnsafeURLError` unless *url* is an http(s) address on the public internet.

    Does a name lookup, so it can block for a moment; use :func:`check_public_url_async`
    from async code. Does nothing when private addresses are allowed.
    """
    if allow_private():
        return
    parts = urlsplit((url or "").strip())
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError("Only http and https web addresses can be scraped.")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UnsafeURLError("That web address has no site name in it.")
    if host == "localhost" or host.endswith(PRIVATE_SUFFIXES):
        raise UnsafeURLError("That address is on this server's own network, so it can't be scraped.")
    try:
        found = {item[4][0] for item in socket.getaddrinfo(host, None)}
    except OSError:
        raise UnsafeURLError("That web address could not be found. Check it for typing mistakes.") from None
    if not found or not all(_is_public(address) for address in found):
        raise UnsafeURLError("That address is on this server's own network, so it can't be scraped.")


async def check_public_url_async(url: str) -> None:
    """:func:`check_public_url` without blocking the event loop."""
    if allow_private():
        return
    await asyncio.to_thread(check_public_url, url)
