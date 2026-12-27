"""Regression tests for SQLite schema initialization and migrations."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import db


V1_1_SCHEMA = """
CREATE TABLE IF NOT EXISTS hosts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    device_type TEXT NOT NULL DEFAULT '',
    hardware_type TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    source_node TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    ip_or_hostname TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    connection_methods TEXT NOT NULL DEFAULT '[]',
    poll_interval_seconds INTEGER NOT NULL DEFAULT 60,
    last_status TEXT NOT NULL DEFAULT 'unknown',
    last_checked_at TEXT,
    last_latency_ms REAL,
    last_check_detail TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS check_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    host_id INTEGER NOT NULL,
    method_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    latency_ms REAL,
    detail TEXT,
    checked_at TEXT NOT NULL,
    FOREIGN KEY (host_id) REFERENCES hosts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_check_history_host_checked
    ON check_history (host_id, checked_at DESC);

CREATE TABLE IF NOT EXISTS catalog_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    group_name TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(kind, name)
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    recovery_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    view_config TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
"""

LEGACY_PRE_1_0_SCHEMA = """
CREATE TABLE IF NOT EXISTS hosts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    device_type TEXT NOT NULL DEFAULT '',
    hardware_type TEXT NOT NULL DEFAULT '',
    ip_or_hostname TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    connection_methods TEXT NOT NULL DEFAULT '[]',
    last_status TEXT NOT NULL DEFAULT 'unknown',
    last_checked_at TEXT,
    last_latency_ms REAL,
    last_check_detail TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS check_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    host_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    latency_ms REAL,
    detail TEXT,
    checked_at TEXT NOT NULL,
    FOREIGN KEY (host_id) REFERENCES hosts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_check_history_host_checked
    ON check_history (host_id, checked_at DESC);

