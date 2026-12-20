"""Host reachability checks using TCP connect, with ping as fallback."""

from __future__ import annotations

import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urlparse

DEFAULT_PORTS = (22, 80, 443)
TCP_PING_PORTS = (22, 80, 443, 8006, 3389, 445)
TCP_TIMEOUT_SECONDS = 0.8
PING_TIMEOUT_SECONDS = 2
MAX_TCP_WORKERS = 8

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

    inferred_ports = False
    for method in host.get("connection_methods") or []:
        target = str(method.get("target") or "")
        method_type = str(method.get("type") or "").lower()
        hostname, port = _host_from_target(target)
        if method_type == "ping":
            ping_host = hostname or target or primary_host or primary
            if port:
                inferred_ports = True
                add(ping_host, port)
            elif ping_host:
                inferred_ports = True
                for ping_port in TCP_PING_PORTS:
                    add(ping_host, ping_port)
            continue
        chosen_port = port or TYPE_PORTS.get(method_type)
        if chosen_port:
            inferred_ports = True
        add(hostname or primary_host or primary, chosen_port)

    fallback_host = primary_host or primary
    if fallback_host and not inferred_ports and not primary_port:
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


def tcp_ping(target: str) -> dict[str, Any]:
    hostname, port = _host_from_target(target)
    hostname = hostname or target.strip()
    if not hostname:
        return {
            "status": "down",
            "latency_ms": None,
            "detail": "No address listed",
        }

    ports = (port,) if port else TCP_PING_PORTS
    failures: list[str] = []
    workers = min(MAX_TCP_WORKERS, len(ports))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(tcp_check, hostname, item) for item in ports]
        for future in as_completed(futures):
            ok, latency_ms, detail = future.result()
            tcp_detail = detail.replace("TCP ", "TCP ping ", 1)
            if ok:
                return {
                    "status": "up",
                    "latency_ms": latency_ms,
                    "detail": tcp_detail,
                }
            failures.append(tcp_detail)

    return {
        "status": "down",
        "latency_ms": None,
        "detail": failures[0] if failures else f"TCP ping {hostname} failed",
    }


def check_method(host: dict[str, Any], method: dict[str, Any]) -> dict[str, Any]:
    method_type = str(method.get("type") or "").lower()
    target = str(method.get("target") or host.get("ip_or_hostname") or "").strip()
    if method_type == "ping":
        return tcp_ping(target)

    hostname, port = _host_from_target(target)
    hostname = hostname or str(host.get("ip_or_hostname") or "").strip()
    parsed_host, _ = _host_from_target(hostname)
    hostname = parsed_host or hostname
    port = port or TYPE_PORTS.get(method_type)
    if hostname and port:
        ok, latency_ms, detail = tcp_check(hostname, port)
        return {
            "status": "up" if ok else "down",
            "latency_ms": latency_ms,
            "detail": detail,
        }
    if hostname:
        ok, latency_ms, detail = ping_check(hostname)
        return {
            "status": "up" if ok else "down",
            "latency_ms": latency_ms,
            "detail": detail,
        }
    return {
        "status": "down",
        "latency_ms": None,
        "detail": "No check target available",
    }


def check_host(host: dict[str, Any]) -> dict[str, Any]:
    endpoints = candidate_endpoints(host)
    failures: list[str] = []

    if endpoints:
        workers = min(MAX_TCP_WORKERS, len(endpoints))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(tcp_check, hostname, port) for hostname, port in endpoints
            ]
            for future in as_completed(futures):
                ok, latency_ms, detail = future.result()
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
