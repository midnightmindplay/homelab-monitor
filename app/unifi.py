"""Read adopted devices and clients from a local UniFi controller."""

from __future__ import annotations

import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from app.discover import classify_device, default_gateway, local_ipv4_addresses
from app.httpclient import read_limited, urlopen
from app.tls import require_http_url, ssl_context_for_url

DEFAULT_CONTROLLER_URL = "https://192.168.1.1"
REQUEST_TIMEOUT_SECONDS = 12
PAGE_LIMIT = 200

CLASSIC_DEVICE_TYPES = {
    "usw": "switch",
    "usl": "switch",
    "uap": "access_point",
    "udm": "firewall",
    "udr": "firewall",
    "ugw": "firewall",
    "uxg": "firewall",
    "ux": "firewall",
    "uck": "other",
    "ubb": "other",
}


class UnifiError(RuntimeError):
    pass


def _normalize_url(url: str) -> str:
    value = (url or "").strip().rstrip("/")
    if not value:
        value = DEFAULT_CONTROLLER_URL
    if not value.startswith(("https://", "http://")):
        value = f"https://{value}"
    try:
        return require_http_url(value)
    except ValueError as exc:
        raise UnifiError(str(exc)) from exc


class UnifiClient:
    def __init__(
        self,
        url: str,
        api_key: str = "",
        username: str = "",
        password: str = "",
        site: str = "",
    ) -> None:
        self.url = _normalize_url(url)
        self.api_key = (api_key or "").strip()
        self.username = (username or "").strip()
        self.password = password or ""
        self.site = (site or "").strip()
        self._cookie = ""
        self._csrf = ""
        self._logged_in = False

    def configured(self) -> bool:
        return bool(self.api_key or (self.username and self.password))

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request_headers = {"Accept": "application/json"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)
        request = urllib.request.Request(
            f"{self.url}{path}",
            data=body,
            headers=request_headers,
            method=method,
        )
        try:
            with urlopen(
                request,
                timeout=REQUEST_TIMEOUT_SECONDS,
                context=ssl_context_for_url(self.url),
            ) as response:
                raw = read_limited(response).decode("utf-8")
                cookie = response.headers.get("Set-Cookie")
                csrf = response.headers.get("X-Updated-Csrf-Token") or response.headers.get(
                    "X-Csrf-Token"
                )
        except urllib.error.HTTPError as exc:
            detail = read_limited(exc).decode("utf-8", errors="replace")
            raise UnifiError(_error_message(exc.code, detail)) from exc
        except urllib.error.URLError as exc:
            raise UnifiError(f"Could not reach the UniFi controller at {self.url}") from exc
        except ValueError as exc:
            raise UnifiError(str(exc)) from exc
        if cookie:
            self._cookie = cookie.split(";", 1)[0]
        if csrf:
            self._csrf = csrf
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise UnifiError("The UniFi controller returned a non-JSON response") from exc

    def _api_key_headers(self) -> dict[str, str]:
        return {"X-API-KEY": self.api_key}

    def _session_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self._cookie:
            headers["Cookie"] = self._cookie
        if self._csrf:
            headers["X-Csrf-Token"] = self._csrf
        return headers

    def login(self) -> None:
        if self._logged_in:
            return
        if not self.username or not self.password:
            raise UnifiError("Enter a UniFi local username and password, or an API key")
        self._request(
            "POST",
            "/api/auth/login",
            {"username": self.username, "password": self.password, "rememberMe": True},
        )
        self._logged_in = True

    def test_connection(self) -> dict[str, Any]:
        inventory = self.list_inventory()
        devices = [item for item in inventory if item.get("source") == "controller-device"]
        clients = [item for item in inventory if item.get("source") == "controller-client"]
        return {
            "ok": True,
            "url": self.url,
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

    def list_dhcp_scopes(self) -> list[dict[str, Any]]:
        if not self.configured():
            raise UnifiError("Save a UniFi API key or local username and password first")
        errors: list[str] = []
        if self.api_key:
            try:
                return self._dhcp_scopes_from_classic(self._api_key_headers(), self._classic_site_with_headers(self._api_key_headers()))
            except UnifiError as exc:
                errors.append(str(exc))
            try:
                return self._dhcp_scopes_from_integration()
            except UnifiError as exc:
                errors.append(str(exc))
            if not (self.username and self.password):
                raise UnifiError(errors[-1] if errors else "The UniFi controller did not return DHCP scopes")
        self.login()
        return self._dhcp_scopes_from_classic(self._session_headers(), self._classic_site())

    def list_inventory(self) -> list[dict[str, Any]]:
        if not self.configured():
            raise UnifiError("Save a UniFi API key or local username and password first")
        if self.api_key:
            try:
                return self._inventory_from_integration_api()
            except UnifiError:
                if not (self.username and self.password):
                    raise
        self.login()
        return self._inventory_from_classic_api()

    def list_classic_network(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if not self.configured():
            raise UnifiError("Save a UniFi API key or local username and password first")
        if self.api_key:
            try:
                headers = self._api_key_headers()
                site = self._classic_site_with_headers(headers)
                return (
                    self._classic_list_with_headers(f"/proxy/network/api/s/{site}/stat/device", headers),
                    self._classic_list_with_headers(f"/proxy/network/api/s/{site}/stat/sta", headers),
                )
            except UnifiError:
                if not (self.username and self.password):
                    raise
        self.login()
        site = self._classic_site()
        return (
            self._classic_list(f"/proxy/network/api/s/{site}/stat/device"),
            self._classic_list(f"/proxy/network/api/s/{site}/stat/sta"),
        )

    def _paged_integration(self, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        offset = 0
        while True:
            query = urllib.parse.urlencode({"offset": offset, "limit": PAGE_LIMIT})
            payload = self._request(
                "GET",
                f"{path}?{query}",
                headers=self._api_key_headers(),
            )
            page = payload.get("data") if isinstance(payload, dict) else payload
            if not isinstance(page, list):
                raise UnifiError("The UniFi controller returned an unexpected device list")
            items.extend(item for item in page if isinstance(item, dict))
            total = int(payload.get("totalCount") or len(items)) if isinstance(payload, dict) else len(items)
            offset += len(page)
            if not page or offset >= total:
                break
        return items

    def _integration_site_id(self) -> str:
        payload = self._request(
            "GET",
            "/proxy/network/integration/v1/sites",
            headers=self._api_key_headers(),
        )
        sites = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(sites, list) or not sites:
            raise UnifiError("The UniFi controller did not return any sites")
        if self.site:
            for site in sites:
                names = {
                    str(site.get("id") or ""),
                    str(site.get("name") or ""),
                    str(site.get("internalReference") or ""),
                }
                if self.site in names:
                    return str(site["id"])
        return str(sites[0]["id"])

    def _inventory_from_integration_api(self) -> list[dict[str, Any]]:
        site_id = self._integration_site_id()
        devices = self._paged_integration(f"/proxy/network/integration/v1/sites/{site_id}/devices")
        clients = self._paged_integration(f"/proxy/network/integration/v1/sites/{site_id}/clients")
        console_lan_ip = _console_lan_ip(self.url)
        return _merge_inventory(
            [_from_integration_device(item, console_lan_ip) for item in devices],
            [_from_integration_client(item) for item in clients],
        )

    def _classic_site_with_headers(self, headers: dict[str, str]) -> str:
        if self.site:
            return self.site
        payload = self._request(
            "GET",
            "/proxy/network/api/self/sites",
            headers=headers,
        )
        sites = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(sites, list) and sites:
            return str(sites[0].get("name") or "default")
        return "default"

    def _classic_site(self) -> str:
        if self.site:
            return self.site
        payload = self._request(
            "GET",
            "/proxy/network/api/self/sites",
            headers=self._session_headers(),
        )
        sites = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(sites, list) and sites:
            return str(sites[0].get("name") or "default")
        return "default"

    def _classic_list(self, path: str) -> list[dict[str, Any]]:
        return self._classic_list_with_headers(path, self._session_headers())

    def _classic_list_with_headers(self, path: str, headers: dict[str, str]) -> list[dict[str, Any]]:
        payload = self._request("GET", path, headers=headers)
        data = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(data, list):
            raise UnifiError("The UniFi controller returned an unexpected classic API response")
        return [item for item in data if isinstance(item, dict)]

    def _dhcp_scopes_from_classic(self, headers: dict[str, str], site: str) -> list[dict[str, Any]]:
        payload = self._request(
            "GET",
            f"/proxy/network/api/s/{site}/rest/networkconf",
            headers=headers,
        )
        rows = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise UnifiError("The UniFi controller returned an unexpected network list")
        scopes = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            if str(item.get("purpose") or "") == "wan":
                continue
            if item.get("dhcpd_enabled") is not True:
                continue
            subnet = str(item.get("ip_subnet") or "").strip()
            if not subnet:
                continue
            scopes.append(
                {
                    "name": str(item.get("name") or "LAN"),
                    "cidr": subnet,
                    "start": str(item.get("dhcpd_start") or ""),
                    "stop": str(item.get("dhcpd_stop") or ""),
                    "vlan": item.get("vlan"),
                }
            )
        return scopes

    def _dhcp_scopes_from_integration(self) -> list[dict[str, Any]]:
        site_id = self._integration_site_id()
        scopes = []
        for item in self._paged_integration(f"/proxy/network/integration/v1/sites/{site_id}/networks"):
            network_id = str(item.get("id") or "")
            if not network_id:
                continue
            detail = self._request(
                "GET",
                f"/proxy/network/integration/v1/sites/{site_id}/networks/{network_id}",
                headers=self._api_key_headers(),
            )
            ipv4 = detail.get("ipv4Configuration") if isinstance(detail, dict) else {}
            dhcp = (ipv4 or {}).get("dhcpConfiguration") or {}
            if str(dhcp.get("mode") or "").upper() != "SERVER":
                continue
            host = str((ipv4 or {}).get("hostIpAddress") or "")
            prefix = (ipv4 or {}).get("prefixLength")
            if not host or prefix in (None, ""):
                continue
            address_range = dhcp.get("ipAddressRange") or {}
            scopes.append(
                {
                    "name": str(detail.get("name") or item.get("name") or "LAN"),
                    "cidr": f"{host}/{prefix}",
                    "start": str(address_range.get("start") or ""),
                    "stop": str(address_range.get("stop") or ""),
                    "vlan": detail.get("vlanId"),
                }
            )
        return scopes

    def _inventory_from_classic_api(self) -> list[dict[str, Any]]:
        site = self._classic_site()
        devices = self._classic_list(f"/proxy/network/api/s/{site}/stat/device")
        clients = self._classic_list(f"/proxy/network/api/s/{site}/stat/sta")
        console_lan_ip = _console_lan_ip(self.url)
        return _merge_inventory(
            [_from_classic_device(item, console_lan_ip) for item in devices],
            [_from_classic_client(item) for item in clients],
        )


def _error_message(status: int, detail: str) -> str:
    try:
        payload = json.loads(detail)
    except json.JSONDecodeError:
        payload = {}
    message = ""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "")
        message = message or str(payload.get("message") or "")
    if status in {401, 403}:
        return "The UniFi controller rejected the API key or login"
    return message or f"UniFi controller request failed with HTTP {status}"


def _feature_category(features: Any) -> str | None:
    names: set[str] = set()
    if isinstance(features, list):
        names = {str(item) for item in features}
    elif isinstance(features, dict):
        names = {str(key) for key, value in features.items() if value is not None}
    if "gateway" in names:
        return "firewall"
    if "switching" in names:
        return "switch"
    if "accessPoint" in names:
        return "access_point"
    return None


def _model_category(model: str) -> str | None:
    value = (model or "").upper()
    if value.startswith(("UDR", "UDM", "UGW", "UXG", "UX")):
        return "firewall"
    if value.startswith(("USW", "USL", "USF", "USC")):
        return "switch"
    if value.startswith(("UAP", "U6", "U7", "UAL", "UAP")):
        return "access_point"
    return None


def _address(value: Any) -> str:
    return str(value or "").strip()


def _is_private_ip(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).is_private
    except ValueError:
        return False


def _console_lan_ip(controller_url: str) -> str | None:
    host = urllib.parse.urlparse(controller_url).hostname or ""
    if host and _is_private_ip(host):
        return host
    return default_gateway()


def _lan_address(address: str, console_lan_ip: str | None) -> str:
    if address and _is_private_ip(address):
        return address
    if console_lan_ip:
        return console_lan_ip
    return ""


MAC_SUFFIX = re.compile(r"\s+[0-9a-f]{2}:[0-9a-f]{2}$", re.IGNORECASE)


def _controller_name(value: Any, fallback: str) -> str:
    name = MAC_SUFFIX.sub("", str(value or "").strip()).strip()
    return name or fallback


def _from_integration_device(
    item: dict[str, Any],
    console_lan_ip: str | None = None,
) -> dict[str, Any] | None:
    address = _lan_address(_address(item.get("ipAddress")), console_lan_ip)
    if not address:
        return None
    model = str(item.get("model") or "")
    category = _model_category(model) or _feature_category(item.get("features")) or "other"
    return {
        "ip_or_hostname": address,
        "name": _controller_name(item.get("name"), address),
        "model": model,
        "mac": str(item.get("macAddress") or ""),
        "category": category,
        "source": "controller-device",
    }


def _from_classic_device(
    item: dict[str, Any],
    console_lan_ip: str | None = None,
) -> dict[str, Any] | None:
    address = _lan_address(
        _address(item.get("lan_ip") or item.get("ip")),
        console_lan_ip,
    )
    if not address:
        return None
    model = str(item.get("model") or "")
    classic_type = str(item.get("type") or "").lower()
    category = (
        CLASSIC_DEVICE_TYPES.get(classic_type)
        or _model_category(model)
        or "other"
    )
    return {
        "ip_or_hostname": address,
        "name": _controller_name(item.get("name") or item.get("hostname"), address),
        "model": model,
        "mac": str(item.get("mac") or ""),
        "category": category,
        "source": "controller-device",
    }


def _client_category(name: str, os_name: str = "", vendor: str = "") -> str:
    haystack = f"{name} {os_name} {vendor}".lower()
    if any(token in haystack for token in ("iphone", "ipad", "android", "ios", "pixel", "galaxy")):
        return "phone"
    if any(token in haystack for token in ("windows", "macos", "mac os", "linux", "ubuntu")):
        return "computer"
    classified = classify_device("0.0.0.0", name or vendor)
    if classified != "other":
        return classified
    if any(token in haystack for token in ("nest", "ring", "sonos", "roku", "iot", "camera")):
        return "iot"
    return "other"


def _from_integration_client(item: dict[str, Any]) -> dict[str, Any] | None:
    address = _address(item.get("ipAddress"))
    if not address:
        return None
    name = _controller_name(item.get("name"), address)
    return {
        "ip_or_hostname": address,
        "name": name,
        "model": "",
        "mac": str(item.get("macAddress") or ""),
        "category": _client_category(name),
        "source": "controller-client",
    }


def _from_classic_client(item: dict[str, Any]) -> dict[str, Any] | None:
    address = _address(item.get("ip") or item.get("last_ip"))
    if not address:
        return None
    name = _controller_name(item.get("name") or item.get("hostname"), address)
    return {
        "ip_or_hostname": address,
        "name": name,
        "model": str(item.get("dev_family") or item.get("os_name") or ""),
        "mac": str(item.get("mac") or ""),
        "category": _client_category(
            name,
            str(item.get("os_name") or ""),
            str(item.get("dev_vendor") or item.get("oui") or ""),
        ),
        "source": "controller-client",
    }


def _merge_inventory(
    devices: list[dict[str, Any] | None],
    clients: list[dict[str, Any] | None],
) -> list[dict[str, Any]]:
    local_addresses = local_ipv4_addresses()
    merged: dict[str, dict[str, Any]] = {}
    for item in devices:
        if not item:
            continue
        address = item["ip_or_hostname"]
        if address in local_addresses:
            continue
        merged[address] = item
    for item in clients:
        if not item:
            continue
        address = item["ip_or_hostname"]
        if address in local_addresses or address in merged:
            continue
        merged[address] = item
    return [merged[key] for key in sorted(merged)]


def client_from_settings(settings: dict[str, str]) -> UnifiClient:
    return UnifiClient(
        url=settings.get("url") or DEFAULT_CONTROLLER_URL,
        api_key=settings.get("api_key") or "",
        username=settings.get("username") or "",
        password=settings.get("password") or "",
        site=settings.get("site") or "",
    )
