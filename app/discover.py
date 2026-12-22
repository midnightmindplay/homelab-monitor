"""Discover reachable devices on the local private network."""

from __future__ import annotations

import ipaddress
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

PING_TIMEOUT_SECONDS = 1
PORT_TIMEOUT_SECONDS = 0.35
MAX_WORKERS = 32
MAX_PREFIXLEN = 24
MIN_SCAN_PREFIXLEN = 24
MAX_SCAN_ADDRESSES = 1024
CLASSIFY_PORTS = (22, 53, 80, 443, 445, 554, 631, 1883, 8006, 8080, 8443, 9100)

DISCOVER_CATEGORIES = (
    "switch",
    "access_point",
    "firewall",
    "computer",
    "vm",
    "phone",
    "iot",
    "other",
)

CATEGORY_CATALOG = {
    "switch": ("Switch", "Network devices"),
    "access_point": ("AP", "Network devices"),
    "firewall": ("Firewall", "Network devices"),
    "computer": ("Workstations", "Computer devices"),
    "vm": ("VM", "VM"),
    "phone": ("Phone", "Computer devices"),
    "iot": ("IoT", "Computer devices"),
    "other": ("Discovered", "Discovered"),
}

HOSTNAME_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("switch", ("switch", "usw", "unifi-sw")),
    ("access_point", ("access-point", "accesspoint", "unifi-ap", "uap", "eap", "wifi-ap", "wlan-ap")),
    ("vm", ("vm", "lxc", "qemu", "container")),
    ("phone", ("iphone", "ipad", "android", "pixel", "galaxy", "oneplus", "phone", "mobile")),
    (
        "iot",
        (
            "iot",
            "nest",
            "ring",
            "sonos",
            "roku",
            "chromecast",
            "thermostat",
            "camera",
            "cam-",
            "doorbell",
            "plug",
            "shelly",
            "tasmota",
            "esp",
            "hs1",
            "kp",
            "kp400",
            "myq",
            "printer",
            "tv-",
            "smart-",
        ),
    ),
    (
        "computer",
        (
            "proxmox",
            "desktop",
            "laptop",
            "workstation",
            "macbook",
            "imac",
            "xps",
            "thinkpad",
            "server",
            "nas",
            "pc-",
            "win-",
        ),
    ),
    ("firewall", ("firewall", "pfsense", "opnsense", "udm", "usg", "gateway", "router", "unifi")),
)

OUI_RULES: dict[str, str] = {
    "00:0c:29": "computer",
    "00:50:56": "computer",
    "00:1a:11": "computer",
    "3c:22:fb": "computer",
    "b8:27:eb": "iot",
    "dc:a6:32": "iot",
    "e4:5f:01": "iot",
    "24:0a:c4": "iot",
    "50:c7:bf": "iot",
    "68:c6:3a": "phone",
    "f0:18:98": "phone",
    "ac:bc:32": "phone",
    "00:1b:63": "phone",
    "fc:ec:da": "access_point",
    "78:8a:20": "access_point",
    "24:5a:4c": "access_point",
    "74:83:c2": "access_point",
    "18:e8:29": "access_point",
    "80:2a:a8": "access_point",
    "f0:9f:c2": "access_point",
    "b4:fb:e4": "access_point",
    "70:a7:41": "switch",
    "d8:b3:70": "switch",
    "94:9f:3e": "iot",
    "00:17:88": "iot",
    "b0:be:76": "iot",
    "18:b4:30": "iot",
}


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


def parse_scan_networks(values: list[str]) -> list[ipaddress.IPv4Network]:
    networks: list[ipaddress.IPv4Network] = []
    seen: set[str] = set()
    for raw in values:
        text = str(raw or "").strip()
        if not text:
            continue
        if "/" not in text:
            raise ValueError(f"{text} must include a CIDR prefix, for example 192.168.1.0/24")
        try:
            network = ipaddress.ip_network(text, strict=False)
        except ValueError as exc:
            raise ValueError(f"{text} is not a valid CIDR range") from exc
        if not isinstance(network, ipaddress.IPv4Network):
            raise ValueError(f"{text} must be an IPv4 CIDR range")
        if not network.is_private:
            raise ValueError(f"{text} must be a private IPv4 CIDR range")
        if network.prefixlen < MIN_SCAN_PREFIXLEN:
            raise ValueError(f"{text} is too large; use /{MIN_SCAN_PREFIXLEN} or a smaller range")
        key = str(network)
        if key not in seen:
            seen.add(key)
            networks.append(network)
    if not networks:
        raise ValueError("Enter at least one IP range in CIDR form, for example 192.168.1.0/24")
    address_count = sum(network.num_addresses for network in networks)
    if address_count > MAX_SCAN_ADDRESSES:
        raise ValueError("Those ranges include too many addresses to scan")
    return networks


def cidr_from_address_mask(address: str, mask: str = "") -> str:
    text = str(address or "").strip()
    mask_text = str(mask or "").strip()
    if not text:
        return ""
    try:
        if "/" in text and not mask_text:
            network = ipaddress.ip_network(text, strict=False)
        elif mask_text:
            if "/" in mask_text:
                network = ipaddress.ip_network(f"{text.split('/')[0]}/{mask_text.split('/')[-1]}", strict=False)
            elif mask_text.isdigit():
                network = ipaddress.ip_network(f"{text.split('/')[0]}/{mask_text}", strict=False)
            else:
                network = ipaddress.ip_network(f"{text.split('/')[0]}/{mask_text}", strict=False)
        else:
            return ""
    except ValueError:
        return ""
    if not isinstance(network, ipaddress.IPv4Network) or not network.is_private:
        return ""
    return str(network)


