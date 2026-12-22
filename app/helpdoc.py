"""Render the user guide with this install's machine name and addresses.

The page is rebuilt each time the service starts.
"""

from __future__ import annotations

import html
import os
import socket
import subprocess
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"
HELP_TEMPLATE = STATIC_DIR / "help.html"

_rendered_help = ""


def service_port() -> int:
    raw = (os.environ.get("HOMELAB_PORT") or os.environ.get("PORT") or "8000").strip()
    try:
        port = int(raw)
    except ValueError:
        return 8000
    return port if 1 <= port <= 65535 else 8000


def machine_names() -> tuple[str, str]:
    hostname = (socket.gethostname() or "localhost").strip() or "localhost"
    fqdn = (socket.getfqdn() or hostname).strip() or hostname
    return hostname, fqdn


def display_name(value: str) -> str:
    text = (value or "").strip()
    if text.lower() == "homelab":
        return "Homelab"
    if text.lower() in {"homelab.brain", "homelab.local"}:
        return "Homelab Monitor"
    return text


def local_ipv4_addresses() -> list[str]:
    addresses: list[str] = []
    seen: set[str] = set()

    def add(address: str) -> None:
        value = (address or "").strip()
        if not value or value in seen:
            return
        seen.add(value)
        addresses.append(value)

    add("127.0.0.1")
    try:
        output = subprocess.check_output(
            ["ip", "-4", "-o", "addr", "show", "scope", "global"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        output = ""
    for line in output.splitlines():
        parts = line.split()
        if "inet" not in parts:
            continue
        cidr = parts[parts.index("inet") + 1]
        add(cidr.split("/", 1)[0])
    if len(addresses) == 1:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                add(info[4][0])
        except OSError:
            pass
    return addresses


def install_urls(hostname: str, fqdn: str, addresses: list[str], port: int) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()

    def add(host: str) -> None:
        value = (host or "").strip()
        if not value:
            return
        url = f"http://{value}:{port}"
        if url not in seen:
            seen.add(url)
            urls.append(url)

    add("127.0.0.1")
    add(hostname)
    if fqdn.lower() != hostname.lower():
        add(fqdn)
    for address in addresses:
        add(address)
    return urls


def _code_list(values: list[str]) -> str:
    return ", ".join(f"<code>{html.escape(value)}</code>" for value in values)


def _url_items(urls: list[str]) -> str:
    return "".join(f"<li><code>{html.escape(url)}</code></li>" for url in urls)


def render_help_html() -> str:
    hostname, fqdn = machine_names()
    addresses = local_ipv4_addresses()
    port = service_port()
    urls = install_urls(hostname, fqdn, addresses, port)
    template = HELP_TEMPLATE.read_text(encoding="utf-8")
    replacements = {
        "{{HOSTNAME}}": html.escape(display_name(hostname)),
        "{{FQDN}}": html.escape(display_name(fqdn) if fqdn.lower() != hostname.lower() else "Homelab Monitor"),
        "{{PORT}}": str(port),
        "{{IP_LIST}}": _code_list(addresses),
        "{{URL_LIST}}": _url_items(urls),
        "{{LOCAL_URL}}": html.escape(f"http://127.0.0.1:{port}"),
        "{{PRIMARY_LAN_URL}}": html.escape(next((url for url in urls if "127.0.0.1" not in url), urls[0])),
    }
    rendered = template
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    return rendered


def refresh_help_documentation() -> str:
    global _rendered_help
    _rendered_help = render_help_html()
    return _rendered_help


def current_help_html() -> str:
    return _rendered_help or refresh_help_documentation()
