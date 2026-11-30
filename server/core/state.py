"""In-memory live state. Ages are always computed from the server clock."""

from __future__ import annotations

import threading
from collections import deque
from typing import Any

from server.logic.decision import DecideCtx
from server.logic.missions import idle_mission


class RobotState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.mode = "manual"
        self.armed = True
        self.manual_v = 0.0
        self.manual_spin = 0.0
        self.manual_ms = 0
        self.lease_holder = ""
        self.lease_name = ""
        self.lease_ms = 0
        self.sensor: dict[str, Any] | None = None
        self.sensor_ms = 0
        self.scene: dict[str, Any] | None = None
        self.scene_ms = 0
        self.scene_seq = 0
        self.frame: bytes | None = None
        self.frame_seq = 0
        self.frame_ms = 0
        self.annotated: bytes | None = None
        self.mission = idle_mission(0)
        self.confirm_pending = False
        self.ctx = DecideCtx()
        self.cmd_seq = 0
        self.last_command: dict[str, Any] | None = None
        self.last_inputs: dict[str, Any] | None = None
        self.pose = {"x": 0.0, "y": 0.0, "theta": 0.0}
        self.trail: deque[dict[str, float]] = deque(maxlen=400)
        self.devices: dict[int, dict[str, Any]] = {}
        self.sensor_samples: deque[dict[str, Any]] = deque(maxlen=300)
        self.frame_samples: deque[dict[str, Any]] = deque(maxlen=300)
        self.latency: deque[float] = deque(maxlen=300)
        self.cmd_scene_ms: dict[int, int] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=200)
        self.cycles: deque[dict[str, Any]] = deque(maxlen=200)
        self.cfg_mismatch = False
        self.cfg_seen = ""
        self.vision_degraded = True
        self.vision_ready = False
        self.vision_ring: deque[dict[str, Any]] = deque(maxlen=100)
        self.vision_jpegs: deque[tuple[int, bytes]] = deque(maxlen=20)
        self.dropped_frames = 0
        self.started_ms = 0
        self.offset_ms = 0.0
        self.controller_source = "real"
