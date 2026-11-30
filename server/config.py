"""Shared robot constants. This module is the source of truth.

tools/gen_config.py mirrors SHARED into firmware headers and dashboard/static/config.js.
Do not read environment variables here. Server-only settings live in server/settings.py.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

# Types are deliberate: json.dumps must stay stable across machines.
SHARED: dict[str, Any] = {
    "STOP_CM": 30.0,
    "SLOW_CM": 60.0,
    "MAX_V": 0.40,
    "MAX_SPIN": 1.20,
    "K_STEER": 1.2,
    "K_TARGET": 1.0,
    "CMD_TTL_MS": 1000,
    "SCENE_STALE_MS": 1000,
    "DIST_STALE_MS": 200,
    "SENSOR_HZ": 10,
    "MOTOR_HZ": 50,
    "YOLO_CONF": 0.40,
    "YOLO_IMGSZ": 320,
    "EDGE_W": 0.8,
    "ZONE_BLOCKED": 0.50,
    "CENTER_CLEAR": 0.40,
    "AVOID_HOLD_MS": 600,
    "AVOID_SPIN": 0.8,
    "AVOID_STEER": 0.8,
    "PWM_MIN": 0.45,
    "TRIM_L": 1.00,
    "TRIM_R": 1.00,
    "WHEEL_BASE_M": 0.18,
    "ARUCO_DICT": "DICT_4X4_50",
    "MARKER_SIZE_CM": 15.0,
    "CAM_FOCAL_PX": 320.0,
    "ARRIVE_CM": 40.0,
    "HOME_MARKER_ID": 0,
    "SEARCH_SPIN": 0.6,
    "SEARCH_TIMEOUT_MS": 8000,
    "MANUAL_TTL_MS": 400,
    "MAX_RANGE_CM": 500.0,
    "NONE_FAULT_MS": 500,
    "MARKER_CENTER_TOL": 0.15,
    "ARRIVE_HOLD_FRAMES": 3,
    "PERSON_CLASS_W": 1.5,
    "SLOW_FACTOR": 0.5,
    "FOV_DEG": 70.0,
    "ROBOT_RADIUS_CM": 16.0,
    "MISSION_DWELL_MS": 1000,
    "GLARE_SAT_FRAC": 0.15,
    "DARK_FRAC": 0.50,
    "ZONE_LOWER_FRAC": 0.60,
}

FLOAT_KEYS = {
    "STOP_CM",
    "SLOW_CM",
    "MAX_V",
    "MAX_SPIN",
    "K_STEER",
    "K_TARGET",
    "YOLO_CONF",
    "EDGE_W",
    "ZONE_BLOCKED",
    "CENTER_CLEAR",
    "AVOID_SPIN",
    "AVOID_STEER",
    "PWM_MIN",
    "TRIM_L",
    "TRIM_R",
    "WHEEL_BASE_M",
    "MARKER_SIZE_CM",
    "CAM_FOCAL_PX",
    "ARRIVE_CM",
    "SEARCH_SPIN",
    "MAX_RANGE_CM",
    "MARKER_CENTER_TOL",
    "PERSON_CLASS_W",
    "SLOW_FACTOR",
    "FOV_DEG",
    "ROBOT_RADIUS_CM",
    "GLARE_SAT_FRAC",
    "DARK_FRAC",
    "ZONE_LOWER_FRAC",
}


def shared_dict() -> dict[str, Any]:
    return dict(SHARED)


def canonical_json(data: dict[str, Any] | None = None) -> str:
    payload = SHARED if data is None else data
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def config_hash(data: dict[str, Any] | None = None) -> str:
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()[:16]


CONFIG_HASH = config_hash()
