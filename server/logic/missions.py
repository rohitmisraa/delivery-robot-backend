"""Mission step machine. advance() is pure: it returns a new mission dict."""

from __future__ import annotations

import copy
from typing import Any

from server.config import shared_dict


def _cfg(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = shared_dict()
    if raw:
        cfg.update(raw)
    return cfg


def _blank(now_ms: int) -> dict[str, Any]:
    return {
        "id": "",
        "type": "",
        "steps": [],
        "index": 0,
        "phase": "idle",
        "target_marker": None,
        "dwell_left_ms": 0,
        "search_left_ms": 0,
        "arrive_count": 0,
        "active": False,
        "loop": False,
        "paused_from": "",
        "result": "",
        "updated_ms": int(now_ms),
    }


def _enter_step(mission: dict[str, Any], now_ms: int, cfg: dict[str, Any]) -> dict[str, Any]:
    steps = mission["steps"]
    if mission["index"] >= len(steps):
        if mission.get("loop") and steps:
            mission["index"] = 0
        else:
            mission["phase"] = "done"
            mission["active"] = False
            mission["target_marker"] = None
            mission["result"] = "done"
            mission["dwell_left_ms"] = 0
            mission["search_left_ms"] = 0
            mission["arrive_count"] = 0
            mission["updated_ms"] = int(now_ms)
            return mission
    step = steps[mission["index"]]
    mission["arrive_count"] = 0
    mission["target_marker"] = step.get("marker_id")
    mission["search_left_ms"] = 0
    kind = step["kind"]
    if kind == "go":
        home = int(cfg["HOME_MARKER_ID"])
        marker_id = int(step["marker_id"])
        mission["phase"] = "returning" if marker_id == home else "moving"
        mission["dwell_left_ms"] = 0
    elif kind == "wait_confirm":
        mission["phase"] = "awaiting_confirm"
        mission["dwell_left_ms"] = 0
    elif kind == "wait_dwell":
        mission["phase"] = "dwelling"
        mission["dwell_left_ms"] = int(step.get("dwell_ms") or cfg["MISSION_DWELL_MS"])
    else:
        mission["phase"] = "moving"
        mission["dwell_left_ms"] = 0
    mission["updated_ms"] = int(now_ms)
    return mission


def make_mission(
    mission_type: str,
    markers: list[int],
    now_ms: int,
    dwell_ms: int | None = None,
    home_id: int | None = None,
    mission_id: str = "",
    cfg: dict[str, Any] | None = None,
    loop: bool = False,
) -> dict[str, Any]:
    cfg = _cfg(cfg)
    dwell = int(cfg["MISSION_DWELL_MS"] if dwell_ms is None else dwell_ms)
    home = int(cfg["HOME_MARKER_ID"] if home_id is None else home_id)
    kind = mission_type.lower().strip()
    loop = bool(loop) and kind == "goto"
    if kind == "transport":
        if len(markers) < 2:
            raise ValueError("transport needs pickup and drop markers")
        pickup, drop = int(markers[0]), int(markers[1])
        steps = [
            {"kind": "go", "marker_id": pickup},
            {"kind": "wait_confirm", "marker_id": pickup},
            {"kind": "go", "marker_id": drop},
            {"kind": "wait_dwell", "marker_id": drop, "dwell_ms": dwell},
            {"kind": "go", "marker_id": home},
        ]
    elif kind == "delivery":
        if not markers:
            raise ValueError("delivery needs a table marker")
        table = int(markers[0])
        steps = [
            {"kind": "go", "marker_id": table},
            {"kind": "wait_dwell", "marker_id": table, "dwell_ms": dwell},
            {"kind": "go", "marker_id": home},
        ]
    elif kind == "goto":
        if not markers:
            raise ValueError("goto needs at least one marker")
        steps = [{"kind": "go", "marker_id": int(marker)} for marker in markers]
    elif kind == "patrol":
        if not markers:
            raise ValueError("patrol needs markers")
        steps = [{"kind": "go", "marker_id": int(marker)} for marker in markers]
        loop = True
    else:
        raise ValueError(f"unknown mission type {mission_type}")
    mission = _blank(now_ms)
    mission.update(
        {
            "id": mission_id,
            "type": kind,
            "steps": steps,
            "phase": "assigned",
            "active": True,
            "loop": loop,
        }
    )
    return _enter_step(mission, now_ms, cfg)


def idle_mission(now_ms: int = 0) -> dict[str, Any]:
    return _blank(now_ms)


def apply_action(mission: dict[str, Any] | None, action: str, now_ms: int) -> dict[str, Any]:
    mission = copy.deepcopy(mission) if mission else _blank(now_ms)
    action = action.lower()
    if action == "cancel":
        mission["phase"] = "cancelled"
        mission["active"] = False
        mission["result"] = "cancelled"
    elif action == "pause" and mission["phase"] in {
        "moving",
        "searching",
        "returning",
        "dwelling",
        "awaiting_confirm",
        "assigned",
    }:
        mission["paused_from"] = mission["phase"]
        mission["phase"] = "paused"
    elif action == "resume" and mission["phase"] == "paused":
        mission["phase"] = mission.get("paused_from") or "moving"
        mission["paused_from"] = ""
    elif action == "halt":
        mission["phase"] = "halted"
        mission["active"] = False
        mission["result"] = "halted"
    elif action == "rearm":
        mission["phase"] = "idle"
        mission["active"] = False
        if not mission.get("result"):
            mission["result"] = "halted"
    mission["updated_ms"] = int(now_ms)
    return mission


def _target_visible(marker: dict[str, Any] | None, target: Any) -> bool:
    if not marker or target is None:
        return False
    try:
        marker_id = marker.get("id")
        if marker_id is None:
            return False
        return int(marker_id) == int(target)
    except (TypeError, ValueError):
        return False


def advance(
    mission: dict[str, Any] | None,
    snap: dict[str, Any] | None,
    dt_ms: int,
    now_ms: int,
    cfg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    cfg = _cfg(cfg)
    mission = copy.deepcopy(mission) if mission else _blank(now_ms)
    snap = snap or {}
    events: list[str] = []
    if not mission.get("active"):
        return mission, events
    if snap.get("estop"):
        mission["phase"] = "halted"
        mission["active"] = False
        mission["result"] = "halted"
        mission["updated_ms"] = int(now_ms)
        events.append("halted")
        return mission, events
    if mission["phase"] == "paused":
        return mission, events

    phase = mission["phase"]
    if phase == "dwelling":
        mission["dwell_left_ms"] = int(mission["dwell_left_ms"]) - int(dt_ms)
        if mission["dwell_left_ms"] <= 0:
            events.append("dwell_done")
            mission["index"] = int(mission["index"]) + 1
            _enter_step(mission, now_ms, cfg)
            events.append(f"phase:{mission['phase']}")
        mission["updated_ms"] = int(now_ms)
        return mission, events

    if phase == "awaiting_confirm":
        if snap.get("confirm"):
            events.append("confirmed")
            mission["index"] = int(mission["index"]) + 1
            _enter_step(mission, now_ms, cfg)
            events.append(f"phase:{mission['phase']}")
        mission["updated_ms"] = int(now_ms)
        return mission, events

    if phase in {"moving", "searching", "returning", "assigned"}:
        marker = snap.get("marker")
        target = mission.get("target_marker")
        visible = _target_visible(marker, target)
        if visible and marker is not None:
            cx = float(marker.get("cx", 0.5))
            dist = marker.get("dist_cm")
            centered = abs(cx - 0.5) <= float(cfg["MARKER_CENTER_TOL"])
            close = dist is not None and float(dist) <= float(cfg["ARRIVE_CM"])
            if centered and close:
                mission["arrive_count"] = int(mission["arrive_count"]) + 1
            else:
                mission["arrive_count"] = 0
        else:
            mission["arrive_count"] = 0

        if int(mission["arrive_count"]) >= int(cfg["ARRIVE_HOLD_FRAMES"]):
            events.append("arrived")
            mission["index"] = int(mission["index"]) + 1
            _enter_step(mission, now_ms, cfg)
            events.append(f"phase:{mission['phase']}")
            mission["updated_ms"] = int(now_ms)
            return mission, events

        if not visible:
            if phase != "searching":
                mission["phase"] = "searching"
                mission["search_left_ms"] = int(cfg["SEARCH_TIMEOUT_MS"])
                events.append("searching")
            else:
                mission["search_left_ms"] = int(mission["search_left_ms"]) - int(dt_ms)
                if mission["search_left_ms"] <= 0:
                    mission["phase"] = "failed"
                    mission["active"] = False
                    mission["result"] = "search_timeout"
                    events.append("failed")
        elif phase == "searching":
            home = int(cfg["HOME_MARKER_ID"])
            mission["phase"] = "returning" if target is not None and int(target) == home else "moving"
            events.append(mission["phase"])
        mission["updated_ms"] = int(now_ms)
        return mission, events

    mission["updated_ms"] = int(now_ms)
    return mission, events


def advance_from_dict(payload: dict[str, Any]) -> dict[str, Any]:
    mission, events = advance(
        payload.get("mission"),
        payload.get("snap"),
        int(payload.get("dt_ms") or 0),
        int(payload.get("now_ms") or 0),
        payload.get("cfg"),
    )
    return {"mission": mission, "events": events}


def public_view(mission: dict[str, Any] | None) -> dict[str, Any]:
    mission = mission or _blank(0)
    step = None
    steps = mission.get("steps") or []
    index = int(mission.get("index") or 0)
    if 0 <= index < len(steps):
        step = steps[index]
    return {
        "id": mission.get("id") or "",
        "type": mission.get("type") or "",
        "phase": mission.get("phase") or "idle",
        "active": bool(mission.get("active")),
        "target_marker": mission.get("target_marker"),
        "index": index,
        "step_count": len(steps),
        "step": step,
        "dwell_left_ms": int(mission.get("dwell_left_ms") or 0),
        "search_left_ms": int(mission.get("search_left_ms") or 0),
        "result": mission.get("result") or "",
        "estimated": True,
    }
