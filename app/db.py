"""SQLite persistence for hosts."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "homelab.db"

SCHEMA = """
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
    parent_id INTEGER,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_non_location_name
    ON catalog_options (kind, name)
    WHERE kind != 'location';

CREATE UNIQUE INDEX IF NOT EXISTS idx_location_sibling_name
    ON catalog_options (IFNULL(parent_id, 0), name COLLATE NOCASE)
    WHERE kind = 'location';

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

CATALOG_KINDS = ("location", "device_type", "device_type_group")
LOCATION_PATH_SEP = " / "
DEFAULT_DEVICE_TYPE_GROUPS = {
    "Network devices": {"ap", "switch", "firewall"},
    "Computer devices": {"server"},
}

HISTORY_LIMIT = 40


class CatalogInUseError(ValueError):
    def __init__(self, name: str, replacements: list[str], assigned_to: str) -> None:
        self.name = name
        self.replacements = replacements
        self.assigned_to = assigned_to
        super().__init__(f"{name} is still assigned")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    allowed_tables = {"hosts", "catalog_options", "users", "sessions", "settings", "check_history"}
    if table not in allowed_tables or not column.isidentifier():
        raise ValueError("Invalid schema change")
    if not all(ch.isalnum() or ch in {" ", "_", "'", "{", "}"} for ch in definition):
        raise ValueError("Invalid schema change")
    columns = [row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _seed_catalog_from_hosts(conn: sqlite3.Connection) -> None:
    now = utc_now()
    rows = conn.execute("SELECT location, device_type FROM hosts").fetchall()
    for row in rows:
        for kind, value in (("location", row["location"]), ("device_type", row["device_type"])):
            name = (value or "").strip()
            if not name:
                continue
            if kind == "location":
                if _resolve_location(conn, name) is not None:
                    continue
                if LOCATION_PATH_SEP in name:
                    continue
                if _location_sibling_taken(conn, name, None):
                    continue
                conn.execute(
                    """
                    INSERT INTO catalog_options (kind, name, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (kind, name, now),
                )
                continue
            if _catalog_has_name(conn, kind, name):
                continue
            conn.execute(
                """
                INSERT INTO catalog_options (kind, name, created_at)
                VALUES (?, ?, ?)
                """,
                (kind, name, now),
            )


def _catalog_has_name(conn: sqlite3.Connection, kind: str, name: str) -> bool:
    rows = conn.execute(
        "SELECT name FROM catalog_options WHERE kind = ?",
        (kind,),
    ).fetchall()
    return any(row["name"].lower() == name.lower() for row in rows)


def _migrate_hardware_types_to_device_types(conn: sqlite3.Connection) -> None:
    now = utc_now()
    hardware_options = conn.execute(
        "SELECT name FROM catalog_options WHERE kind = 'hardware_type'"
    ).fetchall()
    for row in hardware_options:
        name = (row["name"] or "").strip()
        if name and not _catalog_has_name(conn, "device_type", name):
            conn.execute(
                """
                INSERT INTO catalog_options (kind, name, created_at)
                VALUES ('device_type', ?, ?)
                """,
                (name, now),
            )
    conn.execute("DELETE FROM catalog_options WHERE kind = 'hardware_type'")

    hosts = conn.execute(
        "SELECT id, device_type, hardware_type, model FROM hosts"
    ).fetchall()
    for host in hosts:
        device_type = (host["device_type"] or "").strip()
        hardware_type = (host["hardware_type"] or "").strip()
        model = (host["model"] or "").strip()
        if not device_type and hardware_type:
            device_type = hardware_type
            hardware_type = ""
        elif not model and hardware_type and hardware_type != device_type:
            model = hardware_type
            hardware_type = ""
        conn.execute(
            """
            UPDATE hosts
            SET device_type = ?, hardware_type = ?, model = ?
            WHERE id = ?
            """,
            (device_type, hardware_type, model, host["id"]),
        )
        if device_type and not _catalog_has_name(conn, "device_type", device_type):
            conn.execute(
                """
                INSERT INTO catalog_options (kind, name, created_at)
                VALUES ('device_type', ?, ?)
                """,
                (device_type, now),
            )


def _pin_discovered_group(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """
        SELECT id, name FROM catalog_options
        WHERE kind = 'device_type_group'
        ORDER BY sort_order ASC, name COLLATE NOCASE
        """
    ).fetchall()
    discovered = [row for row in rows if row["name"] == "Discovered"]
    others = [row for row in rows if row["name"] != "Discovered"]
    for index, row in enumerate(discovered + others, start=1):
        conn.execute(
            "UPDATE catalog_options SET sort_order = ? WHERE id = ?",
            (index, row["id"]),
        )


def _ensure_discovered_group(conn: sqlite3.Connection) -> None:
    now = utc_now()
    group = conn.execute(
        "SELECT id FROM catalog_options WHERE kind = 'device_type_group' AND name = 'Discovered'"
    ).fetchone()
    if group is None:
        conn.execute(
            """
            INSERT INTO catalog_options (kind, name, group_name, sort_order, created_at)
            VALUES ('device_type_group', 'Discovered', '', ?, ?)
            """,
            (_next_catalog_sort(conn, "device_type_group"), now),
        )
    discovered_type = conn.execute(
        "SELECT id, group_name FROM catalog_options WHERE kind = 'device_type' AND name = 'Discovered'"
    ).fetchone()
    if discovered_type is not None and (discovered_type["group_name"] or "") != "Discovered":
        conn.execute(
            "UPDATE catalog_options SET group_name = 'Discovered' WHERE id = ?",
            (discovered_type["id"],),
        )
    _pin_discovered_group(conn)


def _seed_device_type_groups(conn: sqlite3.Connection) -> None:
    now = utc_now()
    for group_name in DEFAULT_DEVICE_TYPE_GROUPS:
        if not _catalog_has_name(conn, "device_type_group", group_name):
            conn.execute(
                """
                INSERT INTO catalog_options (kind, name, group_name, created_at)
                VALUES ('device_type_group', ?, '', ?)
                """,
                (group_name, now),
            )
    device_types = conn.execute(
        "SELECT id, name, group_name FROM catalog_options WHERE kind = 'device_type'"
    ).fetchall()
    for row in device_types:
        if (row["group_name"] or "").strip():
            continue
        assigned = ""
        for group_name, members in DEFAULT_DEVICE_TYPE_GROUPS.items():
            if row["name"].strip().lower() in members:
                assigned = group_name
                break
        if assigned:
            conn.execute(
                "UPDATE catalog_options SET group_name = ? WHERE id = ?",
                (assigned, row["id"]),
            )


def _backfill_sort_orders(conn: sqlite3.Connection) -> None:
    for kind in ("location", "device_type_group"):
        rows = conn.execute(
            """
            SELECT id, sort_order FROM catalog_options
            WHERE kind = ?
            ORDER BY sort_order ASC, name COLLATE NOCASE
            """,
            (kind,),
        ).fetchall()
        if rows and all(int(row["sort_order"] or 0) == 0 for row in rows):
            for index, row in enumerate(rows, start=1):
                conn.execute(
                    "UPDATE catalog_options SET sort_order = ? WHERE id = ?",
                    (index, row["id"]),
                )
    groups = conn.execute(
        "SELECT DISTINCT group_name FROM catalog_options WHERE kind = 'device_type'"
    ).fetchall()
    for group in groups:
        rows = conn.execute(
            """
            SELECT id, sort_order FROM catalog_options
            WHERE kind = 'device_type' AND group_name = ?
            ORDER BY sort_order ASC, name COLLATE NOCASE
            """,
            (group["group_name"],),
        ).fetchall()
        if rows and all(int(row["sort_order"] or 0) == 0 for row in rows):
            for index, row in enumerate(rows, start=1):
                conn.execute(
                    "UPDATE catalog_options SET sort_order = ? WHERE id = ?",
                    (index, row["id"]),
                )
    locations = conn.execute("SELECT DISTINCT location FROM hosts").fetchall()
    for location in locations:
        rows = conn.execute(
            """
            SELECT id, sort_order FROM hosts
            WHERE location = ?
            ORDER BY sort_order ASC, name COLLATE NOCASE
            """,
            (location["location"],),
        ).fetchall()
        if rows and all(int(row["sort_order"] or 0) == 0 for row in rows):
            for index, row in enumerate(rows, start=1):
                conn.execute(
                    "UPDATE hosts SET sort_order = ? WHERE id = ?",
                    (index, row["id"]),
                )


def _catalog_columns() -> str:
    return "id, kind, name, group_name, parent_id, sort_order, created_at"


def _catalog_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    parent_id = item.get("parent_id")
    item["parent_id"] = int(parent_id) if parent_id not in (None, "") else None
    return item


def _normalize_parent_id(parent_id: int | None) -> int | None:
    if parent_id in (None, 0):
        return None
    return int(parent_id)


def _order_location_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = {int(row["id"]) for row in rows}
    by_parent: dict[int | None, list[dict[str, Any]]] = {}
    for row in rows:
        parent_id = row.get("parent_id")
        if parent_id not in ids:
            parent_id = None
        by_parent.setdefault(parent_id, []).append(row)
    for children in by_parent.values():
        children.sort(key=lambda item: (int(item.get("sort_order") or 0), str(item.get("name") or "").lower()))
    ordered: list[dict[str, Any]] = []

    def walk(parent_id: int | None) -> None:
        for child in by_parent.get(parent_id, []):
            ordered.append(child)
            walk(int(child["id"]))

    walk(None)
    return ordered


def _location_descendant_ids(conn: sqlite3.Connection, option_id: int) -> set[int]:
    found: set[int] = set()
    pending = [option_id]
    while pending:
        current = pending.pop()
        rows = conn.execute(
            "SELECT id FROM catalog_options WHERE kind = 'location' AND parent_id = ?",
            (current,),
        ).fetchall()
        for row in rows:
            child_id = int(row["id"])
            if child_id not in found:
                found.add(child_id)
                pending.append(child_id)
    return found


def _require_location_parent(conn: sqlite3.Connection, parent_id: int | None, option_id: int | None = None) -> int | None:
    parent_id = _normalize_parent_id(parent_id)
    if parent_id is None:
        return None
    row = conn.execute(
        "SELECT id FROM catalog_options WHERE id = ? AND kind = 'location'",
        (parent_id,),
    ).fetchone()
    if row is None:
        raise ValueError("That parent location does not exist")
    if option_id is not None:
        if parent_id == option_id:
            raise ValueError("A location cannot be nested under itself")
        if parent_id in _location_descendant_ids(conn, option_id):
            raise ValueError("A location cannot be nested under one of its sublocations")
    return parent_id


def _location_sibling_taken(
    conn: sqlite3.Connection,
    name: str,
    parent_id: int | None,
    exclude_id: int | None = None,
) -> bool:
    rows = conn.execute(
        """
        SELECT id, name FROM catalog_options
        WHERE kind = 'location' AND IFNULL(parent_id, 0) = IFNULL(?, 0)
        """,
        (parent_id,),
    ).fetchall()
    needle = name.strip().lower()
    for row in rows:
        if exclude_id is not None and int(row["id"]) == exclude_id:
            continue
        if str(row["name"] or "").strip().lower() == needle:
            return True
    return False


def _location_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"""
        SELECT {_catalog_columns()}
        FROM catalog_options
        WHERE kind = 'location'
        """
    ).fetchall()
    items = [_catalog_dict(row) for row in rows]
    return [item for item in items if item is not None]


def _location_path_map(conn: sqlite3.Connection) -> dict[int, str]:
    items = _location_items(conn)
    by_id = {int(item["id"]): item for item in items}
    paths: dict[int, str] = {}

    def path_for(option_id: int) -> str:
        cached = paths.get(option_id)
        if cached is not None:
            return cached
        parts: list[str] = []
        seen: set[int] = set()
        current = by_id.get(option_id)
        while current and int(current["id"]) not in seen:
            current_id = int(current["id"])
            seen.add(current_id)
            parts.append(str(current.get("name") or ""))
            parent_id = current.get("parent_id")
            current = by_id.get(int(parent_id)) if parent_id else None
        value = LOCATION_PATH_SEP.join(reversed(parts))
        paths[option_id] = value
        return value

    for item in items:
        path_for(int(item["id"]))
    return paths


def _resolve_location(conn: sqlite3.Connection, value: str) -> dict[str, Any] | None:
    text = (value or "").strip()
    if not text:
        return None
    items = _order_location_rows(_location_items(conn))
    paths = _location_path_map(conn)
    for item in items:
        path = paths.get(int(item["id"]), item["name"])
        if path == text:
            return {**item, "path": path}
    lowered = text.lower()
    path_matches = [
        item for item in items if paths.get(int(item["id"]), item["name"]).lower() == lowered
    ]
    if len(path_matches) == 1:
        item = path_matches[0]
        return {**item, "path": paths.get(int(item["id"]), item["name"])}
    name_matches = [item for item in items if str(item.get("name") or "").lower() == lowered]
    if len(name_matches) == 1:
        item = name_matches[0]
        return {**item, "path": paths.get(int(item["id"]), item["name"])}
    if len(name_matches) > 1:
        raise ValueError("That location name is used in more than one place. Choose the full location path.")
    return None


def _host_location_fields(conn: sqlite3.Connection, value: str) -> tuple[int | None, str]:
    text = (value or "").strip()
    if not text:
        return None, ""
    item = _resolve_location(conn, text)
    if item is None:
        raise ValueError(f"{text} is not a configured location")
    return int(item["id"]), str(item["path"])


def _rewrite_host_location_paths(conn: sqlite3.Connection) -> None:
    paths = _location_path_map(conn)
    for option_id, path in paths.items():
        conn.execute(
            "UPDATE hosts SET location = ? WHERE location_id = ?",
            (path, option_id),
        )


def _migrate_catalog_uniqueness(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'catalog_options'"
    ).fetchone()
    sql = str(row["sql"] or "") if row else ""
    compact = "".join(sql.split()).upper()
    if "UNIQUE(KIND,NAME)" in compact:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executescript(
            """
            CREATE TABLE catalog_options_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                name TEXT NOT NULL,
                group_name TEXT NOT NULL DEFAULT '',
                parent_id INTEGER,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            INSERT INTO catalog_options_new (id, kind, name, group_name, parent_id, sort_order, created_at)
            SELECT id, kind, name, COALESCE(group_name, ''), parent_id, COALESCE(sort_order, 0), created_at
            FROM catalog_options;
            DROP TABLE catalog_options;
            ALTER TABLE catalog_options_new RENAME TO catalog_options;
            """
        )
        conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_non_location_name
            ON catalog_options (kind, name)
            WHERE kind != 'location'
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_location_sibling_name
            ON catalog_options (IFNULL(parent_id, 0), name COLLATE NOCASE)
            WHERE kind = 'location'
        """
    )


def _migrate_host_locations(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT id, location, location_id FROM hosts").fetchall()
    paths = _location_path_map(conn)
    for row in rows:
        location_id = row["location_id"] if "location_id" in row.keys() else None
        current = str(row["location"] or "").strip()
        item = None
        if location_id not in (None, ""):
            path = paths.get(int(location_id))
            if path:
                item = {"id": int(location_id), "path": path}
        if item is None and current:
            try:
                item = _resolve_location(conn, current)
            except ValueError:
                item = None
        if item is None:
            continue
        conn.execute(
            "UPDATE hosts SET location_id = ?, location = ? WHERE id = ?",
            (int(item["id"]), str(item["path"]), int(row["id"])),
        )


def resolve_location_ref(value: str) -> dict[str, Any] | None:
    with connect() as conn:
        return _resolve_location(conn, value)


def _next_catalog_sort(
    conn: sqlite3.Connection,
    kind: str,
    group_name: str = "",
    parent_id: int | None = None,
) -> int:
    if kind == "device_type":
        row = conn.execute(
            """
            SELECT COALESCE(MAX(sort_order), 0) AS max_sort
            FROM catalog_options
            WHERE kind = ? AND group_name = ?
            """,
            (kind, group_name),
        ).fetchone()
    elif kind == "location":
        if parent_id is None:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(sort_order), 0) AS max_sort
                FROM catalog_options
                WHERE kind = ? AND parent_id IS NULL
                """,
                (kind,),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(sort_order), 0) AS max_sort
                FROM catalog_options
                WHERE kind = ? AND parent_id = ?
                """,
                (kind, parent_id),
            ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT COALESCE(MAX(sort_order), 0) AS max_sort
            FROM catalog_options
            WHERE kind = ?
            """,
            (kind,),
        ).fetchone()
    return int(row["max_sort"] or 0) + 1


def _next_host_sort(conn: sqlite3.Connection, location: str, location_id: int | None = None) -> int:
    if location_id is not None:
        row = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) AS max_sort FROM hosts WHERE location_id = ?",
            (location_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) AS max_sort FROM hosts WHERE location = ?",
            (location,),
        ).fetchone()
    return int(row["max_sort"] or 0) + 1


def _restrict_db_permissions() -> None:
    try:
        DATA_DIR.chmod(0o700)
    except OSError:
        pass
    for path in (DB_PATH, Path(str(DB_PATH) + "-wal"), Path(str(DB_PATH) + "-shm"), Path(str(DB_PATH) + "-journal")):
        if path.exists():
            try:
                path.chmod(0o600)
            except OSError:
                pass


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        _ensure_column(conn, "hosts", "device_type", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "hosts", "model", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "hosts", "source_node", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "hosts", "source_id", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "hosts", "poll_interval_seconds", "INTEGER NOT NULL DEFAULT 60")
        _ensure_column(conn, "catalog_options", "group_name", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "catalog_options", "parent_id", "INTEGER")
        _ensure_column(conn, "catalog_options", "sort_order", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "hosts", "sort_order", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "hosts", "location_id", "INTEGER")
        _ensure_column(conn, "hosts", "icon_key", "TEXT NOT NULL DEFAULT ''")
        _migrate_catalog_uniqueness(conn)
        _ensure_column(conn, "check_history", "method_key", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "users", "role", "TEXT NOT NULL DEFAULT 'admin'")
        _ensure_column(conn, "users", "view_config", "TEXT NOT NULL DEFAULT '{}'")
        _backfill_sort_orders(conn)
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_check_history_host_method_checked
                ON check_history (host_id, method_key, checked_at DESC)
            """
        )
        _migrate_hardware_types_to_device_types(conn)
        _seed_catalog_from_hosts(conn)
        _seed_device_type_groups(conn)
        _ensure_discovered_group(conn)
        _migrate_host_locations(conn)
    _restrict_db_permissions()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _loads_list(value: str | None) -> list[Any]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def row_to_host(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "location": row["location"],
        "location_id": int(row["location_id"]) if "location_id" in row.keys() and row["location_id"] not in (None, "") else None,
        "device_type": row["device_type"] if "device_type" in row.keys() else "",
        "model": row["model"] if "model" in row.keys() else "",
        "source_node": row["source_node"] if "source_node" in row.keys() else "",
        "source_id": row["source_id"] if "source_id" in row.keys() else "",
        "icon_key": row["icon_key"] if "icon_key" in row.keys() else "",
        "icon": "",
        "ip_or_hostname": row["ip_or_hostname"],
        "tags": _loads_list(row["tags"]),
        "connection_methods": _normalize_methods(
            _loads_list(row["connection_methods"]),
            row["poll_interval_seconds"] if "poll_interval_seconds" in row.keys() else 60,
        ),
        "last_status": row["last_status"],
        "last_checked_at": row["last_checked_at"],
        "last_latency_ms": row["last_latency_ms"],
        "last_check_detail": row["last_check_detail"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "recent_checks": [],
        "method_checks": [],
    }


def _normalize_poll_interval(value: Any, fallback: int = 60) -> int:
    try:
        interval = int(value)
    except (TypeError, ValueError):
        interval = fallback
    return min(86400, max(1, interval or fallback))


def _normalize_methods(methods: list[Any], fallback_interval: Any = 60) -> list[dict[str, Any]]:
    fallback = _normalize_poll_interval(fallback_interval)
    normalized = []
    for method in methods:
        if not isinstance(method, dict):
            continue
        item = dict(method)
        item["poll_interval_seconds"] = _normalize_poll_interval(
            item.get("poll_interval_seconds"),
            fallback,
        )
        normalized.append(item)
    return normalized


def method_history_key(index: int, method: dict[str, Any]) -> str:
    method_type = str(method.get("type") or "").strip().lower()
    target = str(method.get("target") or "").strip()
    label = str(method.get("label") or "").strip()
    return f"{index}|{method_type}|{target}|{label}"


def _history_rows(
    conn: sqlite3.Connection,
    host_id: int,
    method_key: str = "",
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT status, latency_ms, detail, checked_at
        FROM check_history
        WHERE host_id = ? AND method_key = ?
        ORDER BY checked_at DESC, id DESC
        LIMIT ?
        """,
        (host_id, method_key, HISTORY_LIMIT),
    ).fetchall()
    history = [
        {
            "status": row["status"],
            "latency_ms": row["latency_ms"],
            "detail": row["detail"],
            "checked_at": row["checked_at"],
        }
        for row in rows
    ]
    history.reverse()
    return history


def _method_checks(conn: sqlite3.Connection, host: dict[str, Any]) -> list[dict[str, Any]]:
    checks = []
    for index, method in enumerate(host.get("connection_methods") or []):
        history = _history_rows(conn, host["id"], method_history_key(index, method))
        latest = history[-1] if history else {}
        checks.append(
            {
                "type": method.get("type") or "",
                "target": method.get("target") or "",
                "label": method.get("label"),
                "poll_interval_seconds": _normalize_poll_interval(method.get("poll_interval_seconds")),
                "last_status": latest.get("status") or "unknown",
                "last_checked_at": latest.get("checked_at"),
                "last_latency_ms": latest.get("latency_ms"),
                "last_check_detail": latest.get("detail"),
                "recent_checks": history,
            }
        )
    return checks


def _attach_history(conn: sqlite3.Connection, host: dict[str, Any]) -> dict[str, Any]:
    host["recent_checks"] = _history_rows(conn, host["id"])
    if not host["recent_checks"] and host.get("last_checked_at") and host.get("last_status") not in (None, "unknown"):
        host["recent_checks"] = [
            {
                "status": host["last_status"],
                "latency_ms": host["last_latency_ms"],
                "detail": host["last_check_detail"],
                "checked_at": host["last_checked_at"],
            }
        ]
    host["method_checks"] = _method_checks(conn, host)
    return host


def list_hosts() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT hosts.* FROM hosts
            LEFT JOIN catalog_options
              ON catalog_options.kind = 'location'
             AND catalog_options.id = hosts.location_id
            ORDER BY COALESCE(catalog_options.sort_order, 9999) ASC,
                     hosts.sort_order ASC,
                     hosts.name COLLATE NOCASE
            """
        ).fetchall()
        return [_attach_history(conn, row_to_host(row)) for row in rows]


def get_host(host_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM hosts WHERE id = ?", (host_id,)).fetchone()
        return _attach_history(conn, row_to_host(row)) if row else None


def create_host(payload: dict[str, Any]) -> dict[str, Any]:
    now = utc_now()
    with connect() as conn:
        location_id, location = _host_location_fields(conn, payload.get("location") or "")
        cursor = conn.execute(
            """
            INSERT INTO hosts (
                name, location, location_id, device_type, model, source_node, source_id, ip_or_hostname, tags,
                connection_methods, poll_interval_seconds, sort_order, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["name"],
                location,
                location_id,
                payload.get("device_type") or "",
                payload.get("model") or "",
                payload.get("source_node") or "",
                payload.get("source_id") or "",
                payload["ip_or_hostname"],
                json.dumps(payload.get("tags") or []),
                json.dumps(_normalize_methods(payload.get("connection_methods") or [])),
                60,
                _next_host_sort(conn, location, location_id),
                now,
                now,
            ),
        )
        host_id = int(cursor.lastrowid)
    host = get_host(host_id)
    assert host is not None
    return host


def update_host(host_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
    existing = get_host(host_id)
    if existing is None:
        return None
    now = utc_now()
    address_changed = existing["ip_or_hostname"] != payload["ip_or_hostname"]
    incoming_methods = _normalize_methods(payload.get("connection_methods") or [])
    methods_changed = [
        (item.get("type"), item.get("target"), item.get("label"))
        for item in existing["connection_methods"]
    ] != [
        (item.get("type"), item.get("target"), item.get("label"))
        for item in incoming_methods
    ]
    reset_status = address_changed or methods_changed
    with connect() as conn:
        location_id, location = _host_location_fields(conn, payload.get("location") or "")
        conn.execute(
            """
            UPDATE hosts SET
                name = ?,
                location = ?,
                location_id = ?,
                device_type = ?,
                model = ?,
                source_node = ?,
                source_id = ?,
                ip_or_hostname = ?,
                tags = ?,
                connection_methods = ?,
                poll_interval_seconds = ?,
                last_status = CASE WHEN ? THEN 'unknown' ELSE last_status END,
                last_checked_at = CASE WHEN ? THEN NULL ELSE last_checked_at END,
                last_latency_ms = CASE WHEN ? THEN NULL ELSE last_latency_ms END,
                last_check_detail = CASE WHEN ? THEN NULL ELSE last_check_detail END,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload["name"],
                location,
                location_id,
                payload.get("device_type") or "",
                payload.get("model") or "",
                payload["source_node"] if "source_node" in payload else existing.get("source_node") or "",
                payload["source_id"] if "source_id" in payload else existing.get("source_id") or "",
                payload["ip_or_hostname"],
                json.dumps(payload.get("tags") or []),
                json.dumps(incoming_methods),
                60,
                reset_status,
                reset_status,
                reset_status,
                reset_status,
                now,
                host_id,
            ),
        )
    return get_host(host_id)


def set_host_icon(host_id: int, icon_key: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE hosts SET icon_key = ? WHERE id = ?",
            ((icon_key or "").strip(), host_id),
        )


def delete_host(host_id: int) -> bool:
    with connect() as conn:
        cursor = conn.execute("DELETE FROM hosts WHERE id = ?", (host_id,))
        return cursor.rowcount > 0


def _prune_history(conn: sqlite3.Connection, host_id: int, method_key: str) -> None:
    keep_ids = [
        row["id"]
        for row in conn.execute(
            """
            SELECT id FROM check_history
            WHERE host_id = ? AND method_key = ?
            ORDER BY checked_at DESC, id DESC
            LIMIT ?
            """,
            (host_id, method_key, HISTORY_LIMIT),
        ).fetchall()
    ]
    if keep_ids:
        placeholders = ",".join("?" for _ in keep_ids)
        conn.execute(
            f"""
            DELETE FROM check_history
            WHERE host_id = ? AND method_key = ? AND id NOT IN ({placeholders})
            """,
            (host_id, method_key, *keep_ids),
        )


def save_check_result(
    host_id: int,
    status: str,
    latency_ms: float | None,
    detail: str,
    method_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    now = utc_now()
    with connect() as conn:
        conn.execute(
            """
            UPDATE hosts SET
                last_status = ?,
                last_checked_at = ?,
                last_latency_ms = ?,
                last_check_detail = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (status, now, latency_ms, detail, now, host_id),
        )
        conn.execute(
            """
            INSERT INTO check_history (host_id, method_key, status, latency_ms, detail, checked_at)
            VALUES (?, '', ?, ?, ?, ?)
            """,
            (host_id, status, latency_ms, detail, now),
        )
        _prune_history(conn, host_id, "")
        for item in method_results or []:
            method_key = item["method_key"]
            conn.execute(
                """
                INSERT INTO check_history (host_id, method_key, status, latency_ms, detail, checked_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    host_id,
                    method_key,
                    item["status"],
                    item.get("latency_ms"),
                    item.get("detail"),
                    now,
                ),
            )
            _prune_history(conn, host_id, method_key)
    return get_host(host_id)


def save_method_check_result(
    host_id: int,
    method_key: str,
    status: str,
    latency_ms: float | None,
    detail: str,
) -> dict[str, Any] | None:
    now = utc_now()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO check_history (host_id, method_key, status, latency_ms, detail, checked_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (host_id, method_key, status, latency_ms, detail, now),
        )
        _prune_history(conn, host_id, method_key)
    return get_host(host_id)


def list_catalog(kind: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {_catalog_columns()}
            FROM catalog_options
            WHERE kind = ?
            ORDER BY sort_order ASC, name COLLATE NOCASE
            """,
            (kind,),
        ).fetchall()
    items = [_catalog_dict(row) for row in rows]
    items = [item for item in items if item is not None]
    if kind == "location":
        ordered = _order_location_rows(items)
        by_id = {int(item["id"]): item for item in ordered}
        for item in ordered:
            parts: list[str] = []
            seen: set[int] = set()
            current = item
            while current and int(current["id"]) not in seen:
                seen.add(int(current["id"]))
                parts.append(str(current.get("name") or ""))
                parent_id = current.get("parent_id")
                current = by_id.get(int(parent_id)) if parent_id else None
            item["path"] = LOCATION_PATH_SEP.join(reversed(parts))
        return ordered
    return items


def list_catalogs() -> dict[str, list[dict[str, Any]]]:
    return {
        "locations": list_catalog("location"),
        "device_type_groups": list_catalog("device_type_group"),
        "device_types": list_catalog("device_type"),
    }


def catalog_names(kind: str) -> set[str]:
    return {item["name"] for item in list_catalog(kind)}


def catalog_location_paths() -> list[str]:
    return [item.get("path") or item["name"] for item in list_catalog("location")]


def reorder_catalog(
    kind: str,
    ids: list[int],
    group_name: str = "",
    parent_id: int | None = None,
    siblings_only: bool = False,
) -> list[dict[str, Any]]:
    if not ids:
        raise ValueError("Provide the new order")
    if len(ids) != len(set(ids)):
        raise ValueError("Order contains duplicate items")
    with connect() as conn:
        if kind == "device_type":
            rows = conn.execute(
                """
                SELECT id FROM catalog_options
                WHERE kind = ? AND group_name = ?
                """,
                (kind, group_name),
            ).fetchall()
        elif kind == "location" and siblings_only:
            parent_id = _require_location_parent(conn, parent_id)
            if parent_id is None:
                rows = conn.execute(
                    """
                    SELECT id FROM catalog_options
                    WHERE kind = 'location' AND parent_id IS NULL
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id FROM catalog_options
                    WHERE kind = 'location' AND parent_id = ?
                    """,
                    (parent_id,),
                ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id FROM catalog_options WHERE kind = ?",
                (kind,),
            ).fetchall()
        current_ids = {int(row["id"]) for row in rows}
        if set(ids) != current_ids:
            raise ValueError("Order must include every item in that category")
        if kind == "device_type_group":
            discovered = conn.execute(
                """
                SELECT id FROM catalog_options
                WHERE kind = 'device_type_group' AND name = 'Discovered'
                """
            ).fetchone()
            if discovered is not None:
                discovered_id = int(discovered["id"])
                ids = [discovered_id] + [option_id for option_id in ids if option_id != discovered_id]
        for index, option_id in enumerate(ids, start=1):
            conn.execute(
                "UPDATE catalog_options SET sort_order = ? WHERE id = ?",
                (index, option_id),
            )
    return list_catalog(kind)


def reorder_hosts(ids: list[int], location: str) -> list[dict[str, Any]]:
    if not ids:
        raise ValueError("Provide the new order")
    if len(ids) != len(set(ids)):
        raise ValueError("Order contains duplicate items")
    with connect() as conn:
        item = _resolve_location(conn, location)
        if item is None:
            raise ValueError("That location does not exist")
        rows = conn.execute(
            "SELECT id FROM hosts WHERE location_id = ?",
            (int(item["id"]),),
        ).fetchall()
        current_ids = {int(row["id"]) for row in rows}
        if set(ids) != current_ids:
            raise ValueError("Order must include every device in that location")
        for index, host_id in enumerate(ids, start=1):
            conn.execute(
                "UPDATE hosts SET sort_order = ? WHERE id = ?",
                (index, host_id),
            )
    return list_hosts()


def add_catalog_option(
    kind: str,
    name: str,
    group_name: str = "",
    parent_id: int | None = None,
) -> dict[str, Any]:
    group_name = (group_name or "").strip()
    if kind == "device_type":
        if not group_name:
            raise ValueError("Select a device type group first")
        if group_name not in catalog_names("device_type_group"):
            raise ValueError("That device type group does not exist")
        parent_id = None
    else:
        group_name = ""
        if kind != "location":
            parent_id = None
    now = utc_now()
    with connect() as conn:
        if kind == "location":
            parent_id = _require_location_parent(conn, parent_id)
            if _location_sibling_taken(conn, name, parent_id):
                raise ValueError("That option already exists")
        elif _catalog_has_name(conn, kind, name):
            raise ValueError("That option already exists")
        cursor = conn.execute(
            """
            INSERT INTO catalog_options (kind, name, group_name, parent_id, sort_order, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (kind, name, group_name, parent_id, _next_catalog_sort(conn, kind, group_name, parent_id), now),
        )
        option_id = int(cursor.lastrowid)
        row = conn.execute(
            f"SELECT {_catalog_columns()} FROM catalog_options WHERE id = ?",
            (option_id,),
        ).fetchone()
    item = _catalog_dict(row)
    if item is None:
        raise ValueError("Could not save that option")
    if kind == "location":
        with connect() as conn:
            paths = _location_path_map(conn)
        item["path"] = paths.get(int(item["id"]), item["name"])
    return item


def rename_location(option_id: int, name: str) -> dict[str, Any] | None:
    name = name.strip()
    if not name:
        raise ValueError("name is required")
    with connect() as conn:
        row = conn.execute(
            "SELECT id, name, parent_id FROM catalog_options WHERE id = ? AND kind = 'location'",
            (option_id,),
        ).fetchone()
        if row is None:
            return None
        parent_id = int(row["parent_id"]) if row["parent_id"] is not None else None
        if _location_sibling_taken(conn, name, parent_id, exclude_id=option_id):
            raise ValueError("That option already exists")
        conn.execute(
            "UPDATE catalog_options SET name = ? WHERE id = ?",
            (name, option_id),
        )
        _rewrite_host_location_paths(conn)
        updated = conn.execute(
            f"SELECT {_catalog_columns()} FROM catalog_options WHERE id = ?",
            (option_id,),
        ).fetchone()
        item = _catalog_dict(updated)
        if item is not None:
            item["path"] = _location_path_map(conn).get(int(item["id"]), item["name"])
        return item


def update_location_parent(option_id: int, parent_id: int | None) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT id, name FROM catalog_options WHERE id = ? AND kind = 'location'",
            (option_id,),
        ).fetchone()
        if row is None:
            return None
        parent_id = _require_location_parent(conn, parent_id, option_id)
        if _location_sibling_taken(conn, row["name"], parent_id, exclude_id=option_id):
            raise ValueError("That option already exists")
        conn.execute(
            "UPDATE catalog_options SET parent_id = ?, sort_order = ? WHERE id = ?",
            (parent_id, _next_catalog_sort(conn, "location", parent_id=parent_id), option_id),
        )
        _rewrite_host_location_paths(conn)
        updated = conn.execute(
            f"SELECT {_catalog_columns()} FROM catalog_options WHERE id = ?",
            (option_id,),
        ).fetchone()
        item = _catalog_dict(updated)
        if item is not None:
            item["path"] = _location_path_map(conn).get(int(item["id"]), item["name"])
        return item


def rename_device_type_group(option_id: int, name: str) -> dict[str, Any] | None:
    name = name.strip()
    if not name:
        raise ValueError("name is required")
    if name.lower() == "discovered":
        raise ValueError("That option already exists")
    with connect() as conn:
        row = conn.execute(
            "SELECT id, name FROM catalog_options WHERE id = ? AND kind = 'device_type_group'",
            (option_id,),
        ).fetchone()
        if row is None:
            return None
        old_name = str(row["name"] or "")
        if old_name == "Discovered":
            raise ValueError("Discovered cannot be renamed")
        if name.lower() != old_name.lower() and _catalog_has_name(conn, "device_type_group", name):
            raise ValueError("That option already exists")
        conn.execute(
            "UPDATE catalog_options SET name = ? WHERE id = ?",
            (name, option_id),
        )
        conn.execute(
            "UPDATE catalog_options SET group_name = ? WHERE kind = 'device_type' AND group_name = ?",
            (name, old_name),
        )
        updated = conn.execute(
            f"SELECT {_catalog_columns()} FROM catalog_options WHERE id = ?",
            (option_id,),
        ).fetchone()
        return _catalog_dict(updated)


def rename_device_type(option_id: int, name: str) -> dict[str, Any] | None:
    name = name.strip()
    if not name:
        raise ValueError("name is required")
    if name.lower() == "discovered":
        raise ValueError("That option already exists")
    with connect() as conn:
        row = conn.execute(
            "SELECT id, name FROM catalog_options WHERE id = ? AND kind = 'device_type'",
            (option_id,),
        ).fetchone()
        if row is None:
            return None
        old_name = str(row["name"] or "")
        if old_name == "Discovered":
            raise ValueError("Discovered cannot be renamed")
        if name.lower() != old_name.lower() and _catalog_has_name(conn, "device_type", name):
            raise ValueError("That option already exists")
        conn.execute(
            "UPDATE catalog_options SET name = ? WHERE id = ?",
            (name, option_id),
        )
        conn.execute(
            "UPDATE hosts SET device_type = ? WHERE device_type = ?",
            (name, old_name),
        )
        updated = conn.execute(
            f"SELECT {_catalog_columns()} FROM catalog_options WHERE id = ?",
            (option_id,),
        ).fetchone()
        return _catalog_dict(updated)


def update_device_type_group(option_id: int, group_name: str) -> dict[str, Any] | None:
    group_name = group_name.strip()
    if group_name not in catalog_names("device_type_group"):
        raise ValueError("That device type group does not exist")
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM catalog_options WHERE id = ? AND kind = 'device_type'",
            (option_id,),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE catalog_options SET group_name = ?, sort_order = ? WHERE id = ?",
            (group_name, _next_catalog_sort(conn, "device_type", group_name), option_id),
        )
        updated = conn.execute(
            f"SELECT {_catalog_columns()} FROM catalog_options WHERE id = ?",
            (option_id,),
        ).fetchone()
    item = _catalog_dict(updated)
    return item


def _catalog_replacements(conn: sqlite3.Connection, kind: str, option_id: int, name: str) -> list[str]:
    if kind == "location":
        paths = _location_path_map(conn)
        ordered = _order_location_rows(_location_items(conn))
        return [paths.get(int(item["id"]), item["name"]) for item in ordered if int(item["id"]) != option_id]
    rows = conn.execute(
        """
        SELECT name FROM catalog_options
        WHERE kind = ? AND name != ?
        ORDER BY name COLLATE NOCASE
        """,
        (kind, name),
    ).fetchall()
    return [row["name"] for row in rows]


def _reparent_location_children(conn: sqlite3.Connection, option_id: int, parent_id: int | None) -> None:
    children = conn.execute(
        """
        SELECT id, name FROM catalog_options
        WHERE kind = 'location' AND parent_id = ?
        """,
        (option_id,),
    ).fetchall()
    for child in children:
        if _location_sibling_taken(conn, child["name"], parent_id, exclude_id=option_id):
            raise ValueError(
                f"Cannot delete this location because {child['name']} would match another location at the next level up"
            )
    conn.execute(
        "UPDATE catalog_options SET parent_id = ? WHERE kind = 'location' AND parent_id = ?",
        (parent_id, option_id),
    )


def delete_catalog_option(kind: str, option_id: int, reassign_to: str | None = None) -> bool:
    column = {
        "location": "location",
        "device_type": "device_type",
    }.get(kind)
    reassign_to = (reassign_to or "").strip() or None
    with connect() as conn:
        row = conn.execute(
            "SELECT id, name, parent_id FROM catalog_options WHERE id = ? AND kind = ?",
            (option_id, kind),
        ).fetchone()
        if row is None:
            return False
        name = row["name"]
        parent_id = _normalize_parent_id(row["parent_id"] if "parent_id" in row.keys() else None)
        replacements = _catalog_replacements(conn, kind, option_id, name)
        display_name = name
        if kind == "location":
            display_name = _location_path_map(conn).get(option_id, name)
        if kind == "device_type_group":
            in_use = conn.execute(
                """
                SELECT 1 FROM catalog_options
                WHERE kind = 'device_type' AND group_name = ?
                LIMIT 1
                """,
                (name,),
            ).fetchone()
            assigned_to = "device types"
        elif kind == "location":
            in_use = conn.execute(
                "SELECT 1 FROM hosts WHERE location_id = ? LIMIT 1",
                (option_id,),
            ).fetchone()
            assigned_to = "devices"
        else:
            in_use = conn.execute(
                f"SELECT 1 FROM hosts WHERE {column} = ? LIMIT 1",
                (name,),
            ).fetchone()
            assigned_to = "devices"
        if in_use:
            if not reassign_to:
                raise CatalogInUseError(display_name, replacements, assigned_to)
            if kind == "location":
                target = _resolve_location(conn, reassign_to)
                if target is None or int(target["id"]) == option_id:
                    raise ValueError("Choose a different existing option to reassign to")
                conn.execute(
                    """
                    UPDATE hosts
                    SET location_id = ?, location = ?, updated_at = ?
                    WHERE location_id = ?
                    """,
                    (int(target["id"]), str(target["path"]), utc_now(), option_id),
                )
            else:
                if reassign_to == name or reassign_to not in replacements:
                    raise ValueError("Choose a different existing option to reassign to")
                if kind == "device_type_group":
                    conn.execute(
                        """
                        UPDATE catalog_options
                        SET group_name = ?
                        WHERE kind = 'device_type' AND group_name = ?
                        """,
                        (reassign_to, name),
                    )
                else:
                    conn.execute(
                        f"UPDATE hosts SET {column} = ?, updated_at = ? WHERE {column} = ?",
                        (reassign_to, utc_now(), name),
                    )
        if kind == "location":
            _reparent_location_children(conn, option_id, parent_id)
        conn.execute("DELETE FROM catalog_options WHERE id = ?", (option_id,))
        if kind == "location":
            _rewrite_host_location_paths(conn)
        return True


CONTROLLER_SETTING_KEYS = (
    "unifi_url",
    "unifi_api_key",
    "unifi_username",
    "unifi_password",
    "unifi_site",
)


def get_setting(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ?",
            (key,),
        ).fetchone()
    return str(row["value"]) if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )


