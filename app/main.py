"""FastAPI application for the homelab monitor."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import threading
import time
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import auth, db, helpdoc, unifi_icons, update
from app.checker import check_method, tcp_ping
from app.discover import CATEGORY_CATALOG, cidr_from_address_mask, discover_devices, local_ipv4_networks, parse_scan_networks
from app.schemas import (
    CatalogGroupUpdate,
    CatalogNameUpdate,
    CatalogOption,
    CatalogParentUpdate,
    CatalogReorder,
    CatalogResponse,
    CatalogWrite,
    AdminPasswordRequest,
    AuthResult,
    AuthStatus,
    ChangePasswordRequest,
    CreateUserRequest,
    ForgotPasswordRequest,
    ViewConfigRequest,
    HostReorder,
    CheckResult,
    LoginRequest,
    SetupRequest,
    UserRead,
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
from app.topology import build_topology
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
    helpdoc.refresh_help_documentation()
    poller = asyncio.create_task(poll_hosts())
    icon_poller = asyncio.create_task(asyncio.to_thread(unifi_icons.poll_icons, force=True))
    try:
        yield
    finally:
        poller.cancel()
        icon_poller.cancel()
        try:
            await poller
        except asyncio.CancelledError:
            pass
        try:
            await icon_poller
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Homelab Monitor",
    version=update.current_version(),
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


PUBLIC_API_PATHS = {
    "/api/health",
    "/api/auth/status",
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/forgot",
}
HOST_RE = re.compile(r"^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(:[0-9]{1,5})?$")
AUTH_RATE_WINDOW_SECONDS = 300
AUTH_RATE_MAX_ATTEMPTS = 10
_auth_rate_lock = threading.Lock()
_auth_rate_hits: dict[str, list[float]] = {}
_setup_lock = threading.Lock()


def _request_path(request: Request) -> str:
    return str(request.scope.get("path") or "")


def _request_is_secure(request: Request) -> bool:
    if request.scope.get("scheme") == "https":
        return True
    if (os.environ.get("HOMELAB_TRUST_PROXY") or "").strip().lower() not in {"1", "true", "yes", "on"}:
        return False
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
    return forwarded == "https"


def _same_origin(request: Request) -> bool:
    host = (request.headers.get("host") or "").strip()
    origin = (request.headers.get("origin") or "").strip()
    if origin:
        parsed = urlparse(origin)
        return parsed.scheme in {"http", "https"} and parsed.netloc == host
    referer = (request.headers.get("referer") or "").strip()
    if referer:
        parsed = urlparse(referer)
        return parsed.scheme in {"http", "https"} and parsed.netloc == host
    return True


def _client_key(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _enforce_auth_rate_limit(request: Request) -> None:
    now = time.time()
    key = _client_key(request)
    with _auth_rate_lock:
        hits = [stamp for stamp in _auth_rate_hits.get(key, []) if now - stamp < AUTH_RATE_WINDOW_SECONDS]
        if len(hits) >= AUTH_RATE_MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try again later.")
        hits.append(now)
        _auth_rate_hits[key] = hits


@app.middleware("http")
async def disable_ui_cache(request, call_next):
    response = await call_next(request)
    path = _request_path(request)
    if path in {"/", "/help"} or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    return response


@app.middleware("http")
async def require_login(request: Request, call_next):
    host = (request.headers.get("host") or "").strip()
    if host and not HOST_RE.fullmatch(host):
        return JSONResponse({"detail": "Invalid Host header"}, status_code=400)
    path = _request_path(request)
    if request.method not in {"GET", "HEAD", "OPTIONS"} and path.startswith("/api/") and not _same_origin(request):
        return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
    if path in {"/", "/help"} or path.startswith("/static/") or path in PUBLIC_API_PATHS:
        return await call_next(request)
    user = auth.user_from_request(request)
    if user is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Login required"}, status_code=401)
        return JSONResponse({"detail": "Login required"}, status_code=401)
    if user.get("role") == "view" and path.startswith("/api/") and not _view_role_allowed(request.method, path):
        return JSONResponse({"detail": "This account can only view the dashboard"}, status_code=403)
    request.state.user = user
    return await call_next(request)


VIEW_ROLE_ALLOWED = {
    ("GET", "/api/hosts"),
    ("POST", "/api/icons/poll"),
    ("GET", "/api/topology"),
    ("GET", "/api/meta"),
    ("GET", "/api/catalogs"),
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/logout"),
    ("PUT", "/api/auth/view"),
    ("GET", "/api/version"),
    ("GET", "/api/update"),
}


def _view_role_allowed(method: str, path: str) -> bool:
    if (method, path) in VIEW_ROLE_ALLOWED:
        return True
    if method == "GET" and re.fullmatch(r"/api/hosts/\d+/icon", path):
        return True
    if method == "GET" and re.fullmatch(r"/api/unifi-icons/[a-z0-9-]{1,64}", path):
        return True
    return False


def _require_admin(request: Request) -> dict:
    user = getattr(request.state, "user", None) or auth.user_from_request(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access is required")
    return user


def _auth_response(
    user: dict,
    token: str,
    recovery_code: str | None = None,
    request: Request | None = None,
) -> JSONResponse:
    payload = {
        "username": user["username"],
        "role": user.get("role") or "admin",
        "view_config": user.get("view_config") or {},
    }
    if recovery_code:
        payload["recovery_code"] = recovery_code
    response = JSONResponse(payload)
    auth.set_session_cookie(response, token, secure=bool(request and _request_is_secure(request)))
    return response


@app.get("/api/auth/status", response_model=AuthStatus)
def auth_status(request: Request) -> AuthStatus:
    user = auth.user_from_request(request)
    return AuthStatus(
        setup_required=db.user_count() == 0,
        authenticated=user is not None,
        username=None if user is None else user["username"],
        role=None if user is None else user.get("role") or "admin",
        view_config={} if user is None else user.get("view_config") or {},
    )


@app.post("/api/auth/setup", response_model=AuthResult)
def auth_setup(request: Request, payload: SetupRequest) -> JSONResponse:
    _enforce_auth_rate_limit(request)
    with _setup_lock:
        if db.user_count() > 0:
            raise HTTPException(status_code=409, detail="The first account is already created")
        try:
            user, recovery_code = auth.create_user(payload.username, payload.password, "admin")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _auth_response(user, auth.start_session(user["id"]), recovery_code, request)


@app.post("/api/auth/login", response_model=AuthResult)
def auth_login(request: Request, payload: LoginRequest) -> JSONResponse:
    _enforce_auth_rate_limit(request)
    if db.user_count() == 0:
        raise HTTPException(status_code=409, detail="Create the first account first")
    user = auth.authenticate(payload.username, payload.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Username or password is incorrect")
    return _auth_response(user, auth.start_session(user["id"]), request=request)


@app.post("/api/auth/forgot", response_model=AuthResult)
def auth_forgot(request: Request, payload: ForgotPasswordRequest) -> JSONResponse:
    _enforce_auth_rate_limit(request)
    try:
        user, recovery_code = auth.reset_password(
            payload.username,
            payload.recovery_code,
            payload.new_password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _auth_response(user, auth.start_session(user["id"]), recovery_code, request)


@app.post("/api/auth/logout")
def auth_logout(request: Request) -> JSONResponse:
    auth.end_session(request)
    response = JSONResponse({"ok": True})
    auth.clear_session_cookie(response)
    return response


@app.get("/api/auth/me", response_model=UserRead)
def auth_me(request: Request) -> dict:
    user = getattr(request.state, "user", None) or auth.user_from_request(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")
    return user


@app.post("/api/auth/password")
def auth_change_password(request: Request, payload: ChangePasswordRequest) -> JSONResponse:
    user = getattr(request.state, "user", None) or auth.user_from_request(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")
    if not payload.current_password:
        raise HTTPException(status_code=400, detail="Current password is required")
    _enforce_auth_rate_limit(request)
    try:
        auth.change_password(user["id"], payload.current_password, payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    token = auth.start_session(user["id"])
    refreshed = db.public_user(user["id"]) or user
    return _auth_response(refreshed, token, request=request)


@app.put("/api/auth/view", response_model=UserRead)
def save_view_config(request: Request, payload: ViewConfigRequest) -> dict:
    user = getattr(request.state, "user", None) or auth.user_from_request(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")
    encoded = json.dumps(payload.view_config)
    if len(encoded) > 100000:
        raise HTTPException(status_code=400, detail="Saved view is too large")
    saved = db.save_user_view_config(user["id"], payload.view_config)
    if saved is None:
        raise HTTPException(status_code=404, detail="User not found")
    return saved


@app.get("/api/users", response_model=list[UserRead])
def list_users(request: Request) -> list[dict]:
    _require_admin(request)
    return db.list_users()


@app.post("/api/users", response_model=AuthResult, status_code=201)
def create_user(request: Request, payload: CreateUserRequest) -> dict:
    _require_admin(request)
    try:
        user, recovery_code = auth.create_user(payload.username, payload.password, payload.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "username": user["username"],
        "role": user["role"],
        "recovery_code": recovery_code,
        "view_config": user.get("view_config") or {},
    }


@app.put("/api/users/{user_id}/password")
def admin_set_password(user_id: int, request: Request, payload: AdminPasswordRequest) -> JSONResponse:
    admin = _require_admin(request)
    _enforce_auth_rate_limit(request)
    try:
        auth.set_password(user_id, payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    saved = db.public_user(user_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="User not found")
    if admin["id"] == user_id:
        return _auth_response(saved, auth.start_session(saved["id"]), request=request)
    return JSONResponse(saved)


@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, request: Request) -> dict[str, bool]:
    admin = _require_admin(request)
    try:
        auth.delete_user(user_id, admin["id"])
    except ValueError as exc:
        status_code = 404 if str(exc) == "User not found" else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"ok": True}


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/help")
def help_page() -> HTMLResponse:
    return HTMLResponse(helpdoc.current_help_html(), headers={"Cache-Control": "no-store, max-age=0"})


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


@app.get("/api/version")
def version() -> dict[str, str]:
    return {"version": update.current_version()}


@app.get("/api/update")
def update_status() -> dict:
    return update.check_for_update()


@app.post("/api/update")
def apply_available_update(request: Request) -> dict:
    _require_admin(request)
    try:
        result = update.apply_update()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="The update could not be downloaded or installed.") from exc
    if shutil_which_systemctl():
        subprocess.Popen(["bash", "-lc", "sleep 1; systemctl restart homelab-monitor.service"])
        result["restarting"] = True
    return result


def shutil_which_systemctl() -> bool:
    from shutil import which

    return which("systemctl") is not None


@app.get("/api/meta", response_model=MetaResponse)
def meta() -> MetaResponse:
    hosts = db.list_hosts()
    catalogs = db.list_catalogs()
    tags = sorted({tag for host in hosts for tag in host["tags"]}, key=str.lower)
    return MetaResponse(
        locations=db.catalog_location_paths(),
        device_types=[item["name"] for item in catalogs["device_types"]],
        tags=tags,
        connection_types=CONNECTION_TYPES,
    )


def _validate_host_catalogs(payload: HostWrite) -> None:
    if not payload.location:
        raise HTTPException(status_code=400, detail="Select a location from Config first")
    try:
        location = db.resolve_location_ref(payload.location)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if location is None:
        raise HTTPException(
            status_code=400,
            detail=f"{payload.location} is not a configured location",
        )
    if not payload.device_type:
        raise HTTPException(status_code=400, detail="Select a device type from Config first")
    if payload.device_type not in db.catalog_names("device_type"):
        raise HTTPException(
            status_code=400,
            detail=f"{payload.device_type} is not a configured device type",
        )


@app.get("/api/catalogs", response_model=CatalogResponse)
def get_catalogs() -> dict:
    return db.list_catalogs()


@app.post("/api/catalogs/{catalog_key}", response_model=CatalogOption, status_code=201)
def create_catalog_option(catalog_key: str, payload: CatalogWrite, request: Request) -> dict:
    _require_admin(request)
    kind = CATALOG_KIND_MAP.get(catalog_key)
    if kind is None:
        raise HTTPException(status_code=404, detail="Unknown catalog")
    try:
        return db.add_catalog_option(kind, payload.name, payload.group, payload.parent_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/catalogs/{catalog_key}/reorder", response_model=list[CatalogOption])
def reorder_catalog_options(catalog_key: str, payload: CatalogReorder, request: Request) -> list[dict]:
    _require_admin(request)
    kind = CATALOG_KIND_MAP.get(catalog_key)
    if kind is None:
        raise HTTPException(status_code=404, detail="Unknown catalog")
    try:
        return db.reorder_catalog(kind, payload.ids, payload.group, payload.parent_id, payload.siblings_only)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/catalogs/locations/{option_id}", response_model=CatalogOption)
def update_location_parent(option_id: int, payload: CatalogParentUpdate, request: Request) -> dict:
    _require_admin(request)
    try:
        updated = None
        if payload.name is not None:
            updated = db.rename_location(option_id, payload.name)
        if "parent_id" in payload.model_fields_set:
            updated = db.update_location_parent(option_id, payload.parent_id)
        if payload.name is None and "parent_id" not in payload.model_fields_set:
            raise HTTPException(status_code=400, detail="Provide a location name or parent")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Option not found")
    return updated


@app.put("/api/catalogs/device-type-groups/{option_id}", response_model=CatalogOption)
def update_device_type_group_name(option_id: int, payload: CatalogNameUpdate, request: Request) -> dict:
    _require_admin(request)
    try:
        updated = db.rename_device_type_group(option_id, payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Option not found")
    return updated


@app.put("/api/catalogs/device-types/{option_id}", response_model=CatalogOption)
def update_device_type(option_id: int, payload: CatalogGroupUpdate, request: Request) -> dict:
    _require_admin(request)
    try:
        updated = None
        if payload.name is not None:
            updated = db.rename_device_type(option_id, payload.name)
        if payload.group is not None:
            updated = db.update_device_type_group(option_id, payload.group)
        if payload.name is None and payload.group is None:
            raise HTTPException(status_code=400, detail="Provide a device type name or group")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Option not found")
    return updated


@app.delete("/api/catalogs/{catalog_key}/{option_id}", status_code=204)
def delete_catalog_option(
    catalog_key: str,
    option_id: int,
    request: Request,
    reassign_to: str | None = Query(default=None, max_length=1000),
) -> Response:
    _require_admin(request)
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
    return unifi_icons.attach_host_icons(db.list_hosts())


@app.post("/api/icons/poll")
def poll_unifi_icons() -> dict[str, object]:
    changed = unifi_icons.poll_icons(force=True)
    return {"status": "ok", "changed": changed}


@app.get("/api/topology")
def topology() -> dict:
    return build_topology()


@app.post("/api/hosts", response_model=HostRead, status_code=201)
def create_host(payload: HostWrite, request: Request) -> dict:
    _require_admin(request)
    _validate_host_catalogs(payload)
    try:
        return db.create_host(host_to_write_dict(payload))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
def get_discovery_vendors(request: Request) -> list[dict]:
    _require_admin(request)
    return vendor_catalog()


@app.get("/api/discovery/networks")
def get_discovery_networks(request: Request) -> dict:
    _require_admin(request)
    return {"networks": [str(network) for network in local_ipv4_networks()]}


@app.get("/api/discovery/dhcp-scopes")
def get_discovery_dhcp_scopes(request: Request) -> dict:
    _require_admin(request)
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
def get_integrations(request: Request) -> dict:
    _require_admin(request)
    return db.list_integrations()


@app.get("/api/integrations/categories")
def get_integration_categories(request: Request) -> list[dict]:
    _require_admin(request)
    return integration_categories()


@app.get("/api/integrations/{vendor_id}")
def get_integration(vendor_id: str, request: Request) -> dict:
    _require_admin(request)
    try:
        return db.public_vendor_settings(vendor_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/integrations/{vendor_id}")
def save_integration(vendor_id: str, payload: DiscoverySettingsWrite, request: Request) -> dict:
    _require_admin(request)
    try:
        db.save_discovery_settings(vendor_id, payload.fields)
        return db.list_integrations()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/integrations/{vendor_id}/test", response_model=ControllerTestResult)
def test_integration(vendor_id: str, request: Request) -> dict:
    _require_admin(request)
    if vendor_by_id(vendor_id) is None:
        raise HTTPException(status_code=400, detail="Select a supported integration first")
    settings = db.get_vendor_settings(vendor_id)
    try:
        return test_connection(vendor_id, settings)
    except VendorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/discovery/settings")
def get_discovery_settings(request: Request) -> dict:
    _require_admin(request)
    return db.public_discovery_settings()


@app.get("/api/discovery/keys")
def get_saved_api_keys(request: Request) -> dict:
    _require_admin(request)
    return {"keys": db.list_saved_api_keys()}


@app.put("/api/discovery/settings")
def save_discovery_settings(payload: DiscoverySettingsWrite, request: Request) -> dict:
    _require_admin(request)
    try:
        return db.save_discovery_settings(payload.vendor, payload.fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/discovery/test", response_model=ControllerTestResult)
def test_discovery_settings(request: Request) -> dict:
    _require_admin(request)
    vendor = db.get_discovery_vendor()
    if not vendor:
        raise HTTPException(status_code=400, detail="Select a hardware vendor first")
    settings = db.get_vendor_settings(vendor)
    try:
        return test_connection(vendor, settings)
    except VendorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/controller", response_model=ControllerSettingsRead)
def get_controller(request: Request) -> dict:
    _require_admin(request)
    return db.public_controller_settings()


@app.put("/api/controller", response_model=ControllerSettingsRead)
def save_controller(payload: ControllerSettingsWrite, request: Request) -> dict:
    _require_admin(request)
    return db.save_controller_settings(
        url=payload.url,
        username=payload.username,
        site=payload.site,
        api_key=payload.api_key,
        password=payload.password,
    )


@app.post("/api/controller/test", response_model=ControllerTestResult)
def test_controller(request: Request) -> dict:
    _require_admin(request)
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
def discover_hosts(payload: DiscoverRequest, request: Request) -> dict:
    _require_admin(request)
    try:
        location = db.resolve_location_ref(payload.location)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if location is None:
        raise HTTPException(
            status_code=400,
            detail=f"{payload.location} is not a configured location",
        )
    _ensure_discover_catalogs(payload.device_types)
    existing = {host["ip_or_hostname"] for host in db.list_hosts()}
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
        in_inventory = address in existing
        if in_inventory:
            skipped.append(address)
            continue
        listed.append(
            {
                "name": device["name"],
                "ip_or_hostname": address,
                "location": location["path"],
                "device_type": type_name,
                "model": device.get("model") or "",
                "source_node": device.get("node") or "",
                "source_id": device.get("source_id") or "",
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
                "in_inventory": False,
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
def import_discovered_hosts(payload: DiscoverImportRequest, request: Request) -> dict:
    _require_admin(request)
    existing = {host["ip_or_hostname"] for host in db.list_hosts()}
    added = []
    skipped = []
    for device in payload.devices:
        try:
            resolved_location = db.resolve_location_ref(device.location)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if resolved_location is None:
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
                "location": resolved_location["path"],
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
def check_all(request: Request) -> list[CheckResult]:
    _require_admin(request)
    hosts = db.list_hosts()
    if not hosts:
        return []
    workers = min(CHECK_ALL_WORKERS, len(hosts))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_run_check, hosts))


@app.put("/api/hosts/reorder", response_model=list[HostRead])
def reorder_hosts(payload: HostReorder, request: Request) -> list[dict]:
    _require_admin(request)
    try:
        return db.reorder_hosts(payload.ids, payload.location)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/hosts/{host_id}/icon")
def get_host_icon(host_id: int) -> FileResponse:
    host = db.get_host(host_id)
    path = unifi_icons.icon_file(host_id)
    if host is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Icon not found")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})


@app.get("/api/unifi-icons/{icon_key}")
def get_unifi_icon(icon_key: str) -> FileResponse:
    path = unifi_icons.node_icon_file(icon_key)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Icon not found")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})


@app.get("/api/hosts/{host_id}", response_model=HostRead)
def get_host(host_id: int) -> dict:
    host = db.get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return unifi_icons.attach_host_icons([host])[0]


@app.put("/api/hosts/{host_id}", response_model=HostRead)
def update_host(host_id: int, payload: HostWrite, request: Request) -> dict:
    _require_admin(request)
    _validate_host_catalogs(payload)
    try:
        host = db.update_host(host_id, host_to_write_dict(payload))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return host


@app.delete("/api/hosts/{host_id}", status_code=204)
def delete_host(host_id: int, request: Request) -> Response:
    _require_admin(request)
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
def check_one(host_id: int, request: Request) -> CheckResult:
    _require_admin(request)
    host = db.get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return _run_check(host)


@app.post("/api/hosts/{host_id}/tcp-ping", response_model=CheckResult)
def tcp_ping_host(host_id: int, request: Request, payload: TcpPingRequest | None = None) -> CheckResult:
    _require_admin(request)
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
