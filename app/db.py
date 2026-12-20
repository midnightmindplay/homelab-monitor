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
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)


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
        "hardware_type": row["hardware_type"],
        "ip_or_hostname": row["ip_or_hostname"],
        "tags": _loads_list(row["tags"]),
        "connection_methods": _loads_list(row["connection_methods"]),
        "last_status": row["last_status"],
        "last_checked_at": row["last_checked_at"],
        "last_latency_ms": row["last_latency_ms"],
        "last_check_detail": row["last_check_detail"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_hosts() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM hosts ORDER BY location COLLATE NOCASE, name COLLATE NOCASE"
        ).fetchall()
    return [row_to_host(row) for row in rows]


def get_host(host_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM hosts WHERE id = ?", (host_id,)).fetchone()
    return row_to_host(row) if row else None


def create_host(payload: dict[str, Any]) -> dict[str, Any]:
    now = utc_now()
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO hosts (
                name, location, hardware_type, ip_or_hostname, tags,
                connection_methods, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["name"],
                payload.get("location") or "",
                payload.get("hardware_type") or "",
                payload["ip_or_hostname"],
                json.dumps(payload.get("tags") or []),
                json.dumps(payload.get("connection_methods") or []),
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
    methods_changed = existing["connection_methods"] != (payload.get("connection_methods") or [])
    reset_status = address_changed or methods_changed
    with connect() as conn:
        conn.execute(
            """
            UPDATE hosts SET
                name = ?,
                location = ?,
                hardware_type = ?,
                ip_or_hostname = ?,
                tags = ?,
                connection_methods = ?,
                last_status = CASE WHEN ? THEN 'unknown' ELSE last_status END,
                last_checked_at = CASE WHEN ? THEN NULL ELSE last_checked_at END,
                last_latency_ms = CASE WHEN ? THEN NULL ELSE last_latency_ms END,
                last_check_detail = CASE WHEN ? THEN NULL ELSE last_check_detail END,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload["name"],
                payload.get("location") or "",
                payload.get("hardware_type") or "",
                payload["ip_or_hostname"],
                json.dumps(payload.get("tags") or []),
                json.dumps(payload.get("connection_methods") or []),
                reset_status,
                reset_status,
                reset_status,
                reset_status,
                now,
                host_id,
            ),
        )
    return get_host(host_id)


def delete_host(host_id: int) -> bool:
    with connect() as conn:
        cursor = conn.execute("DELETE FROM hosts WHERE id = ?", (host_id,))
        return cursor.rowcount > 0


def save_check_result(
    host_id: int,
    status: str,
    latency_ms: float | None,
    detail: str,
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
    return get_host(host_id)
