"""TLS helpers for outbound controller and cloud API requests."""

from __future__ import annotations

import ipaddress
import os
import ssl
from urllib.parse import urlparse


def _env_flag(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}


def host_is_local(hostname: str) -> bool:
    value = (hostname or "").strip().strip("[]")
    if not value:
        return False
    if value.lower() in {"localhost", "localhost.localdomain"}:
        return True
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return value.lower().endswith(".local") or value.lower().endswith(".lan")
    return bool(address.is_private or address.is_loopback or address.is_link_local)


def ssl_context_for_url(url: str) -> ssl.SSLContext:
    context = ssl.create_default_context()
    hostname = urlparse(url).hostname or ""
    insecure = _env_flag("HOMELAB_TLS_INSECURE") or (
        not _env_flag("HOMELAB_TLS_VERIFY") and host_is_local(hostname)
    )
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def require_http_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Controller URL must start with http:// or https://")
    return url