def get_controller_settings() -> dict[str, str]:
    return {
        "url": get_setting("unifi_url", "https://192.168.1.1"),
        "api_key": get_setting("unifi_api_key"),
        "username": get_setting("unifi_username"),
        "password": get_setting("unifi_password"),
        "site": get_setting("unifi_site"),
    }


def public_controller_settings() -> dict[str, Any]:
    settings = get_controller_settings()
    return {
        "url": settings["url"],
        "username": settings["username"],
        "site": settings["site"],
        "has_api_key": bool(settings["api_key"]),
        "has_password": bool(settings["password"]),
        "configured": bool(settings["api_key"] or (settings["username"] and settings["password"])),
    }


def save_controller_settings(
    url: str,
    username: str = "",
    site: str = "",
    api_key: str | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    set_setting("unifi_url", url.strip() or "https://192.168.1.1")
    set_setting("unifi_username", username.strip())
    set_setting("unifi_site", site.strip())
    if api_key is not None and api_key.strip():
        set_setting("unifi_api_key", api_key.strip())
    if password is not None and password:
        set_setting("unifi_password", password)
    return public_controller_settings()


def _load_vendor_store() -> dict[str, Any]:
    raw = get_setting("discovery_vendor_settings", "{}")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    return data if isinstance(data, dict) else {}


def get_discovery_vendor() -> str:
    vendor = get_setting("discovery_vendor")
    if vendor:
        return vendor
    settings = get_controller_settings()
    if settings["api_key"] or (settings["username"] and settings["password"]):
        return "ubiquiti"
    return ""


def get_vendor_settings(vendor_id: str) -> dict[str, str]:
    from app.vendors import default_fields

    stored = _load_vendor_store().get(vendor_id) or {}
    values = {**default_fields(vendor_id), **{key: str(value) for key, value in stored.items()}}
    if vendor_id == "ubiquiti":
        unifi = get_controller_settings()
        values.update({key: unifi[key] for key in ("url", "api_key", "username", "password", "site")})
    return values


def public_vendor_settings(vendor_id: str) -> dict[str, Any]:
    from app.vendors import secret_keys, vendor_by_id

    vendor = vendor_by_id(vendor_id)
    if vendor is None:
        raise ValueError("Select a supported hardware vendor")
    settings = get_vendor_settings(vendor_id)
    secrets = secret_keys(vendor_id)
    public = {}
    configured = True
    for field in vendor["fields"]:
        key = field["key"]
        if key in secrets:
            public[f"has_{key}"] = bool(settings.get(key))
            if field.get("required") and not settings.get(key):
                configured = False
        else:
            public[key] = settings.get(key) or ""
            if field.get("required") and not public[key]:
                configured = False
    if vendor_id == "ubiquiti":
        configured = bool(settings.get("api_key") or (settings.get("username") and settings.get("password")))
    if vendor_id == "extreme":
        configured = bool(settings.get("api_key") or (settings.get("username") and settings.get("password")))
    if vendor_id == "proxmox":
        configured = bool(
            settings.get("url")
            and (
                (settings.get("token_id") and settings.get("api_key"))
                or (settings.get("username") and settings.get("password"))
            )
        )
    if vendor_id in {"nutanix", "vsphere"}:
        configured = bool(settings.get("url") and settings.get("username") and settings.get("password"))
    if vendor_id == "datadog":
        configured = bool(settings.get("api_key") and settings.get("app_key"))
    if vendor_id == "grafana":
        configured = bool(settings.get("url") and settings.get("api_key"))
    return {
        "vendor": vendor_id,
        "name": vendor["name"],
        "category": vendor.get("category") or "network",
        "discover": bool(vendor.get("discover", True)),
        "fields": public,
        "configured": configured,
    }


def integration_is_saved(vendor_id: str) -> bool:
    from app.vendors import secret_keys

    public = public_vendor_settings(vendor_id)
    if public.get("configured"):
        return True
    settings = get_vendor_settings(vendor_id)
    return any(settings.get(key) for key in secret_keys(vendor_id))


def list_integrations() -> dict[str, Any]:
    from app.vendors import integration_categories, vendor_catalog

    saved = []
    for item in vendor_catalog():
        if not integration_is_saved(item["id"]):
            continue
        public = public_vendor_settings(item["id"])
        saved.append(
            {
                "vendor": item["id"],
                "name": item["name"],
                "category": item["category"],
                "discover": item["discover"],
                "configured": public["configured"],
                "url": (public.get("fields") or {}).get("url") or (public.get("fields") or {}).get("site") or "",
                "fields": public["fields"],
            }
        )
    return {
        "categories": integration_categories(),
        "catalog": vendor_catalog(),
        "saved": saved,
    }


def list_saved_api_keys() -> list[dict[str, str]]:
    from app.vendors import vendor_catalog

    saved: list[dict[str, str]] = []
    for vendor in vendor_catalog():
        settings = get_vendor_settings(vendor["id"])
        url = settings.get("url") or ""
        for field in vendor["fields"]:
            if not field.get("secret"):
                continue
            value = settings.get(field["key"]) or ""
            if not value:
                continue
            saved.append(
                {
                    "vendor": vendor["id"],
                    "name": vendor["name"],
                    "key": field["key"],
                    "label": field["label"],
                    "url": url,
                    "value": value,
                }
            )
    return saved


def public_discovery_settings() -> dict[str, Any]:
    from app.vendors import vendor_catalog

    vendor = get_discovery_vendor()
    payload = {
        "vendor": vendor,
        "vendors": vendor_catalog(),
        "configured": False,
        "fields": {},
        "name": "",
    }
    if vendor:
        current = public_vendor_settings(vendor)
        payload.update(current)
    return payload


def save_discovery_settings(vendor_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    from app.vendors import secret_keys, vendor_by_id

    vendor = vendor_by_id(vendor_id)
    if vendor is None:
        raise ValueError("Select a supported hardware vendor")
    current = get_vendor_settings(vendor_id)
    secrets = secret_keys(vendor_id)
    next_values = dict(current)
    allowed = {field["key"] for field in vendor["fields"]}
    for key, value in (fields or {}).items():
        if key not in allowed:
            continue
        text = "" if value is None else str(value)
        if key in secrets:
            if text.strip():
                next_values[key] = text.strip() if key != "password" else text
            continue
        next_values[key] = text.strip()
    store = _load_vendor_store()
    store[vendor_id] = next_values
    set_setting("discovery_vendor_settings", json.dumps(store))
    set_setting("discovery_vendor", vendor_id)
    if vendor_id == "ubiquiti":
        save_controller_settings(
            url=next_values.get("url") or "https://192.168.1.1",
            username=next_values.get("username") or "",
            site=next_values.get("site") or "",
            api_key=next_values.get("api_key") or None,
            password=next_values.get("password") or None,
        )
    return public_discovery_settings()


def _parse_view_config(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _row_to_user(row: sqlite3.Row, include_secrets: bool = False) -> dict[str, Any]:
    keys = row.keys()
    user = {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"] if "role" in keys and row["role"] in {"admin", "view"} else "admin",
        "view_config": _parse_view_config(row["view_config"] if "view_config" in keys else "{}"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_secrets:
        user["password_hash"] = row["password_hash"]
        user["recovery_hash"] = row["recovery_hash"]
    return user


def user_count() -> int:
    with connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS count FROM users").fetchone()
    return int(row["count"] if row else 0)


def list_users() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, username, role, view_config, created_at, updated_at
            FROM users
            ORDER BY username COLLATE NOCASE
            """
        ).fetchall()
    return [_row_to_user(row) for row in rows]


def get_user_by_username(username: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE",
            (username,),
        ).fetchone()
    return _row_to_user(row, include_secrets=True) if row else None


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _row_to_user(row, include_secrets=True) if row else None


def public_user(user_id: int) -> dict[str, Any] | None:
    user = get_user_by_id(user_id)
    if user is None:
        return None
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "view_config": user["view_config"],
        "created_at": user["created_at"],
        "updated_at": user["updated_at"],
    }


def create_user(
    username: str,
    password_hash: str,
    recovery_hash: str,
    role: str = "admin",
) -> dict[str, Any]:
    now = utc_now()
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO users (username, password_hash, recovery_hash, role, view_config, created_at, updated_at)
            VALUES (?, ?, ?, ?, '{}', ?, ?)
            """,
            (username, password_hash, recovery_hash, role, now, now),
        )
        user_id = int(cursor.lastrowid)
    user = public_user(user_id)
    assert user is not None
    return user


def save_user_view_config(user_id: int, view_config: dict[str, Any]) -> dict[str, Any] | None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE users
            SET view_config = ?, updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(view_config), utc_now(), user_id),
        )
    return public_user(user_id)


def update_user_secrets(
    user_id: int,
    password_hash: str | None = None,
    recovery_hash: str | None = None,
) -> None:
    user = get_user_by_id(user_id)
    if user is None:
        return
    with connect() as conn:
        conn.execute(
            """
            UPDATE users
            SET password_hash = ?, recovery_hash = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                password_hash or user["password_hash"],
                recovery_hash or user["recovery_hash"],
                utc_now(),
                user_id,
            ),
        )


def create_session(token_hash: str, user_id: int, expires_at: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (token_hash, user_id, utc_now(), expires_at),
        )


def get_session(token_hash: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT token_hash, user_id, created_at, expires_at FROM sessions WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
    if row is None:
        return None
    return {
        "token_hash": row["token_hash"],
        "user_id": row["user_id"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }


def delete_session(token_hash: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def delete_user_sessions(user_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def delete_user(user_id: int) -> bool:
    with connect() as conn:
        conn.execute(
            "UPDATE users SET view_config = '{}', updated_at = ? WHERE id = ?",
            (utc_now(), user_id),
        )
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        cursor = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        leftover_user = conn.execute(
            "SELECT id FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        leftover_sessions = conn.execute(
            "SELECT token_hash FROM sessions WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if leftover_user is not None or leftover_sessions is not None:
            raise RuntimeError("User data was not fully removed")
        return cursor.rowcount > 0


def purge_expired_sessions() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (utc_now(),))
