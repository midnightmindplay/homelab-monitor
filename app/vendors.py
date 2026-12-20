"""Vendor catalog and controller API clients used for device discovery."""

from __future__ import annotations

import base64
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from app.unifi import UnifiError, client_from_settings

REQUEST_TIMEOUT_SECONDS = 15

VENDORS: list[dict[str, Any]] = [
    {
        "id": "aruba",
        "name": "Aruba Central",
        "docs_url": "https://developer.arubanetworks.com/new-central/docs/getting-started-with-rest-apis",
        "hint": "Use the Central API Gateway base URL, Customer ID, and a Client ID / Client Secret from HPE GreenLake or Central API Gateway.",
        "fields": [
            {"key": "url", "label": "API base URL", "placeholder": "https://apigw-uswest4.central.arubanetworks.com", "full": True, "required": True},
            {"key": "customer_id", "label": "Customer ID", "placeholder": "Customer ID from the Central profile menu", "full": True},
            {"key": "client_id", "label": "Client ID", "required": True},
            {"key": "client_secret", "label": "Client secret", "type": "password", "secret": True, "required": True},
        ],
    },
    {
        "id": "cambium",
        "name": "Cambium cnMaestro",
        "docs_url": "https://docs.cloud.cambiumnetworks.com/api/5.2.0/index.html",
        "hint": "Create an API client in cnMaestro and enter the controller or cloud URL with the Client ID and Client Secret.",
        "fields": [
            {"key": "url", "label": "Controller URL", "placeholder": "https://cloud.cambiumnetworks.com", "full": True, "required": True},
            {"key": "client_id", "label": "Client ID", "required": True},
            {"key": "client_secret", "label": "Client secret", "type": "password", "secret": True, "required": True},
        ],
    },
    {
        "id": "catalyst",
        "name": "Cisco Catalyst Center",
        "docs_url": "https://developer.cisco.com/docs/catalyst-center/getting-started/",
        "hint": "Enter the Catalyst Center URL and a local API username and password.",
        "fields": [
            {"key": "url", "label": "Controller URL", "placeholder": "https://dnac.example.local", "full": True, "required": True},
            {"key": "username", "label": "Username", "required": True},
            {"key": "password", "label": "Password", "type": "password", "secret": True, "required": True},
        ],
    },
    {
        "id": "meraki",
        "name": "Cisco Meraki",
        "docs_url": "https://developer.cisco.com/meraki/api-v1/getting-started/",
        "hint": "Create a Dashboard API key. Organization ID is optional when the key can see only one organization.",
        "fields": [
            {"key": "url", "label": "API base URL", "placeholder": "https://api.meraki.com/api/v1", "full": True, "required": True},
            {"key": "api_key", "label": "API key", "type": "password", "secret": True, "full": True, "required": True},
            {"key": "org_id", "label": "Organization ID", "placeholder": "Optional"},
            {"key": "network_id", "label": "Network ID", "placeholder": "Optional"},
        ],
    },
    {
        "id": "extreme",
        "name": "ExtremeCloud IQ",
        "docs_url": "https://developer.extremecloudiq.com/documentation/",
        "hint": "Use an ExtremeCloud IQ username and password, or paste an API token.",
        "fields": [
            {"key": "url", "label": "API base URL", "placeholder": "https://api.extremecloudiq.com", "full": True, "required": True},
            {"key": "username", "label": "Username"},
            {"key": "password", "label": "Password", "type": "password", "secret": True},
            {"key": "api_key", "label": "API token", "type": "password", "secret": True, "full": True},
        ],
    },
    {
        "id": "fortinet",
        "name": "Fortinet",
        "docs_url": "https://docs.fortinet.com/document/fortigate/8.0.3/administration-guide/940602/using-apis",
        "hint": "Enter the FortiGate or FortiManager URL and a REST API token.",
        "fields": [
            {"key": "url", "label": "Controller URL", "placeholder": "https://192.168.1.99", "full": True, "required": True},
            {"key": "api_key", "label": "API token", "type": "password", "secret": True, "full": True, "required": True},
            {"key": "vdom", "label": "VDOM", "placeholder": "Optional, default root"},
        ],
    },
    {
        "id": "mist",
        "name": "Juniper Mist",
        "docs_url": "https://www.juniper.net/documentation/us/en/software/mist/automation-integration/topics/task/create-token-for-rest-api.html",
        "hint": "Create an API token and use the regional API host plus the organization ID from the Mist portal URL.",
        "fields": [
            {"key": "url", "label": "API base URL", "placeholder": "https://api.mist.com", "full": True, "required": True},
            {"key": "api_key", "label": "API token", "type": "password", "secret": True, "full": True, "required": True},
            {"key": "org_id", "label": "Organization ID", "required": True},
            {"key": "site_id", "label": "Site ID", "placeholder": "Optional"},
        ],
    },
    {
        "id": "mikrotik",
        "name": "MikroTik",
        "docs_url": "https://manual.mikrotik.com/docs/developer-guides/rest-api/",
        "hint": "Enable the RouterOS REST API and enter the router URL with a read-only username and password.",
        "fields": [
            {"key": "url", "label": "Router URL", "placeholder": "https://192.168.88.1", "full": True, "required": True},
            {"key": "username", "label": "Username", "required": True},
            {"key": "password", "label": "Password", "type": "password", "secret": True, "required": True},
        ],
    },
    {
        "id": "ruckus",
        "name": "Ruckus",
        "docs_url": "https://docs.ruckuswireless.com/smartzone/7.1.1/sz144-public-api-reference-guide-711.html",
        "hint": "Enter the SmartZone controller URL and a controller username and password.",
        "fields": [
            {"key": "url", "label": "Controller URL", "placeholder": "https://192.168.1.10:8443", "full": True, "required": True},
            {"key": "username", "label": "Username", "required": True},
            {"key": "password", "label": "Password", "type": "password", "secret": True, "required": True},
        ],
    },
    {
        "id": "omada",
        "name": "TP-Link Omada",
        "docs_url": "https://support.omadanetworks.com/en/document/139218/",
        "hint": "Create an Open API client in Global View and enter the controller URL, Omada ID, Client ID, and Client Secret.",
        "fields": [
            {"key": "url", "label": "Controller URL", "placeholder": "https://192.168.1.20:8043", "full": True, "required": True},
            {"key": "omadac_id", "label": "Omada ID", "required": True},
            {"key": "client_id", "label": "Client ID", "required": True},
            {"key": "client_secret", "label": "Client secret", "type": "password", "secret": True, "required": True},
            {"key": "site", "label": "Site", "placeholder": "Leave blank for the first site", "full": True},
        ],
    },
    {
        "id": "ubiquiti",
        "name": "Ubiquiti UniFi",
        "docs_url": "https://help.ui.com/hc/en-us/articles/30076656117655-Getting-Started-with-the-Official-UniFi-API",
        "hint": "Create an API key in UniFi Network under Settings → Control Plane → Integrations, or use a local admin username and password.",
        "fields": [
            {"key": "url", "label": "Controller URL", "placeholder": "https://192.168.1.1", "full": True, "required": True},
            {"key": "api_key", "label": "API key", "type": "password", "secret": True, "full": True},
            {"key": "username", "label": "Local username"},
            {"key": "password", "label": "Local password", "type": "password", "secret": True},
            {"key": "site", "label": "Site", "placeholder": "Leave blank for the first site", "full": True},
        ],
    },
]


