"""FastAPI application for the homelab monitor."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.checker import check_method, tcp_ping
from app.discover import CATEGORY_CATALOG, cidr_from_address_mask, discover_devices, local_ipv4_networks, parse_scan_networks
from app.schemas import (
    CatalogGroupUpdate,
    CatalogOption,
    CatalogReorder,
    CatalogResponse,
    CatalogWrite,
    HostReorder,
    CheckResult,
    ControllerSettingsRead,
    ControllerSettingsWrite,
    ControllerTestResult,
    DiscoverImportRequest,
    DiscoverImportResult,
    DiscoverRequest,
    DiscoverySettingsWrite,
    DiscoverResult,
    HostRead,
    HostWrite,
    MetaResponse,
    TcpPingRequest,
    host_to_write_dict,
)
from app.unifi import UnifiError, client_from_settings
from app.vendors import (
    VendorError,
    integration_categories,
    FIREWALL_DHCP_VENDORS,
    list_dhcp_scopes,
    list_inventory,
    proxmox_discovery_warning,
    test_connection,
    vendor_by_id,
    vendor_catalog,
)

CATALOG_KIND_MAP = {
    "locations": "location",
    "device-types": "device_type",
    "device-type-groups": "device_type_group",
}

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

CONNECTION_TYPES = ["ssh", "https", "http", "proxmox", "rdp", "vnc", "smb", "ping", "other"]
CHECK_ALL_WORKERS = 8


def _parse_checked_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _method_due_for_poll(method_check: dict, now: datetime) -> bool:
    interval = int(method_check.get("poll_interval_seconds") or 60)
    last_checked = _parse_checked_at(method_check.get("last_checked_at"))
    if last_checked is None:
        return True
    return (now - last_checked).total_seconds() >= interval


def _summary_from_methods(host: dict) -> tuple[str, float | None, str]:
    checks = host.get("method_checks") or []
    known = [item for item in checks if item.get("last_status") in {"up", "down"}]
    if not known:
        return "unknown", None, "No connection method checks yet"
    up = [item for item in known if item.get("last_status") == "up"]
    down = [item for item in known if item.get("last_status") == "down"]
    if up and down:
        failed = down[0]
        label = failed.get("label") or failed.get("type") or "method"
        return "degraded", up[0].get("last_latency_ms"), f"{label} is down"
    if up:
        best = min(
            up,
            key=lambda item: item.get("last_latency_ms")
            if item.get("last_latency_ms") is not None
            else 10**9,
        )
        label = best.get("label") or best.get("type") or "method"
        return "up", best.get("last_latency_ms"), f"{label} is up"
    latest = known[-1]
    label = latest.get("label") or latest.get("type") or "method"
    return "down", latest.get("last_latency_ms"), f"{label} is down"


def _run_method_check(host: dict, index: int) -> None:
    methods = host.get("connection_methods") or []
    if index < 0 or index >= len(methods):
        return
    method = methods[index]
    checked = check_method(host, method)
    method_key = db.method_history_key(index, method)
    saved = db.save_method_check_result(
        host["id"],
        method_key,
        checked["status"],
        checked["latency_ms"],
        checked["detail"],
    )
    if saved is None:
        return
    summary_status, summary_latency, summary_detail = _summary_from_methods(saved)
    db.save_check_result(
        saved["id"],
        summary_status,
        summary_latency,
        summary_detail,
    )


async def poll_hosts() -> None:
    in_flight: set[tuple[int, str]] = set()
    while True:
        now = datetime.now(timezone.utc)
        for host in db.list_hosts():
            methods = host.get("connection_methods") or []
            checks = host.get("method_checks") or []
            for index, method in enumerate(methods):
                method_key = db.method_history_key(index, method)
                flight_key = (host["id"], method_key)
                method_check = checks[index] if index < len(checks) else method
                if flight_key in in_flight or not _method_due_for_poll(method_check, now):
                    continue
                in_flight.add(flight_key)

                async def run_one(
                    current: dict = host,
                    method_index: int = index,
                    key: tuple[int, str] = flight_key,
                ) -> None:
                    try:
                        await asyncio.to_thread(_run_method_check, current, method_index)
                    finally:
                        in_flight.discard(key)

                asyncio.create_task(run_one())
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    poller = asyncio.create_task(poll_hosts())
    try:
        yield
    finally:
        poller.cancel()
        try:
            await poller
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Homelab Monitor", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def disable_ui_cache(request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> HTMLResponse:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    script = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    html = html.replace(
        '<script src="/static/monitor.js?v=20261220-firewall"></script>',
        f"<script>\n{script}\n</script>",
    )
    html = html.replace(
        '<script src="/static/app.js"></script>',
        f"<script>\n{script}\n</script>",
    )
    return HTMLResponse(html, headers={"Cache-Control": "no-store, max-age=0"})


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/meta", response_model=MetaResponse)
def meta() -> MetaResponse:
    hosts = db.list_hosts()
    catalogs = db.list_catalogs()
    tags = sorted({tag for host in hosts for tag in host["tags"]}, key=str.lower)
    return MetaResponse(
        locations=[item["name"] for item in catalogs["locations"]],
        device_types=[item["name"] for item in catalogs["device_types"]],
        tags=tags,
        connection_types=CONNECTION_TYPES,
    )


def _validate_host_catalogs(payload: HostWrite) -> None:
    checks = (
        ("location", payload.location, "locations"),
        ("device_type", payload.device_type, "device types"),
    )
    for kind, value, label in checks:
        if not value:
            raise HTTPException(
                status_code=400,
                detail=f"Select a {kind.replace('_', ' ')} from Config first",
            )
        if value not in db.catalog_names(kind):
            raise HTTPException(
                status_code=400,
                detail=f"{value} is not a configured {label[:-1] if label.endswith('s') else label}",
            )


@app.get("/api/catalogs", response_model=CatalogResponse)
def get_catalogs() -> dict:
    return db.list_catalogs()


@app.post("/api/catalogs/{catalog_key}", response_model=CatalogOption, status_code=201)
def create_catalog_option(catalog_key: str, payload: CatalogWrite) -> dict:
    kind = CATALOG_KIND_MAP.get(catalog_key)
    if kind is None:
        raise HTTPException(status_code=404, detail="Unknown catalog")
    try:
        return db.add_catalog_option(kind, payload.name, payload.group)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/catalogs/{catalog_key}/reorder", response_model=list[CatalogOption])
def reorder_catalog_options(catalog_key: str, payload: CatalogReorder) -> list[dict]:
    kind = CATALOG_KIND_MAP.get(catalog_key)
    if kind is None:
        raise HTTPException(status_code=404, detail="Unknown catalog")
    try:
        return db.reorder_catalog(kind, payload.ids, payload.group)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/catalogs/device-types/{option_id}", response_model=CatalogOption)
def update_device_type(option_id: int, payload: CatalogGroupUpdate) -> dict:
    try:
        updated = db.update_device_type_group(option_id, payload.group)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Option not found")
    return updated


@app.delete("/api/catalogs/{catalog_key}/{option_id}", status_code=204)
def delete_catalog_option(
    catalog_key: str,
    option_id: int,
    reassign_to: str | None = Query(default=None, max_length=120),
) -> Response:
    kind = CATALOG_KIND_MAP.get(catalog_key)
    if kind is None:
        raise HTTPException(status_code=404, detail="Unknown catalog")
    try:
        deleted = db.delete_catalog_option(kind, option_id, reassign_to)
    except db.CatalogInUseError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "in_use",
                "message": f"{exc.name} is still assigned to {exc.assigned_to}",
                "name": exc.name,
                "assigned_to": exc.assigned_to,
                "replacements": exc.replacements,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Option not found")
    return Response(status_code=204)


@app.get("/api/hosts", response_model=list[HostRead])
def list_hosts() -> list[dict]:
    return db.list_hosts()


@app.post("/api/hosts", response_model=HostRead, status_code=201)
def create_host(payload: HostWrite) -> dict:
    _validate_host_catalogs(payload)
    return db.create_host(host_to_write_dict(payload))


def _ensure_discover_catalogs(categories: list[str]) -> None:
    groups = db.catalog_names("device_type_group")
    types = db.catalog_names("device_type")
    for category in categories:
        type_name, group_name = CATEGORY_CATALOG[category]
        if group_name not in groups:
            db.add_catalog_option("device_type_group", group_name)
            groups.add(group_name)
        if type_name not in types:
            db.add_catalog_option("device_type", type_name, group_name)
            types.add(type_name)


@app.get("/api/discovery/vendors")
def get_discovery_vendors() -> list[dict]:
    return vendor_catalog()


@app.get("/api/discovery/networks")
def get_discovery_networks() -> dict:
    return {"networks": [str(network) for network in local_ipv4_networks()]}


@app.get("/api/discovery/dhcp-scopes")
def get_discovery_dhcp_scopes() -> dict:
    scopes: list[dict] = []
    warnings: list[str] = []
    queried = []
    for vendor_id in FIREWALL_DHCP_VENDORS:
        try:
            public = db.public_vendor_settings(vendor_id)
        except ValueError:
            continue
        if not public.get("configured"):
            continue
        queried.append(public.get("name") or vendor_id)
        try:
            for item in list_dhcp_scopes(vendor_id, db.get_vendor_settings(vendor_id)):
                cidr = cidr_from_address_mask(item.get("cidr") or "")
                if not cidr:
                    continue
                scopes.append(
                    {
                        "vendor": vendor_id,
                        "firewall": public.get("name") or vendor_id,
                        "name": item.get("name") or cidr,
                        "cidr": cidr,
                        "start": item.get("start") or "",
                        "stop": item.get("stop") or "",
                        "vlan": item.get("vlan") or "",
                    }
                )
        except (VendorError, ValueError) as exc:
            warnings.append(f"{public.get('name') or vendor_id}: {exc}")
    networks = []
    for item in scopes:
        if item["cidr"] not in networks:
            networks.append(item["cidr"])
    if not queried:
        raise HTTPException(
            status_code=400,
            detail="Save a firewall integration in Config → Integrations first",
        )
    if not networks:
        detail = "The firewall did not return any DHCP scopes"
        if warnings:
            detail = "; ".join(warnings)
        raise HTTPException(status_code=400, detail=detail)
    return {"networks": networks, "scopes": scopes, "warnings": warnings, "firewalls": queried}


@app.get("/api/integrations")
def get_integrations() -> dict:
    return db.list_integrations()


@app.get("/api/integrations/categories")
def get_integration_categories() -> list[dict]:
    return integration_categories()


@app.get("/api/integrations/{vendor_id}")
def get_integration(vendor_id: str) -> dict:
    try:
        return db.public_vendor_settings(vendor_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/integrations/{vendor_id}")
def save_integration(vendor_id: str, payload: DiscoverySettingsWrite) -> dict:
    try:
        db.save_discovery_settings(vendor_id, payload.fields)
        return db.list_integrations()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/integrations/{vendor_id}/test", response_model=ControllerTestResult)
def test_integration(vendor_id: str) -> dict:
    if vendor_by_id(vendor_id) is None:
        raise HTTPException(status_code=400, detail="Select a supported integration first")
    settings = db.get_vendor_settings(vendor_id)
    try:
        return test_connection(vendor_id, settings)
    except VendorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/discovery/settings")
def get_discovery_settings() -> dict:
    return db.public_discovery_settings()


@app.get("/api/discovery/keys")
def get_saved_api_keys() -> dict:
    return {"keys": db.list_saved_api_keys()}


@app.put("/api/discovery/settings")
def save_discovery_settings(payload: DiscoverySettingsWrite) -> dict:
    try:
        return db.save_discovery_settings(payload.vendor, payload.fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/discovery/test", response_model=ControllerTestResult)
def test_discovery_settings() -> dict:
    vendor = db.get_discovery_vendor()
    if not vendor:
        raise HTTPException(status_code=400, detail="Select a hardware vendor first")
    settings = db.get_vendor_settings(vendor)
    try:
        return test_connection(vendor, settings)
    except VendorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/controller", response_model=ControllerSettingsRead)
def get_controller() -> dict:
    return db.public_controller_settings()


@app.put("/api/controller", response_model=ControllerSettingsRead)
def save_controller(payload: ControllerSettingsWrite) -> dict:
    return db.save_controller_settings(
        url=payload.url,
        username=payload.username,
        site=payload.site,
        api_key=payload.api_key,
        password=payload.password,
    )


@app.post("/api/controller/test", response_model=ControllerTestResult)
def test_controller() -> dict:
    settings = db.get_controller_settings()
    client = client_from_settings(settings)
    if not client.configured():
        raise HTTPException(
            status_code=400,
            detail="Save a UniFi API key or local username and password first",
        )
    try:
        return client.test_connection()
    except UnifiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/hosts/discover", response_model=DiscoverResult)
def discover_hosts(payload: DiscoverRequest) -> dict:
    if payload.location not in db.catalog_names("location"):
        raise HTTPException(
            status_code=400,
            detail=f"{payload.location} is not a configured location",
        )
    _ensure_discover_catalogs(payload.device_types)
    hosts_by_address = {
        host["ip_or_hostname"]: host
        for host in db.list_hosts()
    }
    existing = set(hosts_by_address)
    vendor = payload.integration or (db.get_discovery_vendor() if payload.use_controller else "")
    if vendor:
        settings = db.get_vendor_settings(vendor)
        try:
            public = db.public_vendor_settings(vendor)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not public.get("configured"):
            raise HTTPException(
                status_code=400,
                detail=f"Save the {public.get('name') or vendor} API settings in Config → Integrations first",
            )
        if not public.get("discover", True):
            raise HTTPException(
                status_code=400,
                detail=f"{public.get('name') or vendor} is a monitoring integration and cannot import devices",
            )
        try:
            found = list_inventory(vendor, settings)
        except VendorError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        settings = {}
        try:
            networks = parse_scan_networks(payload.networks)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        found = discover_devices(networks)
    selected = set(payload.device_types)
    matched = [device for device in found if device["category"] in selected]
    skipped = []
    listed = []
    warning = proxmox_discovery_warning(settings, found) if vendor == "proxmox" else ""
    for device in matched:
        address = device["ip_or_hostname"]
        type_name, _group_name = CATEGORY_CATALOG[device["category"]]
        current = hosts_by_address.get(address)
        in_inventory = address in existing
        if in_inventory:
            skipped.append(address)
        listed.append(
            {
                "name": (current or device)["name"] if current else device["name"],
                "ip_or_hostname": address,
                "location": (current or {}).get("location") or payload.location,
                "device_type": (current or {}).get("device_type") or type_name,
                "model": device.get("model") or (current or {}).get("model") or "",
                "source_node": device.get("node") or (current or {}).get("source_node") or "",
                "source_id": device.get("source_id") or (current or {}).get("source_id") or "",
                "category": device["category"],
                "tags": ["discovered", device["category"]],
                "connection_methods": [
                    {
                        "type": "ping",
                        "target": address,
                        "label": "Ping",
                        "poll_interval_seconds": 60,
                    }
                ],
                "added": False,
                "in_inventory": in_inventory,
            }
        )
    return {
        "scanned": len(found),
        "found": len(matched),
        "added": [],
        "skipped": skipped,
        "listed": listed,
        "warning": warning,
    }


@app.post("/api/hosts/discover/import", response_model=DiscoverImportResult)
def import_discovered_hosts(payload: DiscoverImportRequest) -> dict:
    existing = {host["ip_or_hostname"] for host in db.list_hosts()}
    added = []
    skipped = []
    for device in payload.devices:
        if device.location not in db.catalog_names("location"):
            raise HTTPException(
                status_code=400,
                detail=f"{device.location} is not a configured location",
            )
        if device.device_type not in db.catalog_names("device_type"):
            raise HTTPException(
                status_code=400,
                detail=f"{device.device_type} is not a configured device type",
            )
        if device.ip_or_hostname in existing:
            skipped.append(device.ip_or_hostname)
            continue
        created = db.create_host(
            {
                "name": device.name,
                "location": device.location,
                "device_type": device.device_type,
                "model": device.model,
                "source_node": device.source_node,
                "source_id": device.source_id,
                "ip_or_hostname": device.ip_or_hostname,
                "tags": device.tags or (["discovered", device.category] if device.category else ["discovered"]),
                "connection_methods": [method.model_dump() for method in device.connection_methods]
                or [
                    {
                        "type": "ping",
                        "target": device.ip_or_hostname,
                        "label": "Ping",
                        "poll_interval_seconds": 60,
                    }
                ],
            }
        )
        added.append(created)
        existing.add(device.ip_or_hostname)
    return {"added": added, "skipped": skipped}


@app.post("/api/hosts/check", response_model=list[CheckResult])
def check_all() -> list[CheckResult]:
    hosts = db.list_hosts()
    if not hosts:
        return []
    workers = min(CHECK_ALL_WORKERS, len(hosts))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_run_check, hosts))


@app.put("/api/hosts/reorder", response_model=list[HostRead])
def reorder_hosts(payload: HostReorder) -> list[dict]:
    try:
        return db.reorder_hosts(payload.ids, payload.location)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/hosts/{host_id}", response_model=HostRead)
def get_host(host_id: int) -> dict:
    host = db.get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return host


@app.put("/api/hosts/{host_id}", response_model=HostRead)
def update_host(host_id: int, payload: HostWrite) -> dict:
    _validate_host_catalogs(payload)
    host = db.update_host(host_id, host_to_write_dict(payload))
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return host


@app.delete("/api/hosts/{host_id}", status_code=204)
def delete_host(host_id: int) -> Response:
    if not db.delete_host(host_id):
        raise HTTPException(status_code=404, detail="Host not found")
    return Response(status_code=204)


def _method_results(host: dict) -> list[dict]:
    results = []
    for index, method in enumerate(host.get("connection_methods") or []):
        checked = check_method(host, method)
        results.append(
            {
                "method_key": db.method_history_key(index, method),
                "status": checked["status"],
                "latency_ms": checked["latency_ms"],
                "detail": checked["detail"],
            }
        )
    return results


def _summary_from_method_results(host: dict, method_results: list[dict]) -> tuple[str, float | None, str]:
    checks = []
    methods = host.get("connection_methods") or []
    for method, result in zip(methods, method_results):
        checks.append(
            {
                "type": method.get("type"),
                "label": method.get("label"),
                "last_status": result["status"],
                "last_latency_ms": result["latency_ms"],
            }
        )
    return _summary_from_methods({"method_checks": checks})


def _run_check(host: dict) -> CheckResult:
    method_results = _method_results(host)
    summary_status, summary_latency, summary_detail = _summary_from_method_results(host, method_results)
    saved = db.save_check_result(
        host["id"],
        summary_status,
        summary_latency,
        summary_detail,
        method_results,
    )
    assert saved is not None
    return CheckResult(
        host_id=saved["id"],
        status=saved["last_status"],
        latency_ms=saved["last_latency_ms"],
        detail=saved["last_check_detail"] or summary_detail,
        checked_at=saved["last_checked_at"],
    )


@app.post("/api/hosts/{host_id}/check", response_model=CheckResult)
def check_one(host_id: int) -> CheckResult:
    host = db.get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return _run_check(host)


@app.post("/api/hosts/{host_id}/tcp-ping", response_model=CheckResult)
def tcp_ping_host(host_id: int, payload: TcpPingRequest | None = None) -> CheckResult:
    host = db.get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    target = (payload.target if payload else None) or host["ip_or_hostname"]
    result = tcp_ping(target)
    method_results = _method_results(host)
    summary_status, summary_latency, summary_detail = _summary_from_method_results(host, method_results)
    saved = db.save_check_result(
        host["id"],
        summary_status,
        summary_latency,
        summary_detail,
        method_results,
    )
    assert saved is not None
    return CheckResult(
        host_id=saved["id"],
        status=saved["last_status"],
        latency_ms=saved["last_latency_ms"],
        detail=saved["last_check_detail"] or result["detail"],
        checked_at=saved["last_checked_at"],
    )
