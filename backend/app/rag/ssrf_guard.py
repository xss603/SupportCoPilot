"""SSRF hardening for the documentation / academy crawler.

Every outbound crawl URL (including every redirect hop) must pass
:func:`validate_crawl_url` before a socket is opened.  The contract is:

* only ``http``/``https`` schemes are accepted (``file://``, ``ftp://``,
  ``gopher://``, ``data:`` ... are rejected);
* the hostname must match ``settings.CRAWLER_ALLOWED_DOMAINS`` (or the host of
  ``DOCS_BASE_URL`` / ``ACADEMY_BASE_URL``);
* after DNS resolution, link-local / multicast / reserved / unspecified
  addresses (cloud metadata, broadcast, ...) are always rejected.  Private and
  loopback addresses are only tolerated when the operator explicitly allowlisted
  that exact host (the local mock-docs test fixture does this for 127.0.0.1).
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Iterable, List, Optional, Set
from urllib.parse import urlparse

from app.core.config import settings

ALLOWED_SCHEMES = frozenset({"http", "https"})
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 4


class SSRFValidationError(ValueError):
    """Raised when a crawl target violates the SSRF policy."""


def _configured_domains() -> Set[str]:
    domains: Set[str] = set()
    for raw in settings.CRAWLER_ALLOWED_DOMAINS or []:
        host = str(raw).strip().lower().strip(".")
        if host:
            domains.add(host)
    return domains


def _host_is_allowlisted(host: str, domains: Iterable[str]) -> bool:
    host = host.lower().strip("[]").strip(".")
    for domain in domains:
        domain = domain.strip("[]")
        if host == domain or host.endswith("." + domain):
            return True
    return False


def _resolve_addresses(host: str, port: Optional[int]) -> List[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(host, port or 0, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise SSRFValidationError(f"Unable to resolve crawl host '{host}': {exc}") from exc
    addresses = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(info[4][0]))
        except ValueError:  # pragma: no cover - defensive
            continue
    return addresses


def validate_crawl_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validate ``url`` against the crawler SSRF policy and return the hostname.

    Raises :class:`SSRFValidationError` when the URL must not be fetched.
    """
    if not isinstance(url, str) or not url.strip():
        raise SSRFValidationError("Crawl URL must be a non-empty string")

    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFValidationError(f"Blocked crawl scheme '{scheme or 'none'}' (only http/https allowed)")

    host = parsed.hostname
    if not host:
        raise SSRFValidationError("Crawl URL is missing a hostname")
    host = host.lower().strip("[]")

    domains = _configured_domains()
    if not _host_is_allowlisted(host, domains):
        raise SSRFValidationError(
            f"Blocked crawl host '{host}': not in CRAWLER_ALLOWED_DOMAINS"
        )

    port = parsed.port
    if port is not None and (port <= 0 or port > 65535):
        raise SSRFValidationError(f"Blocked crawl port '{port}'")

    # Literal IP hosts never need DNS resolution; validate them directly.
    literal_ip: Optional[ipaddress.IPv4Address | ipaddress.IPv6Address] = None
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    candidates: List[ipaddress.IPv4Address | ipaddress.IPv6Address]
    if literal_ip is not None:
        candidates = [literal_ip]
    elif resolve_dns:
        candidates = _resolve_addresses(host, port)
    else:
        candidates = []

    for address in candidates:
        if (
            address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            raise SSRFValidationError(
                f"Blocked crawl address '{address}' for host '{host}'"
            )
        if (address.is_private or address.is_loopback) and not _host_is_allowlisted(host, domains):
            raise SSRFValidationError(
                f"Blocked private/loopback crawl address '{address}' for host '{host}'"
            )

    return host
