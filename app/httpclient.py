"""Safer urllib helpers for outbound controller, cloud, and update requests."""

from __future__ import annotations

import ipaddress
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

MAX_RESPONSE_BYTES = 2_000_000
MAX_ARCHIVE_BYTES = 50_000_000
BLOCKED_HOSTS = {
    "169.254.169.254",
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
}


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        parsed = urlparse(newurl)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise urllib.error.URLError("Redirect blocked")
        previous = urlparse(req.full_url)
        if previous.scheme == "https" and parsed.scheme == "http":
            raise urllib.error.URLError("HTTPS redirect to HTTP blocked")
        require_safe_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def require_safe_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://")
    hostname = (parsed.hostname or "").strip().strip("[]").lower()
    if hostname in BLOCKED_HOSTS:
        raise ValueError("That address is not allowed")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return url
    if address.is_multicast or address.is_unspecified or str(address) in BLOCKED_HOSTS:
        raise ValueError("That address is not allowed")
    return url


def urlopen(request: urllib.request.Request, timeout: float, context: Any = None):
    require_safe_url(request.full_url)
    handlers: list[Any] = [SafeRedirectHandler]
    if context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=context))
    opener = urllib.request.build_opener(*handlers)
    return opener.open(request, timeout=timeout)


def read_limited(response: Any, limit: int = MAX_RESPONSE_BYTES) -> bytes:
    raw = response.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("The response was too large")
    return raw
