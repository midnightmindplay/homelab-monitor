"""FastAPI application for the homelab monitor."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.checker import check_host, tcp_ping
from app.schemas import (
    CheckResult,
    HostRead,
    HostWrite,
    MetaResponse,
    TcpPingRequest,
    host_to_write_dict,
)

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

CONNECTION_TYPES = ["ssh", "https", "http", "proxmox", "rdp", "vnc", "smb", "ping", "other"]
CHECK_ALL_WORKERS = 8


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    yield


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
    locations = sorted({host["location"] for host in hosts if host["location"]}, key=str.lower)
    hardware_types = sorted(
        {host["hardware_type"] for host in hosts if host["hardware_type"]},
        key=str.lower,
    )
    tags = sorted({tag for host in hosts for tag in host["tags"]}, key=str.lower)
    return MetaResponse(
        locations=locations,
        hardware_types=hardware_types,
        tags=tags,
        connection_types=CONNECTION_TYPES,
    )


@app.get("/api/hosts", response_model=list[HostRead])
def list_hosts() -> list[dict]:
    return db.list_hosts()


@app.post("/api/hosts", response_model=HostRead, status_code=201)
def create_host(payload: HostWrite) -> dict:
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
    host = db.update_host(host_id, host_to_write_dict(payload))
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return host


@app.delete("/api/hosts/{host_id}", status_code=204)
def delete_host(host_id: int) -> Response:
    if not db.delete_host(host_id):
        raise HTTPException(status_code=404, detail="Host not found")
    return Response(status_code=204)


def _run_check(host: dict) -> CheckResult:
    result = check_host(host)
    saved = db.save_check_result(
        host["id"],
        result["status"],
        result["latency_ms"],
        result["detail"],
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
    saved = db.save_check_result(
        host["id"],
        result["status"],
        result["latency_ms"],
        result["detail"],
    )
    assert saved is not None
    return CheckResult(
        host_id=saved["id"],
        status=saved["last_status"],
        latency_ms=saved["last_latency_ms"],
        detail=saved["last_check_detail"] or result["detail"],
        checked_at=saved["last_checked_at"],
    )
