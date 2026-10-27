import httpx
import pytest

from app import safe_fetch
from app.config import settings
from app.safe_fetch import FetchError, UnsafeUrl, ensure_public_host, fetch_url, validate_url


@pytest.mark.parametrize("url", ["https://example.com/feed.xml", "http://jobs.example.org/rss", "https://example.com:443/a"])
def test_accepts_normal_urls(url):
    assert validate_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "", "ftp://example.com/feed", "file:///etc/passwd", "javascript:alert(1)",
        "http://localhost/feed", "http://127.0.0.1/feed", "http://10.1.2.3/feed",
        "http://192.168.0.10/feed", "http://172.16.5.5/feed", "http://169.254.169.254/latest/meta-data",
        "http://[::1]/feed", "http://0.0.0.0/feed", "https://user:pw@example.com/feed",
        "http://example.com:8080/feed", "http://example.com:22/", "http://intranet/feed",
        "http://printer.local/feed", "http://db.internal/feed", "https:///nohost",
    ],
)
def test_rejects_unsafe_urls(url):
    with pytest.raises(UnsafeUrl):
        validate_url(url)


def test_hosts_resolving_to_private_addresses_are_blocked(monkeypatch):
    monkeypatch.setattr(safe_fetch.socket, "getaddrinfo", lambda host, port: [(2, 1, 6, "", ("10.0.0.7", 0))])
    with pytest.raises(UnsafeUrl):
        ensure_public_host("evil.example.com")
    monkeypatch.setattr(
        safe_fetch.socket, "getaddrinfo",
        lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", ("127.0.0.1", 0))],
    )
    with pytest.raises(UnsafeUrl):  # one private answer is enough to refuse
        ensure_public_host("mixed.example.com")
    monkeypatch.setattr(safe_fetch.socket, "getaddrinfo", lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))])
    ensure_public_host("example.com")


def test_unresolvable_host(monkeypatch):
    def fail(host, port):
        raise OSError("nope")

    monkeypatch.setattr(safe_fetch.socket, "getaddrinfo", fail)
    with pytest.raises(FetchError):
        ensure_public_host("nonexistent.example.com")


# Captured at import time, BEFORE any monkeypatching. The original helper read
# `real = httpx.Client` inside itself, which meant the SECOND call in a test captured the FIRST
# fake instead of the real class — so the second handler was silently ignored and the test asserted
# against the previous mock. Two tests failed for that reason alone.
_ORIGINAL_CLIENT = httpx.Client


def mock_client(monkeypatch, handler):
    def factory(**kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return _ORIGINAL_CLIENT(**kwargs)

    monkeypatch.setattr(httpx, "Client", factory)
    monkeypatch.setattr(safe_fetch, "ensure_public_host", lambda host: None)


def test_fetch_returns_body(monkeypatch):
    mock_client(monkeypatch, lambda req: httpx.Response(200, content=b"<rss/>"))
    assert fetch_url("https://example.com/feed") == b"<rss/>"


def test_redirects_are_revalidated(monkeypatch):
    def handler(req):
        if req.url.host == "example.com":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
        return httpx.Response(200, content=b"secret")

    mock_client(monkeypatch, handler)
    with pytest.raises(UnsafeUrl):
        fetch_url("https://example.com/feed")


def test_safe_redirects_are_followed_but_loops_stop(monkeypatch):
    def handler(req):
        if req.url.path == "/start":
            return httpx.Response(301, headers={"location": "/final"})
        return httpx.Response(200, content=b"ok")

    mock_client(monkeypatch, handler)
    assert fetch_url("https://example.com/start") == b"ok"
    mock_client(monkeypatch, lambda req: httpx.Response(302, headers={"location": "/again"}))
    with pytest.raises(FetchError, match="redirects"):
        fetch_url("https://example.com/loop")


def test_errors_and_size_cap(monkeypatch):
    mock_client(monkeypatch, lambda req: httpx.Response(503))
    with pytest.raises(FetchError, match="503"):
        fetch_url("https://example.com/feed")
    monkeypatch.setattr(settings, "max_feed_bytes", 10)
    mock_client(monkeypatch, lambda req: httpx.Response(200, content=b"x" * 100))
    with pytest.raises(FetchError, match="too large"):
        fetch_url("https://example.com/feed")
