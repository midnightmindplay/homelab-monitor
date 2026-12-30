"""Build a firewall → switch → AP/server/client map from UniFi and inventory."""

from __future__ import annotations

from typing import Any

from app import db, unifi_icons
from app.unifi import (
    CLASSIC_DEVICE_TYPES,
    UnifiError,
    _client_category,
    _console_lan_ip,
    _lan_address,
    client_from_settings,
)

DEVICE_IMAGES = {
    "udr7": "/static/devices/udr7.png",
    "udma67a": "/static/devices/udr7.png",
    "uswed37": "/static/devices/usw-flex-2-5g-8-poe.png",
    "usm25g8p": "/static/devices/usw-flex-2-5g-8-poe.png",
    "usw-flex-2.5g-8-poe": "/static/devices/usw-flex-2-5g-8-poe.png",
    "usw flex 2.5g 8 poe": "/static/devices/usw-flex-2-5g-8-poe.png",
    "u6m": "/static/devices/u6-mesh.png",
    "u6-mesh": "/static/devices/u6-mesh.png",
    "u6 mesh": "/static/devices/u6-mesh.png",
    "unas2": "/static/devices/unas-2.png",
    "unas-2": "/static/devices/unas-2.png",
    "unas 2": "/static/devices/unas-2.png",
    "uswda23": "/static/devices/ups-tower.png",
    "ups23": "/static/devices/ups-tower.png",
    "ups-tower-us": "/static/devices/ups-tower.png",
    "ups tower": "/static/devices/ups-tower.png",
    "umbbe633": "/static/devices/u5g.png",
    "u5g-us": "/static/devices/u5g.png",
    "u5g backup": "/static/devices/u5g.png",
}

SERVER_TYPES = {"server", "nas"}
SKIP_TYPES = {"workstations", "workstation", "computer", "printer", "phone", "iot node", "vm"}
CLIENT_DEVICE_TYPES = {
    "workstations": "Workstation",
    "workstation": "Workstation",
    "computer": "Computer",
    "printer": "Printer",
    "phone": "Phone",
    "iot node": "IoT node",
    "vm": "VM",
    "iot": "IoT node",
    "other": "Client",
}
ROLE_ORDER = {
    "firewall": 0,
    "isp": 1,
    "switch": 2,
    "access_point": 3,
    "server": 4,
    "ups": 5,
    "client": 6,
    "other": 7,
}
ROLE_DEVICE_TYPES = {
    "firewall": "Firewall",
    "switch": "Switch",
    "access_point": "Access Point",
    "server": "Server",
    "ups": "UPS",
    "isp": "ISP Circuit",
    "client": "Client",
    "other": "Other",
}


