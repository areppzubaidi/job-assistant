"""Fetch user-supplied feed URLs safely (SSRF protection).

Blocks non-http(s) schemes, credentials in URLs, non-standard ports, localhost/internal names,
and any host that resolves to a non-public address. Redirects are followed manually and
re-validated at every hop. Known limit: DNS is resolved separately from the connection, so a
hostile DNS server could in theory rebind between the check and the request. For stronger
isolation run the API in a network that cannot reach private ranges.
"""

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

from app.config import settings

ALLOWED_PORTS = {None, 80, 443}
BLOCKED_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".corp")


class UnsafeUrl(ValueError):
    """Message is safe to show to the user."""


class FetchError(Exception):
    """Message is safe to show to the user."""


def _is_public_ip(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).is_global
    except ValueError:
        return False


def validate_url(url: str) -> str:
    """Syntactic checks only (no DNS). Returns the URL unchanged when acceptable."""
    if not url or len(url) > 2000:
        raise UnsafeUrl("The URL is empty or too long")
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise UnsafeUrl("Only http and https URLs are allowed")
    host = (parts.hostname or "").lower()
    if not host:
        raise UnsafeUrl("The URL has no host")
    if parts.username or parts.password:
        raise UnsafeUrl("URLs with embedded credentials are not allowed")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrl("Invalid port") from exc
    if port not in ALLOWED_PORTS:
        raise UnsafeUrl("Only the standard ports 80 and 443 are allowed")
    if host == "localhost" or host.endswith(BLOCKED_SUFFIXES) or "." not in host and ":" not in host:
        raise UnsafeUrl("Internal host names are not allowed")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return url.strip()  # a normal hostname
    if not _is_public_ip(host):
        raise UnsafeUrl("Private or reserved IP addresses are not allowed")
    return url.strip()


def ensure_public_host(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise FetchError("Could not resolve the host name") from exc
    addresses = {info[4][0] for info in infos}
    if not addresses or not all(_is_public_ip(a) for a in addresses):
        raise UnsafeUrl("That host resolves to a private or reserved address")


def fetch_url(url: str) -> bytes:
    import httpx

    current = url
    for _ in range(4):
        validate_url(current)
        ensure_public_host(urlsplit(current).hostname or "")
        try:
            with httpx.Client(
                timeout=settings.fetch_timeout_seconds,
                follow_redirects=False,
                headers={"User-Agent": "JobAssistant/0.3 (personal use feed reader)"},
            ) as client, client.stream("GET", current) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError("Redirect without a location")
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise FetchError(f"The server answered HTTP {response.status_code}")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > settings.max_feed_bytes:
                        raise FetchError("The feed is too large")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as exc:
            raise FetchError("Could not download the feed") from exc
    raise FetchError("Too many redirects")
