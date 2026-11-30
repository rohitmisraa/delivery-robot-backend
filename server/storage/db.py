"""SQLite schema, WAL, and a tiny versioned migration."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'operator',
  created_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  key_hash TEXT UNIQUE NOT NULL,
  scopes TEXT NOT NULL,
  created_ms INTEGER NOT NULL,
  last_used_ms INTEGER,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS devices (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  role TEXT NOT NULL,
  kind TEXT NOT NULL,
  token_hash TEXT UNIQUE NOT NULL,
  created_ms INTEGER NOT NULL,
  last_seen_ms INTEGER,
  fw TEXT,
  cfg_hash TEXT,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  ts_ms INTEGER NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS markers (
  marker_id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  role TEXT NOT NULL,
  scenario TEXT,
  x_cm REAL,
  y_cm REAL
);
CREATE TABLE IF NOT EXISTS missions (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL,
  phase TEXT NOT NULL,
  steps_json TEXT NOT NULL,
  result TEXT,
  created_ms INTEGER NOT NULL,
  updated_ms INTEGER NOT NULL,
  source TEXT NOT NULL DEFAULT 'real'
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  ts_ms INTEGER NOT NULL,
  level TEXT NOT NULL,
  source TEXT NOT NULL,
  type TEXT NOT NULL,
  payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS link_stats_1s (
  id INTEGER PRIMARY KEY,
  ts_ms INTEGER NOT NULL,
  fps REAL,
  loss REAL,
  rtt_ms REAL,
  jitter_ms REAL,
  latency_ms REAL,
  offset_ms REAL
);
CREATE TABLE IF NOT EXISTS incidents (
  id INTEGER PRIMARY KEY,
  ts_ms INTEGER NOT NULL,
  reason TEXT NOT NULL,
  detail TEXT NOT NULL,
  snapshot_path TEXT
);
CREATE TABLE IF NOT EXISTS trials (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL,
  run_no INTEGER NOT NULL,
  metric TEXT NOT NULL,
  value REAL,
  pass INTEGER,
  source TEXT NOT NULL,
  session_id TEXT,
  evidence_ref TEXT,
  note TEXT,
  created_ms INTEGER NOT NULL
);
"""


def connect(path: str) -> tuple[sqlite3.Connection, threading.Lock]:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3000")
    lock = threading.Lock()
    with lock:
        conn.executescript(SCHEMA)
        row = conn.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            conn.execute("INSERT INTO schema_version (version) VALUES (1)")
        conn.commit()
    return conn, lock


def seed_markers(conn: sqlite3.Connection, lock: threading.Lock, now_ms: int) -> None:
    rows = [
        (0, "Home", "home", "factory", 80.0, 300.0),
        (1, "Pickup", "pickup", "factory", 230.0, 300.0),
        (2, "Drop", "drop", "factory", 420.0, 300.0),
        (4, "Table 1", "table", "restaurant", 300.0, 300.0),
        (5, "Table 2", "table", "restaurant", 520.0, 220.0),
    ]
    with lock:
        count = conn.execute("SELECT COUNT(*) AS n FROM markers").fetchone()["n"]
        if count:
            return
        conn.executemany(
            "INSERT INTO markers (marker_id, name, role, scenario, x_cm, y_cm) VALUES (?,?,?,?,?,?)",
            rows,
        )
        conn.commit()
    _ = now_ms