def build_topology() -> dict[str, Any]:
    hosts = db.list_hosts()
    hosts_by_ip = {_norm_ip(host.get("ip_or_hostname")): host for host in hosts if host.get("ip_or_hostname")}
    settings = db.get_controller_settings()
    client = client_from_settings(settings)
    devices: list[dict[str, Any]] = []
    clients: list[dict[str, Any]] = []
    error = ""
    if client.configured():
        try:
            devices, clients = client.list_classic_network()
        except UnifiError as exc:
            error = str(exc)
    else:
        error = "Save a UniFi API key or local username and password to map switch ports."

    console_lan_ip = _console_lan_ip(client.url)
    nodes: dict[str, dict[str, Any]] = {}
    mac_index: dict[str, str] = {}

    for item in devices:
        node = _node_from_unifi_device(item, console_lan_ip, hosts_by_ip)
        if not node:
            continue
        nodes[node["id"]] = node
        if node.get("mac"):
            mac_index[_norm_mac(node["mac"])] = node["id"]

    for host in hosts:
        if _include_inventory_host(host):
            ip = _norm_ip(host.get("ip_or_hostname"))
            existing = _find_node_by_ip(nodes, ip)
            if existing:
                _apply_host(existing, host)
                continue
            node = _node_from_host(host)
            nodes[node["id"]] = node
            continue
        if not _include_inventory_client(host):
            continue
        ip = _norm_ip(host.get("ip_or_hostname"))
        existing = _find_node_by_ip(nodes, ip)
        if existing:
            _apply_host(existing, host)
            continue
        node = _node_from_inventory_client(host)
        nodes[node["id"]] = node
        if node.get("mac"):
            mac_index[_norm_mac(node["mac"])] = node["id"]

    client_by_ip: dict[str, dict[str, Any]] = {}
    client_by_mac: dict[str, dict[str, Any]] = {}
    for item in clients:
        ip = _norm_ip(item.get("ip") or item.get("last_ip") or item.get("ip_or_hostname"))
        mac = _norm_mac(item.get("mac"))
        if ip:
            client_by_ip[ip] = item
        if mac:
            client_by_mac[mac] = item

    for item in clients:
        ip = _norm_ip(item.get("ip") or item.get("last_ip") or item.get("ip_or_hostname"))
        mac = _norm_mac(item.get("mac"))
        if not ip and not mac:
            continue
        existing = _find_node_by_ip(nodes, ip) or _find_node_by_mac(nodes, mac)
        if existing:
            continue
        node = _node_from_unifi_client(item)
        if not node:
            continue
        host = hosts_by_ip.get(ip)
        if host:
            _apply_host(node, host)
        nodes[node["id"]] = node
        if mac:
            mac_index[mac] = node["id"]

    for node in nodes.values():
        ip = _norm_ip(node.get("ip"))
        mac = _norm_mac(node.get("mac"))
        client_row = client_by_ip.get(ip) or client_by_mac.get(mac)
        if not client_row:
            continue
        _apply_client_connection(node, client_row, mac_index, nodes)

    for node in nodes.values():
        parent = nodes.get(node.get("parent_id") or "")
        if not parent:
            continue
        if not node.get("parent_name"):
            node["parent_name"] = parent.get("name") or ""
        if not node.get("port_name"):
            node["port_name"] = _port_name(parent, node.get("port"))
        if not node.get("link_speed"):
            node["link_speed"] = _port_speed(parent, node.get("port"))

    visible = [node for node in nodes.values() if _keep_node(node)]
    visible_ids = {node["id"] for node in visible}
    for node in visible:
        if node.get("parent_id") not in visible_ids:
            node["parent_id"] = None
            if node["role"] != "firewall":
                node["parent_name"] = node.get("parent_name") or ""

    visible.sort(key=lambda node: (ROLE_ORDER.get(node["role"], 9), str(node.get("name") or "").lower()))
    unifi_icons.attach_topology_icons(visible)
    return {
        "configured": client.configured(),
        "error": error,
        "nodes": visible,
    }


