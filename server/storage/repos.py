"""Small query helpers. Callers hold the DB lock."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def _one(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> dict[str, Any] | None:
    row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


def _all(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, args).fetchall()]


def create_user(conn: sqlite3.Connection, username: str, password_hash: str, role: str, now_ms: int) -> int:
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, role, created_ms) VALUES (?,?,?,?)",
        (username, password_hash, role, now_ms),
    )
    conn.commit()
    return int(cur.lastrowid)


def user_by_name(conn: sqlite3.Connection, username: str) -> dict[str, Any] | None:
    return _one(conn, "SELECT * FROM users WHERE username = ?", (username,))


def insert_device(conn: sqlite3.Connection, name: str, role: str, kind: str, token_hash: str, now_ms: int) -> int:
    cur = conn.execute(
        "INSERT INTO devices (name, role, kind, token_hash, created_ms) VALUES (?,?,?,?,?)",
        (name, role, kind, token_hash, now_ms),
    )
    conn.commit()
    return int(cur.lastrowid)


def device_by_hash(conn: sqlite3.Connection, token_hash: str) -> dict[str, Any] | None:
    return _one(conn, "SELECT * FROM devices WHERE token_hash = ? AND revoked = 0", (token_hash,))


def touch_device(conn: sqlite3.Connection, device_id: int, now_ms: int, fw: str, cfg_hash: str) -> None:
    conn.execute(
        "UPDATE devices SET last_seen_ms = ?, fw = COALESCE(NULLIF(?, ''), fw), cfg_hash = COALESCE(NULLIF(?, ''), cfg_hash) WHERE id = ?",
        (now_ms, fw, cfg_hash, device_id),
    )
    conn.commit()


def list_devices(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return _all(conn, "SELECT id, name, role, kind, created_ms, last_seen_ms, fw, cfg_hash, revoked FROM devices ORDER BY id")


def set_device_hash(conn: sqlite3.Connection, device_id: int, token_hash: str) -> None:
    conn.execute("UPDATE devices SET token_hash = ?, revoked = 0 WHERE id = ?", (token_hash, device_id))
    conn.commit()


def revoke_device(conn: sqlite3.Connection, device_id: int) -> None:
    conn.execute("UPDATE devices SET revoked = 1 WHERE id = ?", (device_id,))
    conn.commit()


def insert_api_key(conn: sqlite3.Connection, name: str, key_hash: str, scopes: str, now_ms: int) -> int:
    cur = conn.execute(
        "INSERT INTO api_keys (name, key_hash, scopes, created_ms) VALUES (?,?,?,?)",
        (name, key_hash, scopes, now_ms),
    )
    conn.commit()
    return int(cur.lastrowid)


def api_key_by_hash(conn: sqlite3.Connection, key_hash: str) -> dict[str, Any] | None:
    return _one(conn, "SELECT * FROM api_keys WHERE key_hash = ? AND revoked = 0", (key_hash,))


def touch_api_key(conn: sqlite3.Connection, key_id: int, now_ms: int) -> None:
    conn.execute("UPDATE api_keys SET last_used_ms = ? WHERE id = ?", (now_ms, key_id))
    conn.commit()


def list_api_keys(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return _all(conn, "SELECT id, name, scopes, created_ms, last_used_ms, revoked FROM api_keys ORDER BY id")


def revoke_api_key(conn: sqlite3.Connection, key_id: int) -> None:
    conn.execute("UPDATE api_keys SET revoked = 1 WHERE id = ?", (key_id,))
    conn.commit()


def audit(conn: sqlite3.Connection, now_ms: int, actor: str, action: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO audit_log (ts_ms, actor, action, detail) VALUES (?,?,?,?)",
        (now_ms, actor, action, detail),
    )
    conn.commit()


def add_event(conn: sqlite3.Connection, now_ms: int, level: str, source: str, event_type: str, payload: dict) -> None:
    conn.execute(
        "INSERT INTO events (ts_ms, level, source, type, payload_json) VALUES (?,?,?,?,?)",
        (now_ms, level, source, event_type, json.dumps(payload, separators=(",", ":"))),
    )
    conn.commit()


def list_events(conn: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
    rows = _all(conn, "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
    for row in rows:
        row["payload"] = json.loads(row.pop("payload_json") or "{}")
    return rows


def upsert_mission(conn: sqlite3.Connection, mission: dict[str, Any], source: str) -> None:
    conn.execute(
        """
        INSERT INTO missions (id, type, phase, steps_json, result, created_ms, updated_ms, source)
        VALUES (?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET
          phase = excluded.phase,
          steps_json = excluded.steps_json,
          result = excluded.result,
          updated_ms = excluded.updated_ms
        """,
        (
            mission.get("id") or "none",
            mission.get("type") or "",
            mission.get("phase") or "idle",
            json.dumps(mission.get("steps") or []),
            mission.get("result") or "",
            int(mission.get("updated_ms") or 0),
            int(mission.get("updated_ms") or 0),
            source,
        ),
    )
    conn.commit()


def list_missions(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    return _all(conn, "SELECT * FROM missions ORDER BY updated_ms DESC LIMIT ?", (limit,))


def list_markers(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return _all(conn, "SELECT * FROM markers ORDER BY marker_id")


def upsert_marker(conn: sqlite3.Connection, marker: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO markers (marker_id, name, role, scenario, x_cm, y_cm)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT(marker_id) DO UPDATE SET
          name = excluded.name, role = excluded.role, scenario = excluded.scenario,
          x_cm = excluded.x_cm, y_cm = excluded.y_cm
        """,
        (
            int(marker["marker_id"]),
            marker["name"],
            marker["role"],
            marker.get("scenario") or "",
            marker.get("x_cm"),
            marker.get("y_cm"),
        ),
    )
    conn.commit()