class VendorError(RuntimeError):
    pass


def vendor_by_id(vendor_id: str) -> dict[str, Any] | None:
    return next((item for item in VENDORS if item["id"] == vendor_id), None)


def vendor_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "hint": item["hint"],
            "docs_url": item["docs_url"],
            "fields": item["fields"],
        }
        for item in sorted(VENDORS, key=lambda entry: entry["name"].lower())
    ]


def secret_keys(vendor_id: str) -> set[str]:
    vendor = vendor_by_id(vendor_id) or {}
    return {field["key"] for field in vendor.get("fields", []) if field.get("secret")}


def default_fields(vendor_id: str) -> dict[str, str]:
    defaults = {
        "aruba": {"url": "https://apigw-uswest4.central.arubanetworks.com"},
        "cambium": {"url": "https://cloud.cambiumnetworks.com"},
        "meraki": {"url": "https://api.meraki.com/api/v1"},
        "extreme": {"url": "https://api.extremecloudiq.com"},
        "mist": {"url": "https://api.mist.com"},
        "ubiquiti": {"url": "https://192.168.1.1"},
        "fortinet": {"vdom": "root"},
    }
    return dict(defaults.get(vendor_id, {}))


def _ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _normalize_url(url: str, fallback: str = "") -> str:
    value = (url or "").strip().rstrip("/")
    if not value:
        value = fallback.rstrip("/")
    if value and not value.startswith(("https://", "http://")):
        value = f"https://{value}"
    return value


