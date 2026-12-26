import asyncio
import http.server
import ssl
import threading
from pathlib import Path

import pytest

from scraper.navigator import CHROMIUM_LAUNCH_ARGS, BadCertificateError, Navigator
from scraper.robots import RobotsChecker, RobotsDisallowed

# A real browser against an https page on this machine whose certificate is signed by itself.

PAGE = b"<html><body><h1>behind a bad certificate</h1></body></html>"
ROBOTS = b"User-agent: *\nDisallow: /private"


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", self.server.moved_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = ROBOTS if self.path == "/robots.txt" else PAGE
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Server(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):  # a refused certificate ends the connection
        pass


def serve(secure, moved_to=None):
    server = Server(("127.0.0.1", 0), Site)
    server.moved_to = moved_to
    if secure:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(Path(__file__).with_name("self_signed.pem"))
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"{'https' if secure else 'http'}://127.0.0.1:{server.server_address[1]}/"


@pytest.fixture(autouse=True)
def this_machine_may_be_read(monkeypatch):
    monkeypatch.setenv("MARKPULL_ALLOW_PRIVATE", "1")
    monkeypatch.delenv("MARKPULL_PUBLIC", raising=False)


@pytest.fixture
def bad_site():
    server, url = serve(secure=True)
    yield url
    server.shutdown()


async def read(*urls, **options):
    async with Navigator(**options) as nav:
        pages = [await nav.fetch(url, scroll=False) for url in urls]
        return pages, nav.bad_certificates


def test_the_browser_is_not_started_with_certificate_checks_off():
    assert not any("certificate" in arg for arg in CHROMIUM_LAUNCH_ARGS)


def test_a_site_with_a_bad_certificate_is_not_read(bad_site):
    with pytest.raises(BadCertificateError) as error:
        asyncio.run(read(bad_site))
    assert "wasn't issued by a company browsers trust" in str(error.value)
    assert "--allow-bad-certs" in str(error.value)


def test_it_is_read_and_reported_when_allowed(bad_site):
    pages, problems = asyncio.run(read(bad_site, bad_site + "2", allow_bad_certs=True))

    assert all("behind a bad certificate" in page for page in pages)
    assert len(problems) == 1 and "wasn't issued by" in next(iter(problems.values()))


def test_allowing_bad_certificates_reports_nothing_for_an_ordinary_site():
    server, url = serve(secure=False)
    pages, problems = asyncio.run(read(url, allow_bad_certs=True))
    server.shutdown()

    assert "behind a bad certificate" in pages[0] and problems == {}


def test_a_redirect_names_the_site_that_has_the_bad_certificate(bad_site):
    server, url = serve(secure=False, moved_to=bad_site)
    with pytest.raises(BadCertificateError) as error:
        asyncio.run(read(url + "moved"))
    pages, _ = asyncio.run(read(url + "moved", allow_bad_certs=True))
    server.shutdown()

    assert bad_site.split("/")[2] in error.value.problem
    assert "behind a bad certificate" in pages[0]


def test_camoufox_follows_the_same_rule(bad_site):
    pytest.importorskip("camoucat")  # optional install; skipped when absent

    with pytest.raises(BadCertificateError, match="The security certificate of 127.0.0.1"):
        asyncio.run(read(bad_site, browser="camoufox"))
    pages, problems = asyncio.run(read(bad_site, browser="camoufox", allow_bad_certs=True))
    assert "behind a bad certificate" in pages[0] and len(problems) == 1


@pytest.mark.parametrize("code, words", [
    ("ERR_CERT_DATE_INVALID", "has expired"),
    ("SEC_ERROR_EXPIRED_CERTIFICATE", "has expired"),
    ("ERR_CERT_COMMON_NAME_INVALID", "belongs to another site"),
    ("SSL_ERROR_BAD_CERT_DOMAIN", "belongs to another site"),
    ("ERR_CERT_AUTHORITY_INVALID", "wasn't issued by"),
    ("SEC_ERROR_UNKNOWN_ISSUER", "wasn't issued by"),
    ("MOZILLA_PKIX_ERROR_SELF_SIGNED_CERT", "wasn't issued by"),
    ("SSL_ERROR_UNKNOWN", "isn't accepted by the browser, so"),
    ("ERR_CERT_REVOKED", "isn't accepted by the browser (ERR_CERT_REVOKED)"),
])
def test_the_message_says_what_is_wrong(code, words):
    assert words in str(BadCertificateError("x.test", code))


def test_visitors_of_a_public_server_are_not_told_about_a_switch_they_do_not_have(monkeypatch):
    monkeypatch.setenv("MARKPULL_PUBLIC", "1")
    message = str(BadCertificateError("x.test", "ERR_CERT_DATE_INVALID"))

    assert "may not be the real site" in message and "allow" not in message


def test_the_sites_rules_still_count_when_its_certificate_is_allowed(bad_site):
    assert "wasn't checked" in asyncio.run(RobotsChecker().check(bad_site))
    assert asyncio.run(RobotsChecker(verify=False).check(bad_site)) is None
    with pytest.raises(RobotsDisallowed):
        asyncio.run(RobotsChecker(verify=False).check(bad_site + "private"))