def scan_addresses(network: ipaddress.IPv4Network) -> list[str]:
    if network.prefixlen >= 31:
        return [str(address) for address in network]
    return [str(host) for host in network.hosts()]


def local_ipv4_addresses() -> set[str]:
    addresses: set[str] = set()
    for line in _run(["ip", "-4", "-o", "addr", "show", "scope", "global"]).splitlines():
        parts = line.split()
        if "inet" not in parts:
            continue
        addresses.add(str(ipaddress.ip_interface(parts[parts.index("inet") + 1]).ip))
    return addresses


def neighbor_table() -> dict[str, str]:
    neighbors: dict[str, str] = {}
    for line in _run(["ip", "neigh", "show"]).splitlines():
        parts = line.split()
        if not parts:
            continue
        try:
            address = ipaddress.ip_address(parts[0])
        except ValueError:
            continue
        if address.version != 4 or not address.is_private or "FAILED" in line:
            continue
        mac = ""
        if "lladdr" in parts:
            mac = parts[parts.index("lladdr") + 1].lower()
        neighbors[str(address)] = mac
    return neighbors


def neighbor_addresses() -> set[str]:
    return set(neighbor_table())


def default_gateway() -> str | None:
    for line in _run(["ip", "-4", "route", "show", "default"]).splitlines():
        parts = line.split()
        if "via" in parts:
            return parts[parts.index("via") + 1]
    return None


def ping_address(address: str) -> bool:
    try:
        completed = subprocess.run(
            ["ping", "-c", "1", "-W", str(PING_TIMEOUT_SECONDS), "--", address],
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


def open_ports(address: str) -> set[int]:
    found: set[int] = set()
    for port in CLASSIFY_PORTS:
        try:
            with socket.create_connection((address, port), timeout=PORT_TIMEOUT_SECONDS):
                found.add(port)
        except OSError:
            continue
    return found


def _normalized_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


PREFIX_HINTS = {
    "hs1",
    "kp",
    "cam",
    "tv",
    "pc",
    "win",
    "smart",
    "esp",
    "ring",
    "nest",
    "sonos",
    "myq",
    "roku",
    "shelly",
}


def _hostname_category(name: str) -> str | None:
    normalized = _normalized_name(name)
    tokens = [token for token in normalized.split("-") if token]
    token_set = set(tokens)
    for category, hints in HOSTNAME_RULES:
        for hint in hints:
            hint_norm = hint.strip("-")
            if not hint_norm:
                continue
            if "-" in hint_norm:
                if hint_norm in normalized:
                    return category
                continue
            if hint_norm in token_set:
                return category
            if hint_norm in PREFIX_HINTS and any(token.startswith(hint_norm) for token in tokens):
                return category
            if len(hint_norm) >= 5 and any(token.startswith(hint_norm) for token in tokens):
                return category
    return None


def _oui_category(mac: str) -> str | None:
    if len(mac) < 8:
        return None
    return OUI_RULES.get(mac[:8])


def _port_category(ports: set[int]) -> str | None:
    if 8006 in ports:
        return "computer"
    if 9100 in ports or 631 in ports:
        return "iot"
    if 554 in ports or 1883 in ports:
        return "iot"
    if 445 in ports:
        return "computer"
    if ports & {80, 443, 8080, 8443} and not ports & {445, 8006}:
        return "iot"
    return None


def classify_device(
    address: str,
    name: str,
    mac: str = "",
    ports: set[int] | None = None,
    gateway: str | None = None,
) -> str:
    if gateway and address == gateway:
        return "firewall"
    hostname_category = _hostname_category(name)
    if hostname_category:
        return hostname_category
    normalized = _normalized_name(name)
    tokens = set(normalized.split("-"))
    if "ui" in tokens and "direct" in tokens:
        return "access_point"
    if "ups" in tokens or any(token.startswith("ups") for token in tokens):
        return "other"
    if any(token.endswith("server") for token in tokens):
        return "computer"
    oui_category = _oui_category(mac)
    if oui_category:
        return oui_category
    port_category = _port_category(ports or set())
    if port_category:
        return port_category
    return "other"


def discover_devices(networks: list[ipaddress.IPv4Network] | None = None) -> list[dict[str, Any]]:
    networks = list(networks or local_ipv4_networks())
    local_addresses = local_ipv4_addresses()
    neighbors = neighbor_table()
    gateway = default_gateway()
    candidates: set[str] = set()
    for network in networks:
        candidates.update(scan_addresses(network))
    candidates.update(
        address
        for address in neighbors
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

    details: dict[str, dict[str, Any]] = {}
    workers = min(MAX_WORKERS, max(1, len(reachable)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        name_futures = {pool.submit(reverse_name, address): address for address in reachable}
        port_futures = {pool.submit(open_ports, address): address for address in reachable}
        for future in as_completed(name_futures):
            address = name_futures[future]
            details.setdefault(address, {})["name"] = future.result()
        for future in as_completed(port_futures):
            address = port_futures[future]
            details.setdefault(address, {})["ports"] = future.result()

    devices = []
    for address in sorted(reachable, key=lambda value: ipaddress.ip_address(value)):
        name = details.get(address, {}).get("name") or address
        mac = neighbors.get(address, "")
        ports = details.get(address, {}).get("ports") or set()
        category = classify_device(address, name, mac, ports, gateway)
        devices.append(
            {
                "ip_or_hostname": address,
                "name": name,
                "mac": mac,
                "category": category,
            }
        )
    return devices