def _request(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
) -> Any:
    request_headers = {"Accept": "application/json", **(headers or {})}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        request_headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
        data = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS, context=_ssl_context()) as response:
            raw = response.read().decode()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise VendorError(f"Controller request failed with HTTP {exc.code}: {detail[:240]}") from exc
    except urllib.error.URLError as exc:
        raise VendorError(f"Could not reach the controller at {url}") from exc
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VendorError("The controller returned a non-JSON response") from exc


def _text(*values: Any) -> str:
    return " ".join(str(value or "") for value in values).strip()


def classify_vendor_device(*values: Any) -> str:
    text = _text(*values).lower()
    if any(token in text for token in ("switch", "usw", "ms1", "ms2", "css", "icx")):
        return "switch"
    if any(token in text for token in ("access point", "access_point", "wireless", "wifi", "wlan", "uap", "mr", "ap")):
        return "access_point"
    if any(token in text for token in ("firewall", "gateway", "udm", "udr", "mx", "fortigate", "router", "srx")):
        return "firewall"
    if any(token in text for token in ("phone", "iphone", "android")):
        return "phone"
    if any(token in text for token in ("camera", "iot", "sensor")):
        return "iot"
    if any(token in text for token in ("server", "workstation", "desktop", "laptop", "computer")):
        return "computer"
    return "other"


def _device(name: str, address: str, category: str, model: str = "", source: str = "controller-device") -> dict[str, Any] | None:
    address = (address or "").strip()
    if not address:
        return None
    return {
        "name": (name or address).strip() or address,
        "ip_or_hostname": address,
        "category": category,
        "model": model or "",
        "source": source,
    }


def _require(settings: dict[str, str], *keys: str) -> None:
    missing = [key for key in keys if not str(settings.get(key) or "").strip()]
    if missing:
        raise VendorError("Fill in " + ", ".join(missing).replace("_", " ") + " first")


def _unifi_settings(settings: dict[str, str]) -> dict[str, str]:
    return {
        "url": settings.get("url") or "https://192.168.1.1",
        "api_key": settings.get("api_key") or "",
        "username": settings.get("username") or "",
        "password": settings.get("password") or "",
        "site": settings.get("site") or "",
    }


def list_inventory(vendor_id: str, settings: dict[str, str]) -> list[dict[str, Any]]:
    if vendor_id == "ubiquiti":
        client = client_from_settings(_unifi_settings(settings))
        if not client.configured():
            raise VendorError("Save a UniFi API key or local username and password first")
        try:
            return client.list_inventory()
        except UnifiError as exc:
            raise VendorError(str(exc)) from exc
    handlers = {
        "aruba": _aruba_inventory,
        "cambium": _cambium_inventory,
        "catalyst": _catalyst_inventory,
        "meraki": _meraki_inventory,
        "extreme": _extreme_inventory,
        "fortinet": _fortinet_inventory,
        "mist": _mist_inventory,
        "mikrotik": _mikrotik_inventory,
        "ruckus": _ruckus_inventory,
        "omada": _omada_inventory,
    }
    handler = handlers.get(vendor_id)
    if handler is None:
        raise VendorError("Select a hardware vendor first")
    return [item for item in handler(settings) if item]


