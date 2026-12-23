"""Fetch UniFi device and client icons and attach them to inventory hosts."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from app import db
from app.httpclient import read_limited, urlopen
from app.tls import ssl_context_for_url
from app.unifi import UnifiError, client_from_settings

ICON_DIR = db.DATA_DIR / "icons"
CATALOG_PATH = db.DATA_DIR / "unifi-fingerprint.json"
CATALOG_URL = "https://static.ui.com/fingerprint/ui/public.json"
CATALOG_TTL_SECONDS = 24 * 60 * 60
NETWORK_TTL_SECONDS = 60
ICON_SIZE = "129x129"
MAX_ICON_BYTES = 500_000
ALLOWED_ICON_PREFIX = "https://static.ui.com/fingerprint/"

_lock = threading.Lock()
_catalog_cache: dict[str, Any] = {"loaded_at": 0.0, "index": {}}
_network_cache: dict[str, Any] = {"loaded_at": 0.0, "devices": [], "clients": []}


NODE_ICON_KEY_RE = re.compile(r"^[a-z0-9-]{1,64}$")


def icon_file(host_id: int) -> Path:
    return ICON_DIR / f"{int(host_id)}.png"


def node_icon_file(icon_key: str) -> Path | None:
    key = str(icon_key or "").strip().lower()
    if not NODE_ICON_KEY_RE.fullmatch(key):
        return None
    return ICON_DIR / f"node-{key}.png"


def attach_host_icons(hosts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        _sync_icons(hosts)
    except Exception:
        pass
    for host in hosts:
        host_id = int(host["id"])
        path = icon_file(host_id)
        key = str(host.get("icon_key") or "")
        if path.is_file() and key:
            host["icon"] = _host_icon_url(host_id, key, path)
        else:
            host["icon"] = ""
    return hosts


def poll_icons(*, force: bool = False) -> None:
    if force:
        with _lock:
            _network_cache["loaded_at"] = 0.0
    try:
        _sync_icons(db.list_hosts(), force=force)
    except Exception:
        pass


def attach_topology_icons(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        hosts = attach_host_icons(db.list_hosts())
        hosts_by_id = {int(host["id"]): host for host in hosts}
        devices, clients = _unifi_network()
        catalog = _catalog_index()
        devices_by_ip = {_norm_ip(item.get("lan_ip") or item.get("ip")): item for item in devices}
        devices_by_mac = {_norm_mac(item.get("mac")): item for item in devices if _norm_mac(item.get("mac"))}
        clients_by_ip = {_norm_ip(item.get("ip") or item.get("last_ip")): item for item in clients}
        clients_by_mac = {_norm_mac(item.get("mac")): item for item in clients if _norm_mac(item.get("mac"))}
        ICON_DIR.mkdir(parents=True, exist_ok=True)
        for node in nodes:
            host_id = node.get("host_id")
            host = hosts_by_id.get(int(host_id)) if host_id not in (None, "") else None
            if host and host.get("icon"):
                node["image"] = host["icon"]
                continue
            cache_key = _node_cache_key(node)
            path = node_icon_file(cache_key) if cache_key else None
            if path is None:
                continue
            ip = _norm_ip(node.get("ip"))
            mac = _norm_mac(node.get("mac"))
            source = _icon_source(
                {"model": node.get("model"), "name": node.get("name")},
                devices_by_ip.get(ip) or devices_by_mac.get(mac),
                clients_by_ip.get(ip) or clients_by_mac.get(mac),
                catalog,
            )
            if source is None:
                continue
            key, url = source
            meta = path.with_suffix(".key")
            if not (path.is_file() and meta.is_file() and meta.read_text(encoding="utf-8") == key):
                if not _download_icon(url, path):
                    continue
                meta.write_text(key, encoding="utf-8")
            node["image"] = f"/api/unifi-icons/{cache_key}?v={key}-{int(path.stat().st_mtime)}"
    except Exception:
        pass
    return nodes


def _sync_icons(hosts: list[dict[str, Any]], *, force: bool = False) -> None:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    devices, clients = _unifi_network()
    catalog = _catalog_index()
    devices_by_ip = {_norm_ip(item.get("lan_ip") or item.get("ip")): item for item in devices}
    clients_by_ip = {_norm_ip(item.get("ip") or item.get("last_ip")): item for item in clients}
    for host in hosts:
        host_id = int(host["id"])
        ip = _norm_ip(host.get("ip_or_hostname"))
        source = _icon_source(
            host,
            devices_by_ip.get(ip),
            clients_by_ip.get(ip),
            catalog,
        )
        if source is None:
            continue
        key, url = source
        path = icon_file(host_id)
        if not force and host.get("icon_key") == key and path.is_file():
            continue
        if not _download_icon(url, path):
            continue
        db.set_host_icon(host_id, key)
        host["icon_key"] = key


def _icon_source(
    host: dict[str, Any],
    device: dict[str, Any] | None,
    client: dict[str, Any] | None,
    catalog: dict[str, dict[str, Any]],
) -> tuple[str, str] | None:
    if client:
        custom = str(client.get("icon_filename") or "").strip()
        if custom:
            return f"ui:{custom}", f"{ALLOWED_ICON_PREFIX}ui/icons/{custom}_{ICON_SIZE}.png"
        dev_id = client.get("dev_id_override") or client.get("dev_id")
        if dev_id not in (None, ""):
            engine = client.get("fingerprint_engine")
            if engine in (None, ""):
                engine = 0
            return (
                f"fp:{engine}:{dev_id}",
                f"{ALLOWED_ICON_PREFIX}{int(engine)}/{int(dev_id)}_{ICON_SIZE}.png",
            )
    catalog_item = None
    if device:
        catalog_item = _catalog_match(
            catalog,
            _sysid_hex(device.get("sysid")),
            device.get("shortname"),
            device.get("model"),
            device.get("name"),
        )
    if catalog_item is None:
        catalog_item = _catalog_match(
            catalog,
            host.get("model"),
            host.get("name"),
            client.get("product_model") if client else "",
        )
    if catalog_item is None:
        return None
    icon_id = str((catalog_item.get("icon") or {}).get("id") or "").strip()
    if not icon_id:
        return None
    return f"ui:{icon_id}", f"{ALLOWED_ICON_PREFIX}ui/icons/{icon_id}_{ICON_SIZE}.png"


def _catalog_keys(value: Any) -> list[str]:
    key = _norm_key(value)
    if not key:
        return []
    keys = [key]
    if key.startswith("unifi"):
        keys.append(key[5:])
        keys.append("usw" + key[5:])
    if key.startswith("pro") and not key.startswith("prox"):
        keys.append("usw" + key)
    return [item for item in keys if item]


def _catalog_match(catalog: dict[str, dict[str, Any]], *values: Any) -> dict[str, Any] | None:
    candidates: list[str] = []
    for value in values:
        candidates.extend(_catalog_keys(value))
    for key in candidates:
        if key in catalog:
            return catalog[key]
    for key in candidates:
        if len(key) < 5:
            continue
        for catalog_key, item in catalog.items():
            if key in catalog_key or catalog_key in key:
                return item
    return None


def _catalog_index() -> dict[str, dict[str, Any]]:
    now = time.time()
    with _lock:
        if _catalog_cache["index"] and now - float(_catalog_cache["loaded_at"]) < CATALOG_TTL_SECONDS:
            return _catalog_cache["index"]
    payload = _load_catalog()
    index: dict[str, dict[str, Any]] = {}
    for item in payload.get("devices") or []:
        if not isinstance(item, dict):
            continue
        product = item.get("product") if isinstance(item.get("product"), dict) else {}
        for value in (
            item.get("sysid"),
            item.get("sku"),
            product.get("abbrev"),
            product.get("name"),
        ):
            key = _norm_key(value)
            if key and key not in index:
                index[key] = item
    with _lock:
        _catalog_cache["loaded_at"] = now
        _catalog_cache["index"] = index
    return index


def _load_catalog() -> dict[str, Any]:
    if CATALOG_PATH.is_file() and time.time() - CATALOG_PATH.stat().st_mtime < CATALOG_TTL_SECONDS:
        try:
            payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                return payload
        except (OSError, json.JSONDecodeError):
            pass
    request = urllib.request.Request(CATALOG_URL, headers={"Accept": "application/json", "User-Agent": "homelab-monitor"})
    with urlopen(request, timeout=20, context=ssl_context_for_url(CATALOG_URL)) as response:
        raw = read_limited(response, 2_000_000)
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("UniFi fingerprint catalog was not an object")
    db.DATA_DIR.mkdir(parents=True, exist_ok=True)
    CATALOG_PATH.write_bytes(raw)
    return payload


def _unifi_network() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    now = time.time()
    with _lock:
        if now - float(_network_cache["loaded_at"]) < NETWORK_TTL_SECONDS:
            return list(_network_cache["devices"]), list(_network_cache["clients"])
    settings = db.get_controller_settings()
    client = client_from_settings(settings)
    devices: list[dict[str, Any]] = []
    clients: list[dict[str, Any]] = []
    if client.configured():
        try:
            devices, clients = client.list_classic_network()
        except UnifiError:
            devices, clients = [], []
    with _lock:
        _network_cache["loaded_at"] = now
        _network_cache["devices"] = devices
        _network_cache["clients"] = clients
    return devices, clients


def _download_icon(url: str, path: Path) -> bool:
    if not url.startswith(ALLOWED_ICON_PREFIX):
        return False
    request = urllib.request.Request(url, headers={"Accept": "image/png", "User-Agent": "homelab-monitor"})
    try:
        with urlopen(request, timeout=12, context=ssl_context_for_url(url)) as response:
            raw = read_limited(response, MAX_ICON_BYTES)
    except Exception:
        return False
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(path)
    return True


def _sysid_hex(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if text.isdigit():
        return format(int(text), "x")
    return text


def _norm_ip(value: Any) -> str:
    return str(value or "").strip().lower()


def _norm_mac(value: Any) -> str:
    return re.sub(r"[^0-9a-f]", "", str(value or "").strip().lower())


def _norm_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _node_cache_key(node: dict[str, Any]) -> str:
    mac = _norm_mac(node.get("mac"))
    if mac:
        return mac
    ip = _norm_ip(node.get("ip")).replace(".", "-")
    if ip and NODE_ICON_KEY_RE.fullmatch(f"ip-{ip}"):
        return f"ip-{ip}"
    return ""


def _host_icon_url(host_id: int, key: str, path: Path) -> str:
    stamp = int(path.stat().st_mtime)
    return f"/api/hosts/{int(host_id)}/icon?v={key}-{stamp}"
