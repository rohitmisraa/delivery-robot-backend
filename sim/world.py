"""Geometry, sensing and one simulation tick. Pure data in, pure data out."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

from server.config import shared_dict
from server.core.deadreckon import integrate_wheels_cm
from server.core.kinematics import wheel_speeds
from server.core.firmware_model import FirmwareModel
from server.logic.decision import DecideCtx, decide, select_marker
from server.logic.missions import advance

SCENARIO_DIR = Path(__file__).resolve().parent / "scenarios"


def load_scenario(name: str) -> dict[str, Any]:
    path = SCENARIO_DIR / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["robot"] = resolve_start(data)
    return data


def resolve_start(scenario: dict[str, Any]) -> dict[str, float]:
    robot = dict(scenario["robot"])
    face = robot.get("face_marker")
    if face is not None:
        marker = next(item for item in scenario["markers"] if int(item["id"]) == int(face))
        robot["theta"] = math.atan2(marker["y"] - robot["y"], marker["x"] - robot["x"])
    return {"x": float(robot["x"]), "y": float(robot["y"]), "theta": float(robot["theta"])}


def wrap_angle(theta: float) -> float:
    theta = math.fmod(theta, math.tau)
    if theta > math.pi:
        theta -= math.tau
    elif theta <= -math.pi:
        theta += math.tau
    return theta


def _rects(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    return list(scenario.get("obstacles") or []) + list(scenario.get("walls") or [])


def actor_position(actor: dict[str, Any], t_s: float) -> dict[str, float]:
    path = actor["path"]
    if len(path) == 1:
        return {"x": float(path[0]["x"]), "y": float(path[0]["y"])}
    lengths: list[float] = []
    total = 0.0
    for start, end in zip(path, path[1:]):
        length = math.hypot(end["x"] - start["x"], end["y"] - start["y"])
        lengths.append(length)
        total += length
    if total < 1e-6:
        return {"x": float(path[0]["x"]), "y": float(path[0]["y"])}
    dist = math.fmod(t_s * float(actor["speed"]), total * 2.0)
    if dist > total:
        dist = total * 2.0 - dist
    walked = 0.0
    for (start, end), length in zip(zip(path, path[1:]), lengths):
        if walked + length >= dist:
            frac = 0.0 if length == 0 else (dist - walked) / length
            return {
                "x": start["x"] + (end["x"] - start["x"]) * frac,
                "y": start["y"] + (end["y"] - start["y"]) * frac,
            }
        walked += length
    last = path[-1]
    return {"x": float(last["x"]), "y": float(last["y"])}


def ray_rect(ox: float, oy: float, dx: float, dy: float, rect: dict[str, Any]) -> float | None:
    x = float(rect["x"])
    y = float(rect["y"])
    w = float(rect["w"])
    h = float(rect["h"])
    inv_dx = 1e12 if abs(dx) < 1e-12 else 1.0 / dx
    inv_dy = 1e12 if abs(dy) < 1e-12 else 1.0 / dy
    tx1 = (x - ox) * inv_dx
    tx2 = (x + w - ox) * inv_dx
    ty1 = (y - oy) * inv_dy
    ty2 = (y + h - oy) * inv_dy
    tmin = max(min(tx1, tx2), min(ty1, ty2))
    tmax = min(max(tx1, tx2), max(ty1, ty2))
    if tmax < 0 or tmin > tmax:
        return None
    hit = tmin if tmin >= 0 else tmax
    if hit < 0:
        return None
    return hit


def ray_circle(ox: float, oy: float, dx: float, dy: float, cx: float, cy: float, radius: float) -> float | None:
    fx = ox - cx
    fy = oy - cy
    b = 2.0 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - radius * radius
    disc = b * b - 4.0 * c
    if disc < 0:
        return None
    root = math.sqrt(disc)
    t1 = (-b - root) / 2.0
    t2 = (-b + root) / 2.0
    hit = t1 if t1 >= 0 else t2
    if hit < 0:
        return None
    return hit


def cast(ox: float, oy: float, angle: float, scenario: dict[str, Any], t_s: float, max_dist: float) -> float | None:
    dx = math.cos(angle)
    dy = math.sin(angle)
    best: float | None = None
    for rect in _rects(scenario):
        hit = ray_rect(ox, oy, dx, dy, rect)
        if hit is not None and hit <= max_dist and (best is None or hit < best):
            best = hit
    for actor in scenario.get("actors") or []:
        pos = actor_position(actor, t_s)
        hit = ray_circle(ox, oy, dx, dy, pos["x"], pos["y"], float(actor["radius"]))
        if hit is not None and hit <= max_dist and (best is None or hit < best):
            best = hit
    return best


def zone_from_distance(distance: float | None) -> float:
    if distance is None or distance > 120.0:
        return 0.0
    if distance < 40.0:
        return 1.0
    return (120.0 - distance) / 120.0


def sense(pose: dict[str, float], scenario: dict[str, Any], t_s: float, cfg: dict[str, Any]) -> dict[str, Any]:
    fov = math.radians(float(cfg["FOV_DEG"]))
    max_range = float(cfg["MAX_RANGE_CM"])
    origin_x = float(pose["x"])
    origin_y = float(pose["y"])
    heading = float(pose["theta"])
    zones: dict[str, float] = {}
    center_hit = None
    for name, offset in (("L", fov / 3.0), ("C", 0.0), ("R", -fov / 3.0)):
        hit = cast(origin_x, origin_y, heading + offset, scenario, t_s, max_range)
        zones[name] = zone_from_distance(hit)
        if name == "C":
            center_hit = hit
    if center_hit is None:
        sensor: dict[str, Any] = {"d": None, "d_status": "far", "age_ms": 0}
    else:
        sensor = {"d": center_hit, "d_status": "ok", "age_ms": 0}
    visible: list[dict[str, Any]] = []
    focal = float(cfg["CAM_FOCAL_PX"])
    size = float(cfg["MARKER_SIZE_CM"])
    for marker in scenario.get("markers") or []:
        dx = float(marker["x"]) - origin_x
        dy = float(marker["y"]) - origin_y
        dist = math.hypot(dx, dy)
        if dist < 8.0:
            cx = 0.5
        else:
            bearing = wrap_angle(math.atan2(dy, dx) - heading)
            if abs(bearing) > fov / 2.0:
                continue
            occluded = cast(origin_x, origin_y, heading + bearing, scenario, t_s, dist - 1.0)
            if occluded is not None and occluded < dist - 1.0:
                continue
            # Positive bearing is CCW, which is the left side of the image (cx < 0.5).
            cx = min(1.0, max(0.0, 0.5 - bearing / fov))
        visible.append(
            {
                "id": int(marker["id"]),
                "cx": cx,
                "dist_cm": dist,
                "w": size * focal / max(dist, 1.0),
            }
        )
    primary = None
    if visible:
        primary = min(visible, key=lambda item: (abs(item["cx"] - 0.5), item["dist_cm"]))
    return {
        "sensor": sensor,
        "scene": {
            "age_ms": 0,
            "zones": zones,
            "marker": primary,
            "markers": visible,
            "quality_flag": False,
        },
    }


def circle_hits_rect(cx: float, cy: float, radius: float, rect: dict[str, Any]) -> bool:
    x = float(rect["x"])
    y = float(rect["y"])
    nearest_x = min(max(cx, x), x + float(rect["w"]))
    nearest_y = min(max(cy, y), y + float(rect["h"]))
    dx = cx - nearest_x
    dy = cy - nearest_y
    return dx * dx + dy * dy < radius * radius


def collision_report(pose: dict[str, float], scenario: dict[str, Any], t_s: float, cfg: dict[str, Any]) -> dict[str, Any]:
    radius = float(cfg["ROBOT_RADIUS_CM"])
    hits: list[str] = []
    tables = 0
    for rect in _rects(scenario):
        if circle_hits_rect(pose["x"], pose["y"], radius, rect):
            hits.append(str(rect.get("name") or "rect"))
            if rect.get("kind") == "table":
                tables += 1
    for actor in scenario.get("actors") or []:
        pos = actor_position(actor, t_s)
        reach = radius + float(actor["radius"])
        if math.hypot(pose["x"] - pos["x"], pose["y"] - pos["y"]) < reach:
            hits.append(str(actor["name"]))
    return {"hits": hits, "tables": tables, "count": len(hits)}


def blank_firmware() -> dict[str, Any]:
    return {
        "offset_ms": 0.0,
        "cmd": None,
        "estop": False,
        "wifi_lost_since": -1,
        "ack_seq": 0,
        "none_since": -1,
    }


def _fw_load(data: dict[str, Any], cfg: dict[str, Any]) -> FirmwareModel:
    model = FirmwareModel(cfg)
    model.offset_ms = float(data.get("offset_ms") or 0.0)
    model.cmd = copy.deepcopy(data.get("cmd"))
    model.estop = bool(data.get("estop"))
    lost = data.get("wifi_lost_since", -1)
    model.wifi_lost_since = None if lost is None or int(lost) < 0 else int(lost)
    model.ack_seq = int(data.get("ack_seq") or 0)
    none_since = data.get("none_since", -1)
    model.none_since = None if none_since is None or int(none_since) < 0 else int(none_since)
    return model


def _fw_dump(model: FirmwareModel) -> dict[str, Any]:
    return {
        "offset_ms": model.offset_ms,
        "cmd": copy.deepcopy(model.cmd),
        "estop": model.estop,
        "wifi_lost_since": -1 if model.wifi_lost_since is None else int(model.wifi_lost_since),
        "ack_seq": model.ack_seq,
        "none_since": -1 if model.none_since is None else int(model.none_since),
    }


def initial_state(scenario: dict[str, Any], mission: dict[str, Any] | None, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or shared_dict()
    robot = resolve_start(scenario)
    return {
        "pose": robot,
        "t_s": 0.0,
        "now_ms": 0,
        "local_ms": 0,
        "dt_ms": 100,
        "ctx": DecideCtx().to_dict(),
        "mission": copy.deepcopy(mission),
        "mode": {"mode": "auto", "armed": True, "manual_v": 0.0, "manual_spin": 0.0, "manual_age_ms": 0},
        "fw": blank_firmware(),
        "v_act": 0.0,
        "spin_act": 0.0,
        "cmd_seq": 0,
        "auto_confirm": True,
        "wifi_ok": True,
        "force_sensor": None,
        "latency_ms": 0,
        "collisions": 0,
        "table_hits": 0,
        "estops": 0,
        "stops": 0,
        "min_clearance": 1e9,
        "last_reason": "",
        "events": [],
    }


def step(state: dict[str, Any], scenario: dict[str, Any], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or shared_dict()
    state = copy.deepcopy(state)
    sensed = sense(state["pose"], scenario, float(state["t_s"]), cfg)
    if state.get("force_sensor"):
        sensed["sensor"] = dict(state["force_sensor"])
    mission = state.get("mission") or {"active": False, "phase": "idle", "target_marker": None}
    target = mission.get("target_marker") if mission.get("active") else None
    snap: dict[str, Any] = {
        "marker": select_marker(sensed["scene"], target),
        "confirm": False,
        "estop": (not state["mode"].get("armed", True)) or state["mode"].get("mode") == "estop",
    }
    if state.get("auto_confirm") and mission.get("phase") == "awaiting_confirm":
        snap["confirm"] = True
    mission, events = advance(mission, snap, int(state["dt_ms"]), int(state["now_ms"]), cfg)
    inputs = {
        "sensor": sensed["sensor"],
        "scene": sensed["scene"],
        "mode": state["mode"],
        "mission": {
            "active": bool(mission.get("active")),
            "phase": mission.get("phase") or "idle",
            "target_marker": mission.get("target_marker"),
        },
        "now_ms": int(state["now_ms"]),
        "cfg": cfg,
    }
    command, ctx = decide(inputs, state.get("ctx"))
    payload = command.to_dict()
    state["cmd_seq"] = int(state["cmd_seq"]) + 1
    payload["cmd_seq"] = state["cmd_seq"]
    payload["ttl_ms"] = int(cfg["CMD_TTL_MS"])
    payload["server_time_ms"] = int(state["now_ms"])
    payload["issued_ms"] = int(state["now_ms"]) - int(state.get("latency_ms") or 0)
    model = _fw_load(state["fw"], cfg)
    model.apply_command(payload, int(state["local_ms"]))
    executed = model.outputs(int(state["local_ms"]), sensed["sensor"], wifi_ok=bool(state.get("wifi_ok", True)))
    dt = int(state["dt_ms"]) / 1000.0
    alpha = 1.0 - math.exp(-dt / 0.08)
    half = float(cfg["WHEEL_BASE_M"]) / 2.0
    left_now = float(state["v_act"]) - float(state["spin_act"]) * half
    right_now = float(state["v_act"]) + float(state["spin_act"]) * half
    left_goal, right_goal = wheel_speeds(float(executed["v"]), float(executed["e"]), float(executed["spin"]), cfg)
    left_now += alpha * (left_goal - left_now)
    right_now += alpha * (right_goal - right_now)
    v_act = (left_now + right_now) / 2.0
    spin_act = (right_now - left_now) / (2.0 * half) if half else 0.0
    pose = integrate_wheels_cm(state["pose"], left_now, right_now, dt, cfg)
    t_s = float(state["t_s"]) + dt
    report = collision_report(pose, scenario, t_s, cfg)
    clearance = sensed["sensor"]["d"]
    if clearance is None:
        clearance = float(cfg["MAX_RANGE_CM"])
    state.update(
        {
            "pose": pose,
            "t_s": t_s,
            "now_ms": int(state["now_ms"]) + int(state["dt_ms"]),
            "local_ms": int(state["local_ms"]) + int(state["dt_ms"]),
            "ctx": ctx.to_dict(),
            "mission": mission,
            "fw": _fw_dump(model),
            "v_act": v_act,
            "spin_act": spin_act,
            "collisions": int(state["collisions"]) + int(report["count"]),
            "table_hits": int(state["table_hits"]) + int(report["tables"]),
            "estops": int(state["estops"]) + (1 if payload["reason"] == "R1_ESTOP" or executed["reason"] == "estop" else 0),
            "stops": int(state["stops"]) + (1 if payload["reason"] == "R5_STOP_SPIN" else 0),
            "min_clearance": min(float(state["min_clearance"]), float(clearance)),
            "last_reason": payload["reason"],
            "last_executed": executed,
            "last_command": payload,
            "events": list(events),
            "hit_names": report["hits"],
        }
    )
    return state