def test_connection(vendor_id: str, settings: dict[str, str]) -> dict[str, Any]:
    inventory = list_inventory(vendor_id, settings)
    devices = [item for item in inventory if item.get("source") != "controller-client"]
    clients = [item for item in inventory if item.get("source") == "controller-client"]
    vendor = vendor_by_id(vendor_id) or {}
    return {
        "ok": True,
        "url": settings.get("url") or vendor.get("name") or vendor_id,
        "devices": len(devices),
        "clients": len(clients),
        "sample": [
            {
                "name": item["name"],
                "ip_or_hostname": item["ip_or_hostname"],
                "category": item["category"],
                "model": item.get("model") or "",
            }
            for item in inventory[:8]
        ],
    }


def _aruba_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "url", "client_id", "client_secret")
    base = _normalize_url(settings["url"])
    token = _request(
        "POST",
        f"{base}/oauth2/token",
        form={
            "grant_type": "client_credentials",
            "client_id": settings["client_id"],
            "client_secret": settings["client_secret"],
        },
    )
    access = token.get("access_token")
    if not access:
        raise VendorError("Aruba Central did not return an access token")
    headers = {"Authorization": f"Bearer {access}"}
    customer = urllib.parse.quote(settings.get("customer_id") or "")
    path = f"{base}/monitoring/v2/aps"
    if customer:
        path += f"?customer_id={customer}"
    payload = _request("GET", path, headers=headers)
    rows = payload.get("aps") or payload.get("devices") or payload.get("data") or []
    devices = []
    for item in rows:
        devices.append(
            _device(
                item.get("name") or item.get("hostname") or "",
                item.get("ip_address") or item.get("ip") or item.get("serial") or "",
                classify_vendor_device(item.get("type"), item.get("model"), "access point"),
                item.get("model") or "",
            )
        )
    return devices


def _cambium_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "url", "client_id", "client_secret")
    base = _normalize_url(settings["url"], "https://cloud.cambiumnetworks.com")
    token = _request(
        "POST",
        f"{base}/api/v2/access/token",
        form={
            "grant_type": "client_credentials",
            "client_id": settings["client_id"],
            "client_secret": settings["client_secret"],
        },
    )
    access = token.get("access_token")
    redirect = (token.get("redirect_uri") or base).rstrip("/")
    if not access:
        raise VendorError("cnMaestro did not return an access token")
    payload = _request("GET", f"{redirect}/api/v2/devices", headers={"Authorization": f"Bearer {access}"})
    rows = payload.get("data") or payload.get("devices") or payload if isinstance(payload, list) else []
    devices = []
    for item in rows:
        devices.append(
            _device(
                item.get("name") or item.get("hostname") or "",
                item.get("ip") or item.get("ip_wan") or item.get("mac") or "",
                classify_vendor_device(item.get("type"), item.get("product"), item.get("mode")),
                item.get("product") or item.get("hardware") or "",
            )
        )
    return devices


def _catalyst_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "url", "username", "password")
    base = _normalize_url(settings["url"])
    basic = base64.b64encode(f"{settings['username']}:{settings['password']}".encode()).decode()
    token = _request(
        "POST",
        f"{base}/dna/system/api/v1/auth/token",
        headers={"Authorization": f"Basic {basic}"},
    )
    access = token.get("Token") or token.get("token")
    if not access:
        raise VendorError("Catalyst Center did not return an auth token")
    payload = _request(
        "GET",
        f"{base}/dna/intent/api/v1/network-device",
        headers={"X-Auth-Token": access},
    )
    rows = payload.get("response") or []
    devices = []
    for item in rows:
        devices.append(
            _device(
                item.get("hostname") or item.get("name") or "",
                item.get("managementIpAddress") or item.get("hostname") or "",
                classify_vendor_device(item.get("family"), item.get("type"), item.get("role")),
                item.get("platformId") or item.get("type") or "",
            )
        )
    return devices


