"""Discover reachable devices on the local private network."""

from __future__ import annotations

import ipaddress
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

PING_TIMEOUT_SECONDS = 1
MAX_WORKERS = 32
MAX_PREFIXLEN = 24


def _run(command: list[str]) -> str:
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    return completed.stdout


def local_ipv4_networks() -> list[ipaddress.IPv4Network]:
    networks: list[ipaddress.IPv4Network] = []
    seen: set[str] = set()
    for line in _run(["ip", "-4", "-o", "addr", "show", "scope", "global"]).splitlines():
        parts = line.split()
        if "inet" not in parts:
            continue
        cidr = parts[parts.index("inet") + 1]
        interface = ipaddress.ip_interface(cidr)
        if not interface.ip.is_private:
            continue
        network = interface.network
        if network.prefixlen < MAX_PREFIXLEN:
            network = ipaddress.ip_network(f"{interface.ip}/{MAX_PREFIXLEN}", strict=False)
        key = str(network)
        if key not in seen:
            seen.add(key)
            networks.append(network)
    return networks


def local_ipv4_addresses() -> set[str]:
    addresses: set[str] = set()
    for line in _run(["ip", "-4", "-o", "addr", "show", "scope", "global"]).splitlines():
        parts = line.split()
        if "inet" not in parts:
            continue
        addresses.add(str(ipaddress.ip_interface(parts[parts.index("inet") + 1]).ip))
    return addresses


def neighbor_addresses() -> set[str]:
    found: set[str] = set()
    for line in _run(["ip", "neigh", "show"]).splitlines():
        parts = line.split()
        if not parts:
            continue
        try:
            address = ipaddress.ip_address(parts[0])
        except ValueError:
            continue
        if address.version == 4 and address.is_private and "FAILED" not in line:
            found.add(str(address))
    return found


def ping_address(address: str) -> bool:
    try:
        completed = subprocess.run(
            ["ping", "-c", "1", "-W", str(PING_TIMEOUT_SECONDS), address],
            capture_output=True,
            text=True,
            timeout=PING_TIMEOUT_SECONDS + 1,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def reverse_name(address: str) -> str:
    try:
        hostname, _aliases, _ips = socket.gethostbyaddr(address)
    except OSError:
        return address
    hostname = hostname.strip().rstrip(".")
    return hostname or address


def discover_devices() -> list[dict[str, Any]]:
    networks = local_ipv4_networks()
    local_addresses = local_ipv4_addresses()
    candidates: set[str] = set()
    for network in networks:
        for host in network.hosts():
            candidates.add(str(host))
    candidates.update(
        address
        for address in neighbor_addresses()
        if any(ipaddress.ip_address(address) in network for network in networks)
    )
    candidates -= local_addresses

    reachable: set[str] = set()
    workers = min(MAX_WORKERS, max(1, len(candidates)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(ping_address, address): address for address in candidates}
        for future in as_completed(futures):
            address = futures[future]
            if future.result():
                reachable.add(address)

    devices = []
    for address in sorted(reachable, key=lambda value: ipaddress.ip_address(value)):
        devices.append(
            {
                "ip_or_hostname": address,
                "name": reverse_name(address),
            }
        )
    return devices
