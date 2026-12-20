"""FastAPI application for the homelab monitor."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.checker import check_host, check_method, tcp_ping
from app.schemas import (
    CatalogGroupUpdate,
    CatalogOption,
    CatalogResponse,
    CatalogWrite,
    CheckResult,
    HostRead,
    HostWrite,
    MetaResponse,
    TcpPingRequest,
    host_to_write_dict,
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


def _host_due_for_poll(host: dict, now: datetime) -> bool:
    interval = int(host.get("poll_interval_seconds") or 60)
    last_checked = _parse_checked_at(host.get("last_checked_at"))
    if last_checked is None:
        return True
    return (now - last_checked).total_seconds() >= interval


async def poll_hosts() -> None:
    in_flight: set[int] = set()
    while True:
        now = datetime.now(timezone.utc)
        due = [
            host
            for host in db.list_hosts()
            if host["id"] not in in_flight and _host_due_for_poll(host, now)
        ]
        for host in due:
            in_flight.add(host["id"])

            async def run_one(current: dict = host) -> None:
                try:
                    await asyncio.to_thread(_run_check, current)
                finally:
                    in_flight.discard(current["id"])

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
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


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


@app.post("/api/hosts/check", response_model=list[CheckResult])
def check_all() -> list[CheckResult]:
    hosts = db.list_hosts()
    if not hosts:
        return []
    workers = min(CHECK_ALL_WORKERS, len(hosts))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_run_check, hosts))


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


def _run_check(host: dict) -> CheckResult:
    result = check_host(host)
    saved = db.save_check_result(
        host["id"],
        result["status"],
        result["latency_ms"],
        result["detail"],
        _method_results(host),
    )
    assert saved is not None
    return CheckResult(
        host_id=saved["id"],
        status=saved["last_status"],
        latency_ms=saved["last_latency_ms"],
        detail=saved["last_check_detail"] or result["detail"],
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
    saved = db.save_check_result(
        host["id"],
        result["status"],
        result["latency_ms"],
        result["detail"],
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