def _meraki_headers(settings: dict[str, str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings['api_key']}"}


def _meraki_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "api_key")
    base = _normalize_url(settings.get("url") or "", "https://api.meraki.com/api/v1")
    headers = _meraki_headers(settings)
    org_id = (settings.get("org_id") or "").strip()
    if not org_id:
        orgs = _request("GET", f"{base}/organizations", headers=headers)
        if not orgs:
            raise VendorError("The Meraki API key did not return any organizations")
        org_id = str(orgs[0]["id"])
    network_id = (settings.get("network_id") or "").strip()
    if network_id:
        rows = _request("GET", f"{base}/networks/{urllib.parse.quote(network_id)}/devices", headers=headers)
    else:
        rows = _request("GET", f"{base}/organizations/{urllib.parse.quote(org_id)}/devices", headers=headers)
    devices = []
    for item in rows or []:
        devices.append(
            _device(
                item.get("name") or item.get("mac") or "",
                item.get("lanIp") or item.get("wan1Ip") or item.get("ip") or "",
                classify_vendor_device(item.get("productType"), item.get("model"), item.get("name")),
                item.get("model") or "",
            )
        )
    return devices


def _extreme_token(settings: dict[str, str]) -> tuple[str, str]:
    base = _normalize_url(settings.get("url") or "", "https://api.extremecloudiq.com")
    if settings.get("api_key"):
        return base, settings["api_key"]
    _require(settings, "username", "password")
    payload = _request(
        "POST",
        f"{base}/login",
        {"username": settings["username"], "password": settings["password"]},
    )
    token = payload.get("access_token")
    if not token:
        raise VendorError("ExtremeCloud IQ did not return an access token")
    return base, token


def _extreme_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    base, token = _extreme_token(settings)
    payload = _request("GET", f"{base}/devices", headers={"Authorization": f"Bearer {token}"})
    rows = payload.get("data") or payload.get("devices") or (payload if isinstance(payload, list) else [])
    devices = []
    for item in rows:
        devices.append(
            _device(
                item.get("hostname") or item.get("name") or "",
                item.get("ip_address") or item.get("ip") or item.get("mac_address") or "",
                classify_vendor_device(item.get("device_function"), item.get("product_type"), item.get("make")),
                item.get("product_type") or item.get("model") or "",
            )
        )
    return devices


def _fortinet_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "url", "api_key")
    base = _normalize_url(settings["url"])
    vdom = urllib.parse.quote(settings.get("vdom") or "root")
    headers = {"Authorization": f"Bearer {settings['api_key']}"}
    status = _request("GET", f"{base}/api/v2/monitor/system/status?vdom={vdom}", headers=headers)
    result = status.get("results") or status
    devices = [
        _device(
            result.get("hostname") or "FortiGate",
            urllib.parse.urlparse(base).hostname or "",
            "firewall",
            result.get("model") or result.get("version") or "",
        )
    ]
    try:
        managed = _request("GET", f"{base}/api/v2/monitor/wifi/managed_ap?vdom={vdom}", headers=headers)
        for item in managed.get("results") or []:
            devices.append(
                _device(
                    item.get("name") or item.get("wtp_id") or "",
                    item.get("ip") or item.get("local_ipv4_addr") or "",
                    "access_point",
                    item.get("os_version") or "",
                )
            )
    except VendorError:
        pass
    try:
        switches = _request("GET", f"{base}/api/v2/monitor/switch-controller/managed-switch?vdom={vdom}", headers=headers)
        for item in switches.get("results") or []:
            devices.append(
                _device(
                    item.get("name") or item.get("switch-id") or "",
                    item.get("connecting_from") or item.get("ip") or "",
                    "switch",
                    item.get("os_version") or "",
                )
            )
    except VendorError:
        pass
    return devices


def _mist_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "api_key", "org_id")
    base = _normalize_url(settings.get("url") or "", "https://api.mist.com")
    headers = {"Authorization": f"Token {settings['api_key']}"}
    org_id = urllib.parse.quote(settings["org_id"])
    site_id = (settings.get("site_id") or "").strip()
    if site_id:
        rows = _request("GET", f"{base}/api/v1/sites/{urllib.parse.quote(site_id)}/devices", headers=headers)
    else:
        rows = _request("GET", f"{base}/api/v1/orgs/{org_id}/devices", headers=headers)
    devices = []
    for item in rows or []:
        devices.append(
            _device(
                item.get("name") or item.get("mac") or "",
                item.get("ip") or item.get("deviceprofile_name") or item.get("mac") or "",
                classify_vendor_device(item.get("type"), item.get("model"), item.get("name")),
                item.get("model") or "",
            )
        )
    return devices


