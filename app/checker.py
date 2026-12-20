"""Host reachability checks using TCP connect, with ping as fallback."""

from __future__ import annotations

import socket
import subprocess
import time
from typing import Any
from urllib.parse import urlparse

DEFAULT_PORTS = (22, 80, 443, 8006, 3389, 5900)
TCP_TIMEOUT_SECONDS = 0.8
PING_TIMEOUT_SECONDS = 2

TYPE_PORTS = {
    "ssh": 22,
    "http": 80,
    "https": 443,
    "proxmox": 8006,
    "rdp": 3389,
    "vnc": 5900,
    "smb": 445,
}


def _host_from_target(target: str) -> tuple[str | None, int | None]:
    value = target.strip()
    if not value:
        return None, None

    if "://" not in value and value.count(":") == 1 and not value.startswith("["):
        host, port_text = value.rsplit(":", 1)
        if port_text.isdigit():
            return host, int(port_text)

    parsed = urlparse(value if "://" in value else f"//{value}", scheme="")
    host = parsed.hostname
    port = parsed.port
    return host, port


def candidate_endpoints(host: dict[str, Any]) -> list[tuple[str, int]]:
    endpoints: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()

    def add(hostname: str | None, port: int | None) -> None:
        if not hostname or not port:
            return
        key = (hostname, port)
        if key not in seen:
            seen.add(key)
            endpoints.append(key)

    primary = host.get("ip_or_hostname") or ""
    primary_host, primary_port = _host_from_target(primary)
    add(primary_host or primary, primary_port)

    for method in host.get("connection_methods") or []:
        target = str(method.get("target") or "")
        method_type = str(method.get("type") or "").lower()
        hostname, port = _host_from_target(target)
        add(hostname or primary_host or primary, port or TYPE_PORTS.get(method_type))

    if not endpoints:
        fallback_host = primary_host or primary
        if fallback_host:
            for port in DEFAULT_PORTS:
                add(fallback_host, port)

    return endpoints


def tcp_check(hostname: str, port: int) -> tuple[bool, float | None, str]:
    started = time.perf_counter()
    try:
        with socket.create_connection((hostname, port), timeout=TCP_TIMEOUT_SECONDS):
            latency_ms = (time.perf_counter() - started) * 1000
            return True, round(latency_ms, 1), f"TCP {hostname}:{port} open"
    except OSError as exc:
        latency_ms = (time.perf_counter() - started) * 1000
        return False, round(latency_ms, 1), f"TCP {hostname}:{port} failed ({exc})"


def ping_check(hostname: str) -> tuple[bool, float | None, str]:
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            ["ping", "-c", "1", "-W", str(PING_TIMEOUT_SECONDS), hostname],
            capture_output=True,
            text=True,
            timeout=PING_TIMEOUT_SECONDS + 1,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return False, None, f"Ping unavailable ({exc})"

    latency_ms = (time.perf_counter() - started) * 1000
    if completed.returncode == 0:
        return True, round(latency_ms, 1), f"Ping {hostname} succeeded"
    return False, round(latency_ms, 1), f"Ping {hostname} failed"


def check_host(host: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    for hostname, port in candidate_endpoints(host):
        ok, latency_ms, detail = tcp_check(hostname, port)
        if ok:
            return {
                "status": "up",
                "latency_ms": latency_ms,
                "detail": detail,
            }
        failures.append(detail)

    hostname = host.get("ip_or_hostname") or ""
    parsed_host, _ = _host_from_target(hostname)
    ping_target = parsed_host or hostname
    if ping_target:
        ok, latency_ms, detail = ping_check(ping_target)
        if ok:
            return {
                "status": "up",
                "latency_ms": latency_ms,
                "detail": detail,
            }
        failures.append(detail)

    detail = failures[0] if failures else "No check target available"
    return {
        "status": "down",
        "latency_ms": None,
        "detail": detail,
    }
