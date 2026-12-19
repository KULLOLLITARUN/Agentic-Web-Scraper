import asyncio
import socket

import pytest

from scraper import safety
from scraper.safety import UnsafeURLError, check_public_url


@pytest.fixture(autouse=True)
def checks_on(monkeypatch):
    """Switch the check back on (conftest turns it off for the other tests)."""
    monkeypatch.delenv("MARKPULL_ALLOW_PRIVATE", raising=False)


def resolves_to(monkeypatch, *addresses):
    """Make every name look up to *addresses*, with no network."""
    def fake(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addresses]

    monkeypatch.setattr(safety.socket, "getaddrinfo", fake)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.20",  # this machine and private networks
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0", "224.0.0.1",
        "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1",
    ],
)
def test_a_host_that_resolves_to_a_private_address_is_refused(monkeypatch, address):
    resolves_to(monkeypatch, address)

    with pytest.raises(UnsafeURLError, match="own network"):
        check_public_url("https://sneaky.example/page")


def test_a_public_address_is_allowed(monkeypatch):
    resolves_to(monkeypatch, "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946")

    check_public_url("https://example.com/list?page=2")


def test_one_private_address_among_public_ones_is_enough_to_refuse(monkeypatch):
    resolves_to(monkeypatch, "93.184.216.34", "10.0.0.5")

    with pytest.raises(UnsafeURLError):
        check_public_url("https://mixed.example/")


@pytest.mark.parametrize(
    "url",
    ["http://localhost:8001/", "http://app.localhost/", "http://printer.local/", "http://db.internal/", "http://LOCALHOST./"],
)
def test_names_that_mean_this_network_are_refused_without_a_lookup(monkeypatch, url):
    def fail(*a, **k):
        raise AssertionError("no lookup should be needed")

    monkeypatch.setattr(safety.socket, "getaddrinfo", fail)

    with pytest.raises(UnsafeURLError, match="own network"):
        check_public_url(url)


@pytest.mark.parametrize(
    "url, address",
    [
        ("http://127.0.0.1/", "127.0.0.1"),
        ("http://2130706433/", "127.0.0.1"),
        ("http://[::1]:8000/", "::1"),
        ("http://169.254.169.254/latest/meta-data/", "169.254.169.254"),
    ],
)
def test_addresses_typed_as_numbers_are_checked_by_what_they_resolve_to(monkeypatch, url, address):
    resolves_to(monkeypatch, address)

    with pytest.raises(UnsafeURLError):
        check_public_url(url)


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://example.com/", "javascript:alert(1)", "data:text/html,hi", "example.com"]
)
def test_only_http_and_https_are_allowed(url):
    with pytest.raises(UnsafeURLError, match="http and https"):
        check_public_url(url)


def test_an_address_without_a_site_name_is_refused():
    with pytest.raises(UnsafeURLError, match="no site name"):
        check_public_url("http:///path")


def test_a_name_that_does_not_exist_gets_a_plain_message(monkeypatch):
    def missing(*a, **k):
        raise socket.gaierror("not known")

    monkeypatch.setattr(safety.socket, "getaddrinfo", missing)

    with pytest.raises(UnsafeURLError, match="could not be found"):
        check_public_url("https://no-such-site.example/")


def test_private_addresses_can_be_allowed_for_local_use(monkeypatch):
    monkeypatch.setenv("MARKPULL_ALLOW_PRIVATE", "1")

    check_public_url("http://localhost:8000/")
    check_public_url("file:///tmp/page.html")


def test_the_async_check_refuses_too(monkeypatch):
    resolves_to(monkeypatch, "10.0.0.5")

    with pytest.raises(UnsafeURLError):
        asyncio.run(safety.check_public_url_async("https://sneaky.example/"))


def test_the_message_for_a_visitor_has_no_technical_detail(monkeypatch):
    resolves_to(monkeypatch, "169.254.169.254")

    with pytest.raises(UnsafeURLError) as caught:
        check_public_url("http://metadata.example/")

    assert "169.254" not in str(caught.value)