CREATE TABLE IF NOT EXISTS catalog_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(kind, name)
);
"""


class DbMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name) / "data"
        self.db_path = self.data_dir / "homelab.db"
        self._patch_data_dir = mock.patch.object(db, "DATA_DIR", self.data_dir)
        self._patch_db_path = mock.patch.object(db, "DB_PATH", self.db_path)
        self._patch_data_dir.start()
        self._patch_db_path.start()

    def tearDown(self) -> None:
        self._patch_db_path.stop()
        self._patch_data_dir.stop()
        self._tmpdir.cleanup()

    def _table_names(self) -> set[str]:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        return {row["name"] for row in rows}

    def _index_names(self) -> set[str]:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        return {row["name"] for row in rows}

    def _column_names(self, table: str) -> set[str]:
        with db.connect() as conn:
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {row["name"] for row in rows}

    def test_fresh_db_init_creates_tables_columns_and_unique_indexes(self) -> None:
        db.init_db()

        expected_tables = {
            "hosts",
            "check_history",
            "catalog_options",
            "app_settings",
            "users",
            "sessions",
        }
        self.assertTrue(expected_tables.issubset(self._table_names()))

        self.assertTrue(
            {"id", "kind", "name", "group_name", "parent_id", "sort_order", "created_at"}.issubset(
                self._column_names("catalog_options")
            )
        )
        self.assertTrue(
            {"location_id", "icon_key", "sort_order", "poll_interval_seconds", "source_node", "source_id"}.issubset(
                self._column_names("hosts")
            )
        )
        self.assertIn("method_key", self._column_names("check_history"))
        self.assertTrue({"role", "view_config"}.issubset(self._column_names("users")))

        expected_indexes = {
            "idx_check_history_host_checked",
            "idx_check_history_host_method_checked",
            "idx_catalog_non_location_name",
            "idx_location_sibling_name",
        }
        self.assertTrue(expected_indexes.issubset(self._index_names()))

        parent_a = db.add_catalog_option("location", "House A")
        parent_b = db.add_catalog_option("location", "House B")
        child_a = db.add_catalog_option("location", "Rack", parent_id=parent_a["id"])
        child_b = db.add_catalog_option("location", "Rack", parent_id=parent_b["id"])
        self.assertEqual(child_a["path"], "House A / Rack")
        self.assertEqual(child_b["path"], "House B / Rack")

        with self.assertRaises(ValueError):
            db.add_catalog_option("location", "rack", parent_id=parent_a["id"])

        with db.connect() as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO catalog_options (kind, name, parent_id, created_at)
                    VALUES ('location', 'rack', ?, '2026-01-01T00:00:00+00:00')
                    """,
                    (parent_a["id"],),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO catalog_options (kind, name, created_at)
                    VALUES ('device_type_group', 'Network devices', '2026-01-01T00:00:00+00:00')
                    """
                )

        # Calling init_db() again should remain a clean no-op.
        db.init_db()

    def test_upgrade_from_v1_1_database_preserves_data_and_enforces_uniqueness(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        now = "2026-01-01T00:00:00+00:00"
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(V1_1_SCHEMA)
            conn.execute(
                """
                INSERT INTO catalog_options (id, kind, name, group_name, sort_order, created_at)
                VALUES
                    (1, 'location', 'Office', '', 1, ?),
                    (2, 'location', 'Garage', '', 2, ?),
                    (3, 'device_type_group', 'Network devices', '', 1, ?),
                    (4, 'device_type', 'switch', 'Network devices', 1, ?)
                """,
                (now, now, now, now),
            )
            conn.execute(
                """
                INSERT INTO hosts (
                    id, name, location, device_type, hardware_type, model,
                    source_node, source_id, ip_or_hostname, tags, connection_methods,
                    poll_interval_seconds, last_status, sort_order, created_at, updated_at
                )
                VALUES
                    (10, 'Core Switch', 'Office', 'switch', '', 'USW-Pro', '', '', '192.168.1.2', '[]', '[]', 60, 'up', 1, ?, ?),
                    (11, 'Garage AP', 'Garage', 'switch', '', 'U6-Mesh', '', '', '192.168.1.3', '[]', '[]', 60, 'up', 1, ?, ?)
                """,
                (now, now, now, now),
            )
            conn.execute(
                """
                INSERT INTO check_history (host_id, method_key, status, latency_ms, detail, checked_at)
                VALUES (10, '', 'up', 1.5, 'ok', ?)
                """,
                (now,),
            )
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES ('unifi_url', 'https://192.168.1.1')"
            )
            conn.execute(
                """
                INSERT INTO users (username, password_hash, recovery_hash, role, view_config, created_at, updated_at)
                VALUES ('admin', 'pw-hash', 'rec-hash', 'admin', '{}', ?, ?)
                """,
                (now, now),
            )
            conn.commit()
        finally:
            conn.close()

        db.init_db()

        self.assertIn("parent_id", self._column_names("catalog_options"))
        self.assertTrue({"location_id", "icon_key"}.issubset(self._column_names("hosts")))
        self.assertTrue(
            {"idx_catalog_non_location_name", "idx_location_sibling_name"}.issubset(
                self._index_names()
            )
        )

        with db.connect() as conn:
            table_sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'catalog_options'"
            ).fetchone()["sql"]
            self.assertNotIn("UNIQUE(KIND,NAME)", "".join(table_sql.split()).upper())

            preserved_locations = {
                row["id"]: (row["name"], row["parent_id"])
                for row in conn.execute(
                    "SELECT id, name, parent_id FROM catalog_options WHERE kind = 'location'"
                ).fetchall()
            }
            self.assertEqual(preserved_locations, {1: ("Office", None), 2: ("Garage", None)})

            preserved_hosts = {
                row["id"]: (row["name"], row["location"], row["location_id"], row["icon_key"])
                for row in conn.execute(
                    "SELECT id, name, location, location_id, icon_key FROM hosts"
                ).fetchall()
            }
            self.assertEqual(
                preserved_hosts,
                {
                    10: ("Core Switch", "Office", 1, ""),
                    11: ("Garage AP", "Garage", 2, ""),
                },
            )

            history_count = conn.execute("SELECT COUNT(*) AS c FROM check_history").fetchone()["c"]
            self.assertEqual(history_count, 1)

        self.assertEqual(db.get_setting("unifi_url"), "https://192.168.1.1")
        self.assertEqual(db.user_count(), 1)

        # Duplicate sublocation names under different parents are now allowed.
        office_closet = db.add_catalog_option("location", "Closet", parent_id=1)
        garage_closet = db.add_catalog_option("location", "Closet", parent_id=2)
        self.assertEqual(office_closet["path"], "Office / Closet")
        self.assertEqual(garage_closet["path"], "Garage / Closet")

        # Duplicate sibling location names (case-insensitive) and duplicate non-location names are blocked.
        with self.assertRaises(ValueError):
            db.add_catalog_option("location", "closet", parent_id=1)
        with self.assertRaises(ValueError):
            db.add_catalog_option("location", "office")

        with db.connect() as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO catalog_options (kind, name, parent_id, created_at)
                    VALUES ('location', 'CLOSET', 1, ?)
                    """,
                    (now,),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO catalog_options (kind, name, parent_id, created_at)
                    VALUES ('location', 'office', NULL, ?)
                    """,
                    (now,),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO catalog_options (kind, name, group_name, created_at)
                    VALUES ('device_type', 'switch', 'Network devices', ?)
                    """,
                    (now,),
                )

        # Re-running init_db() after upgrade must be idempotent.
        db.init_db()

    def test_upgrade_from_pre_1_0_database_succeeds(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        now = "2025-12-01T00:00:00+00:00"
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(LEGACY_PRE_1_0_SCHEMA)
            conn.execute(
                """
                INSERT INTO catalog_options (kind, name, created_at)
                VALUES ('location', 'Lab', ?), ('hardware_type', 'server', ?)
                """,
                (now, now),
            )
            conn.execute(
                """
                INSERT INTO hosts (
                    name, location, device_type, hardware_type, ip_or_hostname,
                    tags, connection_methods, last_status, created_at, updated_at
                )
                VALUES ('Proxmox', 'Lab', '', 'server', '192.168.1.250', '[]', '[]', 'up', ?, ?)
                """,
                (now, now),
            )
            conn.commit()
        finally:
            conn.close()

        db.init_db()

        hosts = db.list_hosts()
        self.assertEqual(len(hosts), 1)
        self.assertEqual(hosts[0]["name"], "Proxmox")
        self.assertEqual(hosts[0]["location"], "Lab")
        self.assertIsNotNone(hosts[0]["location_id"])
        self.assertEqual(hosts[0]["device_type"], "server")
        self.assertTrue(
            {
                "idx_check_history_host_checked",
                "idx_check_history_host_method_checked",
                "idx_catalog_non_location_name",
                "idx_location_sibling_name",
            }.issubset(self._index_names())
        )


if __name__ == "__main__":
    unittest.main()