def _mikrotik_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "url", "username", "password")
    base = _normalize_url(settings["url"])
    basic = base64.b64encode(f"{settings['username']}:{settings['password']}".encode()).decode()
    headers = {"Authorization": f"Basic {basic}"}
    identity = _request("GET", f"{base}/rest/system/identity", headers=headers)
    resource = _request("GET", f"{base}/rest/system/resource", headers=headers)
    devices = [
        _device(
            identity.get("name") or "MikroTik",
            urllib.parse.urlparse(base).hostname or "",
            "firewall",
            resource.get("board-name") or resource.get("platform") or "",
        )
    ]
    try:
        leases = _request("GET", f"{base}/rest/ip/dhcp-server/lease", headers=headers)
        for item in leases or []:
            devices.append(
                _device(
                    item.get("host-name") or item.get("comment") or item.get("address") or "",
                    item.get("address") or "",
                    classify_vendor_device(item.get("host-name"), item.get("comment")),
                    item.get("mac-address") or "",
                    "controller-client",
                )
            )
    except VendorError:
        pass
    return devices


def _ruckus_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "url", "username", "password")
    base = _normalize_url(settings["url"])
    ticket = _request(
        "POST",
        f"{base}/wsg/api/public/v9_0/serviceTicket",
        {"username": settings["username"], "password": settings["password"]},
    )
    service_ticket = ticket.get("serviceTicket")
    if not service_ticket:
        raise VendorError("Ruckus did not return a service ticket")
    payload = _request(
        "GET",
        f"{base}/wsg/api/public/v9_0/aps?serviceTicket={urllib.parse.quote(service_ticket)}",
    )
    rows = payload.get("list") or payload.get("aps") or []
    devices = []
    for item in rows:
        devices.append(
            _device(
                item.get("name") or item.get("deviceName") or "",
                item.get("ip") or item.get("deviceIp") or "",
                "access_point",
                item.get("model") or "",
            )
        )
    return devices


def _omada_inventory(settings: dict[str, str]) -> list[dict[str, Any]]:
    _require(settings, "url", "omadac_id", "client_id", "client_secret")
    base = _normalize_url(settings["url"])
    omadac_id = settings["omadac_id"]
    token = _request(
        "POST",
        f"{base}/openapi/authorize/token?grant_type=client_credentials",
        {
            "omadacId": omadac_id,
            "client_id": settings["client_id"],
            "client_secret": settings["client_secret"],
        },
    )
    result = token.get("result") or token
    access = result.get("accessToken") or result.get("access_token")
    if not access:
        raise VendorError("Omada did not return an access token")
    headers = {"Authorization": f"AccessToken={access}"}
    sites = _request("GET", f"{base}/openapi/v1/{urllib.parse.quote(omadac_id)}/sites?page=1&pageSize=100", headers=headers)
    site_rows = ((sites.get("result") or {}).get("data")) or sites.get("data") or []
    wanted = (settings.get("site") or "").strip().lower()
    site = None
    for item in site_rows:
        name = str(item.get("name") or item.get("siteName") or "")
        site_id = str(item.get("siteId") or item.get("id") or "")
        if not wanted or wanted in {name.lower(), site_id.lower()}:
            site = item
            break
    if site is None:
        raise VendorError("Omada did not return a matching site")
    site_id = site.get("siteId") or site.get("id")
    payload = _request(
        "GET",
        f"{base}/openapi/v1/{urllib.parse.quote(omadac_id)}/sites/{urllib.parse.quote(str(site_id))}/devices?page=1&pageSize=200",
        headers=headers,
    )
    rows = ((payload.get("result") or {}).get("data")) or payload.get("data") or []
    devices = []
    for item in rows:
        devices.append(
            _device(
                item.get("name") or item.get("mac") or "",
                item.get("ip") or item.get("ipAddress") or "",
                classify_vendor_device(item.get("type"), item.get("model"), item.get("name")),
                item.get("model") or item.get("showModel") or "",
            )
        )
    return devices
