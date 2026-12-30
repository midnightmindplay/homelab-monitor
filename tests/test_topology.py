"""Topology includes every client and marks wireless clients for the UI filter."""

from __future__ import annotations

import unittest
from unittest import mock

from app import topology


DEVICES = [
    {
        "type": "udm",
        "mac": "aa:aa:aa:aa:aa:01",
        "name": "Gateway",
        "model": "UDR7",
        "lan_ip": "192.168.1.1",
        "ip": "192.168.1.1",
    },
    {
        "type": "usw",
        "mac": "aa:aa:aa:aa:aa:02",
        "name": "Switch",
        "model": "USW",
        "lan_ip": "192.168.1.2",
        "ip": "192.168.1.2",
        "uplink": {"uplink_mac": "aa:aa:aa:aa:aa:01", "uplink_remote_port": 1, "speed": 1000},
        "port_table": [{"port_idx": 3, "name": "Desk", "up": True, "speed": 1000}],
    },
    {
        "type": "uap",
        "mac": "aa:aa:aa:aa:aa:03",
        "name": "Office AP",
        "model": "U6M",
        "lan_ip": "192.168.1.3",
        "ip": "192.168.1.3",
        "uplink": {"uplink_mac": "aa:aa:aa:aa:aa:02", "uplink_remote_port": 2, "speed": 1000},
    },
]

CLIENTS = [
    {
        "mac": "bb:bb:bb:bb:bb:01",
        "ip": "192.168.1.40",
        "name": "Wired PC",
        "hostname": "wired-pc",
        "is_wired": True,
        "sw_mac": "aa:aa:aa:aa:aa:02",
        "sw_port": 3,
        "os_name": "Windows",
    },
    {
        "mac": "bb:bb:bb:bb:bb:02",
        "ip": "192.168.1.41",
        "name": "Phone",
        "hostname": "iphone",
        "is_wired": False,
        "essid": "HomeWiFi",
        "ap_mac": "aa:aa:aa:aa:aa:03",
        "sw_mac": "aa:aa:aa:aa:aa:02",
        "os_name": "iOS",
    },
    {
        "mac": "bb:bb:bb:bb:bb:03",
        "ip": "192.168.1.50",
        "name": "NAS",
        "hostname": "nas",
        "is_wired": True,
        "sw_mac": "aa:aa:aa:aa:aa:02",
        "sw_port": 4,
    },
]


HOSTS = [
    {
        "id": 1,
        "name": "NAS",
        "ip_or_hostname": "192.168.1.50",
        "device_type": "NAS",
        "model": "",
        "location": "Rack",
        "last_status": "up",
        "last_latency_ms": 1.2,
    },
    {
        "id": 2,
        "name": "Office printer",
        "ip_or_hostname": "192.168.1.60",
        "device_type": "Printer",
        "model": "",
        "location": "Office",
        "last_status": "unknown",
        "last_latency_ms": None,
    },
]


class TopologyClientTests(unittest.TestCase):
    def _build(self, hosts=None, devices=None, clients=None, configured=True):
        fake_client = mock.Mock()
        fake_client.configured.return_value = configured
        fake_client.url = "https://192.168.1.1"
        fake_client.list_classic_network.return_value = (devices if devices is not None else DEVICES, clients if clients is not None else CLIENTS)
        with (
            mock.patch("app.topology.db.list_hosts", return_value=hosts if hosts is not None else HOSTS),
            mock.patch("app.topology.db.get_controller_settings", return_value={"url": "https://192.168.1.1"}),
            mock.patch("app.topology.client_from_settings", return_value=fake_client),
            mock.patch("app.topology.unifi_icons.attach_topology_icons", side_effect=lambda nodes: nodes),
        ):
            return topology.build_topology()

    def test_includes_wired_and_wireless_clients(self):
        result = self._build()
        by_name = {node["name"]: node for node in result["nodes"]}
        self.assertIn("Wired PC", by_name)
        self.assertIn("Phone", by_name)
        self.assertIn("Office printer", by_name)
        self.assertIn("NAS", by_name)
        self.assertEqual(by_name["Wired PC"]["role"], "client")
        self.assertEqual(by_name["Wired PC"]["connection"], "wired")
        self.assertFalse(by_name["Wired PC"]["is_wireless"])
        self.assertEqual(by_name["Wired PC"]["parent_id"], "mac:aa:aa:aa:aa:aa:02")
        self.assertEqual(by_name["Wired PC"]["port"], 3)
        self.assertEqual(by_name["Phone"]["role"], "client")
        self.assertEqual(by_name["Phone"]["connection"], "wireless")
        self.assertTrue(by_name["Phone"]["is_wireless"])
        self.assertEqual(by_name["Phone"]["parent_id"], "mac:aa:aa:aa:aa:aa:03")
        self.assertEqual(by_name["Phone"]["ssid"], "HomeWiFi")
        self.assertEqual(by_name["Office printer"]["role"], "client")
        self.assertFalse(by_name["Office printer"]["is_wireless"])
        self.assertEqual(by_name["NAS"]["role"], "server")
        self.assertFalse(by_name["NAS"]["is_wireless"])

    def test_does_not_duplicate_inventory_or_infrastructure_clients(self):
        result = self._build()
        names = [node["name"] for node in result["nodes"]]
        self.assertEqual(names.count("NAS"), 1)
        self.assertEqual(len([node for node in result["nodes"] if node.get("ip") == "192.168.1.50"]), 1)

    def test_wireless_detection_from_essid_when_is_wired_missing(self):
        clients = [
            {
                "mac": "bb:bb:bb:bb:bb:09",
                "ip": "192.168.1.90",
                "name": "Tablet",
                "essid": "HomeWiFi",
                "ap_mac": "aa:aa:aa:aa:aa:03",
            }
        ]
        result = self._build(clients=clients, hosts=[])
        tablet = next(node for node in result["nodes"] if node["name"] == "Tablet")
        self.assertTrue(tablet["is_wireless"])
        self.assertEqual(tablet["connection"], "wireless")

    def test_inventory_clients_show_without_unifi(self):
        result = self._build(configured=False, devices=[], clients=[])
        names = {node["name"] for node in result["nodes"]}
        self.assertIn("NAS", names)
        self.assertIn("Office printer", names)
        self.assertNotIn("Wired PC", names)


if __name__ == "__main__":
    unittest.main()