def _node_from_unifi_device(
    item: dict[str, Any],
    console_lan_ip: str | None,
    hosts_by_ip: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    ip = _lan_address(str(item.get("lan_ip") or item.get("ip") or "").strip(), console_lan_ip)
    mac = _norm_mac(item.get("mac"))
    if not mac and not ip:
        return None
    role = _unifi_role(item)
    model = str(item.get("shortname") or item.get("model") or "")
    uplink = item.get("uplink") if isinstance(item.get("uplink"), dict) else {}
    parent_mac = _norm_mac(uplink.get("uplink_mac"))
    node = {
        "id": f"mac:{mac}" if mac else f"ip:{ip}",
        "name": str(item.get("name") or ip or mac),
        "role": role,
        "model": model,
        "ip": ip,
        "mac": mac,
        "image": _image_for(model, str(item.get("model") or ""), str(item.get("name") or "")),
        "latency_ms": None,
        "status": "unknown",
        "location": "",
        "device_type": ROLE_DEVICE_TYPES.get(role, "Other"),
        "parent_id": f"mac:{parent_mac}" if parent_mac else None,
        "parent_name": str(uplink.get("uplink_device_name") or ""),
        "port": _port_number(uplink.get("uplink_remote_port")),
        "port_name": "",
        "link_speed": _speed_label(uplink.get("speed")),
        "ports": _ports_from_device(item),
        "source": "unifi",
        "connection": "",
        "is_wireless": False,
        "ssid": "",
    }
    if role == "firewall":
        wan_latency = uplink.get("latency")
        if wan_latency not in (None, ""):
            try:
                node["wan_latency_ms"] = float(wan_latency)
            except (TypeError, ValueError):
                pass
    host = hosts_by_ip.get(_norm_ip(ip))
    if host:
        _apply_host(node, host)
    return node


def _node_from_inventory_client(host: dict[str, Any]) -> dict[str, Any]:
    node = _node_from_host(host)
    node["role"] = "client"
    node["device_type"] = str(host.get("device_type") or ROLE_DEVICE_TYPES["client"])
    node["connection"] = "unknown"
    node["is_wireless"] = False
    node["ssid"] = ""
    node["source"] = "inventory"
    return node


def _node_from_unifi_client(item: dict[str, Any]) -> dict[str, Any] | None:
    ip = _norm_ip(item.get("ip") or item.get("last_ip") or item.get("ip_or_hostname"))
    mac = _norm_mac(item.get("mac"))
    if not ip and not mac:
        return None
    name = str(item.get("name") or item.get("hostname") or ip or mac)
    category = _client_category(
        name,
        str(item.get("os_name") or item.get("dev_family") or ""),
        str(item.get("dev_vendor") or item.get("oui") or ""),
    )
    connection = _client_connection(item)
    return {
        "id": f"mac:{mac}" if mac else f"ip:{ip}",
        "name": name,
        "role": "client",
        "model": str(item.get("dev_family") or item.get("os_name") or item.get("model") or ""),
        "ip": ip,
        "mac": mac,
        "image": _image_for(str(item.get("dev_family") or ""), name, category),
        "latency_ms": None,
        "status": "unknown",
        "location": "",
        "device_type": CLIENT_DEVICE_TYPES.get(category, "Client"),
        "parent_id": None,
        "parent_name": "",
        "port": None,
        "port_name": "",
        "link_speed": "",
        "ports": [],
        "source": "unifi-client",
        "connection": connection,
        "is_wireless": connection == "wireless",
        "ssid": str(item.get("essid") or "").strip(),
    }


def _node_from_host(host: dict[str, Any]) -> dict[str, Any]:
    ip = str(host.get("ip_or_hostname") or "")
    model = str(host.get("model") or "")
    node = {
        "id": f"host:{host.get('id')}",
        "name": str(host.get("name") or ip),
        "role": _host_role(host),
        "model": model,
        "ip": ip,
        "mac": "",
        "image": _image_for(model, str(host.get("name") or ""), str(host.get("device_type") or "")),
        "latency_ms": host.get("last_latency_ms"),
        "status": host.get("last_status") or "unknown",
        "location": str(host.get("location") or ""),
        "device_type": str(host.get("device_type") or ROLE_DEVICE_TYPES.get(_host_role(host), "Other")),
        "parent_id": None,
        "parent_name": "",
        "port": None,
        "port_name": "",
        "link_speed": "",
        "ports": [],
        "source": "inventory",
        "host_id": host.get("id"),
        "connection": "",
        "is_wireless": False,
        "ssid": "",
    }
    return node


def _apply_host(node: dict[str, Any], host: dict[str, Any]) -> None:
    node["host_id"] = host.get("id")
    node["latency_ms"] = host.get("last_latency_ms")
    node["status"] = host.get("last_status") or node.get("status") or "unknown"
    node["location"] = str(host.get("location") or node.get("location") or "")
    if host.get("device_type"):
        node["device_type"] = str(host.get("device_type"))
    if host.get("name"):
        node["inventory_name"] = host["name"]
    if not node.get("image") or node["image"].endswith("server.svg") or node["image"].endswith("nas.svg"):
        node["image"] = _image_for(
            str(host.get("model") or node.get("model") or ""),
            str(host.get("name") or node.get("name") or ""),
            str(host.get("device_type") or ""),
        )
    if _host_role(host) == "server" and node.get("role") in {"other", "server"}:
        node["role"] = "server"


def _include_inventory_host(host: dict[str, Any]) -> bool:
    device_type = str(host.get("device_type") or "").strip().lower()
    if device_type in SKIP_TYPES:
        return False
    if device_type in SERVER_TYPES:
        return True
    if device_type in {"firewall", "switch", "ap", "access point", "ups", "isp circuit"}:
        return True
    return False


def _include_inventory_client(host: dict[str, Any]) -> bool:
    device_type = str(host.get("device_type") or "").strip().lower()
    return device_type in SKIP_TYPES


def _keep_node(node: dict[str, Any]) -> bool:
    return node.get("role") in {"firewall", "switch", "access_point", "server", "ups", "isp", "client"}


def _client_connection(item: dict[str, Any]) -> str:
    if "is_wired" in item and item.get("is_wired") is not None:
        return "wired" if item.get("is_wired") else "wireless"
    client_type = str(item.get("type") or item.get("connectionType") or item.get("connection_type") or "").lower()
    if any(token in client_type for token in ("wireless", "wifi", "wlan")):
        return "wireless"
    if "wired" in client_type:
        return "wired"
    if item.get("essid") or item.get("ap_mac") or item.get("radio"):
        return "wireless"
    if item.get("sw_mac") or item.get("sw_port"):
        return "wired"
    return "unknown"


def _apply_client_connection(
    node: dict[str, Any],
    client_row: dict[str, Any],
    mac_index: dict[str, str],
    nodes: dict[str, dict[str, Any]],
) -> None:
    connection = _client_connection(client_row)
    is_client = node.get("role") == "client"
    if is_client:
        node["connection"] = connection
        node["is_wireless"] = connection == "wireless"
        ssid = str(client_row.get("essid") or "").strip()
        if ssid:
            node["ssid"] = ssid
    if node.get("parent_id"):
        return
    if is_client and connection == "wireless":
        parent_mac = _norm_mac(client_row.get("ap_mac")) or _norm_mac(client_row.get("sw_mac"))
    else:
        parent_mac = _norm_mac(client_row.get("sw_mac"))
    parent_id = mac_index.get(parent_mac)
    if not parent_id:
        return
    node["parent_id"] = parent_id
    if not (is_client and connection == "wireless"):
        node["port"] = _port_number(client_row.get("sw_port"))
    parent = nodes.get(parent_id) or {}
    node["parent_name"] = parent.get("name") or ""
    if is_client and connection == "wireless" and node.get("ssid"):
        node["port_name"] = node["ssid"]
    else:
        node["port_name"] = _port_name(parent, node.get("port"))
    if node.get("link_speed") in (None, ""):
        if is_client and connection == "wireless":
            node["link_speed"] = _speed_label(
                client_row.get("tx_rate") or client_row.get("rx_rate") or client_row.get("rate")
            )
        else:
            node["link_speed"] = _port_speed(parent, node.get("port"))


def _unifi_role(item: dict[str, Any]) -> str:
    classic_type = str(item.get("type") or "").lower()
    model = f"{item.get('model') or ''} {item.get('shortname') or ''} {item.get('name') or ''}".upper()
    if "UPS" in model:
        return "ups"
    if classic_type in {"umbb", "ulte"} or "U5G" in model or "LTE BACKUP" in model:
        return "isp"
    mapped = CLASSIC_DEVICE_TYPES.get(classic_type)
    if mapped:
        return mapped
    if model.startswith(("UDR", "UDM", "UGW", "UXG")):
        return "firewall"
    if model.startswith(("USW", "USL", "USF")):
        return "switch"
    if model.startswith(("UAP", "U6", "U7")):
        return "access_point"
    return "other"


def _host_role(host: dict[str, Any]) -> str:
    device_type = str(host.get("device_type") or "").strip().lower()
    if device_type in SERVER_TYPES:
        return "server"
    if device_type in {"ap", "access point"}:
        return "access_point"
    if device_type == "isp circuit":
        return "isp"
    if device_type in {"firewall", "switch", "ups"}:
        return device_type
    return "other"


def _image_for(*values: str) -> str:
    for value in values:
        key = str(value or "").strip().lower()
        if key in DEVICE_IMAGES:
            return DEVICE_IMAGES[key]
        compact = key.replace(" ", "").replace("_", "-")
        if compact in DEVICE_IMAGES:
            return DEVICE_IMAGES[compact]
        for token, path in DEVICE_IMAGES.items():
            if token and token in key:
                return path
    joined = " ".join(str(value or "") for value in values).lower()
    if "nas" in joined or "mycloud" in joined or "my cloud" in joined:
        return "/static/devices/nas.svg"
    return "/static/devices/server.svg"


def _ports_from_device(item: dict[str, Any]) -> list[dict[str, Any]]:
    ports = []
    for port in item.get("port_table") or []:
        if not isinstance(port, dict):
            continue
        ports.append(
            {
                "port": _port_number(port.get("port_idx")),
                "name": str(port.get("name") or ""),
                "up": bool(port.get("up")),
                "speed": _speed_label(port.get("speed")),
            }
        )
    return ports


def _port_name(parent: dict[str, Any], port: int | None) -> str:
    if port is None:
        return ""
    for item in parent.get("ports") or []:
        if item.get("port") == port:
            name = str(item.get("name") or "")
            if name and not name.lower().startswith("port "):
                return name
    return ""


def _port_speed(parent: dict[str, Any], port: int | None) -> str:
    if port is None:
        return ""
    for item in parent.get("ports") or []:
        if item.get("port") == port:
            return str(item.get("speed") or "")
    return ""


def _find_node_by_ip(nodes: dict[str, dict[str, Any]], ip: str) -> dict[str, Any] | None:
    if not ip:
        return None
    for node in nodes.values():
        if _norm_ip(node.get("ip")) == ip:
            return node
    return None


def _find_node_by_mac(nodes: dict[str, dict[str, Any]], mac: str) -> dict[str, Any] | None:
    if not mac:
        return None
    for node in nodes.values():
        if _norm_mac(node.get("mac")) == mac:
            return node
    return None


def _norm_ip(value: Any) -> str:
    return str(value or "").strip().lower()


def _norm_mac(value: Any) -> str:
    return str(value or "").strip().lower()


def _port_number(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _speed_label(value: Any) -> str:
    try:
        speed = int(value)
    except (TypeError, ValueError):
        return ""
    if speed <= 0:
        return ""
    if speed >= 1000:
        gbps = speed / 1000
        return f"{gbps:g}G"
    return f"{speed}M"