def delete_marker(conn: sqlite3.Connection, marker_id: int) -> None:
    conn.execute("DELETE FROM markers WHERE marker_id = ?", (marker_id,))
    conn.commit()


def add_incident(conn: sqlite3.Connection, now_ms: int, reason: str, detail: str, snapshot_path: str = "") -> None:
    conn.execute(
        "INSERT INTO incidents (ts_ms, reason, detail, snapshot_path) VALUES (?,?,?,?)",
        (now_ms, reason, detail, snapshot_path),
    )
    conn.commit()


def list_incidents(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    return _all(conn, "SELECT * FROM incidents ORDER BY id DESC LIMIT ?", (limit,))


def add_link_stat(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO link_stats_1s (ts_ms, fps, loss, rtt_ms, jitter_ms, latency_ms, offset_ms)
        VALUES (?,?,?,?,?,?,?)
        """,
        (
            int(row["ts_ms"]),
            row.get("fps"),
            row.get("loss"),
            row.get("rtt_ms"),
            row.get("jitter_ms"),
            row.get("latency_ms"),
            row.get("offset_ms"),
        ),
    )
    conn.commit()


def add_trial(conn: sqlite3.Connection, row: dict[str, Any]) -> int:
    cur = conn.execute(
        """
        INSERT INTO trials (code, run_no, metric, value, pass, source, session_id, evidence_ref, note, created_ms)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            row["code"],
            int(row["run_no"]),
            row["metric"],
            row.get("value"),
            None if row.get("pass") is None else int(bool(row["pass"])),
            row.get("source") or "real",
            row.get("session_id") or "",
            row.get("evidence_ref") or "",
            row.get("note") or "",
            int(row["created_ms"]),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_trials(conn: sqlite3.Connection, source: str | None) -> list[dict[str, Any]]:
    if source and source != "all":
        return _all(conn, "SELECT * FROM trials WHERE source = ? ORDER BY id", (source,))
    return _all(conn, "SELECT * FROM trials ORDER BY id")
