"""The control cycle shared by POST /sensor and the device WebSocket."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from flask import current_app

from server.config import CONFIG_HASH, shared_dict
from server.core.deadreckon import integrate_pose
from server.logic.decision import decide
from server.logic.missions import advance, apply_action, idle_mission, make_mission, public_view
from server.services.linkhealth import percentile, window
from server.storage import repos

INCIDENT_REASONS = {"R1_ESTOP", "R2_DIST_FAULT", "R2_DIST_STALE", "R5_STOP_SPIN"}


def _ext(name: str) -> Any:
    return current_app.extensions[name]


def _db_call(fn, *args):
    conn, lock = _ext("db")
    try:
        with lock:
            return fn(conn, *args)
    except Exception:
        _ext("metrics").inc("db_errors")
        return None


def remember_event(level: str, source: str, event_type: str, payload: dict) -> None:
    now = _ext("clock").now_ms()
    item = {"ts_ms": now, "level": level, "source": source, "type": event_type, "payload": payload}
    state = _ext("state")
    with state.lock:
        state.events.appendleft(item)
    _db_call(repos.add_event, now, level, source, event_type, payload)
    _ext("bus").publish(("text", json.dumps({"type": "event", **item})))


def _scene_for_decision(state, now: int, body: dict, kind: str) -> dict | None:
    if kind == "sim" and isinstance(body.get("scene"), dict):
        scene = dict(body["scene"])
        scene.setdefault("zones", {"L": 0.0, "C": 0.0, "R": 0.0})
        scene["age_ms"] = 0
        state.scene = scene
        state.scene_ms = now
        state.scene_seq += 1
        scene["seq"] = state.scene_seq
        return scene
    if state.scene is None:
        return None
    scene = dict(state.scene)
    scene["age_ms"] = max(0, now - int(state.scene_ms))
    return scene


def _link_cfg(cfg: dict) -> dict:
    """Apply the server's link-timing overrides (settings.manual_ttl_ms / cmd_ttl_ms)."""
    settings = _ext("settings")
    out = dict(cfg)
    if int(settings.manual_ttl_ms) > 0:
        out["MANUAL_TTL_MS"] = int(settings.manual_ttl_ms)
    if int(settings.cmd_ttl_ms) > 0:
        out["CMD_TTL_MS"] = int(settings.cmd_ttl_ms)
    return out


def handle_sensor(body: dict, device: dict) -> dict:
    state = _ext("state")
    clock = _ext("clock")
    cfg = _link_cfg(shared_dict())
    now = clock.now_ms()
    started = time.perf_counter()
    with state.lock:
        state.sensor = {
            "d": body.get("d"),
            "d_status": body["d_status"],
            "seq": int(body["seq"]),
            "ack_seq": int(body.get("ack_seq") or 0),
        }
        state.sensor_ms = now
        state.sensor_samples.append({"t": now, "seq": int(body["seq"])})
        state.devices[int(device["id"])] = {
            "id": int(device["id"]),
            "name": device["name"],
            "role": device["role"],
            "kind": device["kind"],
            "last_seen_ms": now,
            "fw": body.get("fw") or "",
            "cfg": body.get("cfg") or "",
        }
        state.controller_source = device.get("kind") or "real"
        seen_hash = str(body.get("cfg") or "")
        if seen_hash:
            state.cfg_seen = seen_hash
            state.cfg_mismatch = seen_hash != CONFIG_HASH
        ack = int(body.get("ack_seq") or 0)
        if ack in state.cmd_scene_ms:
            state.latency.append(float(now - state.cmd_scene_ms.pop(ack)))
        if state.mission and state.mission.get("active"):
            target = state.mission.get("target_marker")
            from server.logic.decision import select_marker

            scene_now = _scene_for_decision(state, now, body, device.get("kind") or "real")
            snap = {
                "marker": select_marker(scene_now, target) if scene_now else None,
                "confirm": state.confirm_pending,
                "estop": not state.armed,
            }
            state.confirm_pending = False
            dt_ms = 100
            state.mission, events = advance(state.mission, snap, dt_ms, now, cfg)
        else:
            scene_now = _scene_for_decision(state, now, body, device.get("kind") or "real")
            events = []
        if state.mission and state.mission.get("active") is False and events:
            pass
        mission_view = {
            "active": bool(state.mission.get("active")) if state.mission else False,
            "phase": (state.mission or {}).get("phase") or "idle",
            "target_marker": (state.mission or {}).get("target_marker"),
        }
        manual_age = 10**9 if not state.manual_ms else now - state.manual_ms
        inputs = {
            "sensor": {"d": body.get("d"), "d_status": body["d_status"], "age_ms": 0},
            "scene": scene_now,
            "mode": {
                "mode": state.mode,
                "armed": state.armed,
                "manual_v": state.manual_v,
                "manual_spin": state.manual_spin,
                "manual_age_ms": manual_age,
            },
            "mission": mission_view,
            "now_ms": now,
            "cfg": cfg,
        }
        command, ctx = decide(inputs, state.ctx)
        state.ctx = ctx
        state.cmd_seq += 1
        payload = command.to_dict()
        payload.update(
            {
                "cmd_seq": state.cmd_seq,
                "scene_seq": state.scene_seq,
                "issued_ms": now,
                "server_time_ms": now,
            }
        )
        state.last_command = payload
        state.last_inputs = inputs
        state.cmd_scene_ms[state.cmd_seq] = int(state.scene_ms or now)
        dt = 1.0 / float(cfg["SENSOR_HZ"])
        state.pose = integrate_pose(state.pose, payload["v"], payload["e"], payload["spin"], dt, cfg)
        state.trail.append({"x": state.pose["x"], "y": state.pose["y"], "theta": state.pose["theta"]})
        proc_ms = (time.perf_counter() - started) * 1000.0
        zones = (scene_now or {}).get("zones") or {}
        marker = (scene_now or {}).get("marker") or {}
        row = {
            "t_iso": datetime.fromtimestamp(now / 1000, tz=timezone.utc).isoformat(),
            "t_ms": now,
            "seq": int(body["seq"]),
            "d": "" if body.get("d") is None else body.get("d"),
            "d_status": body["d_status"],
            "scene_age_ms": 0 if scene_now is None else scene_now.get("age_ms", 0),
            "zone_L": zones.get("L", ""),
            "zone_C": zones.get("C", ""),
            "zone_R": zones.get("R", ""),
            "marker_id": marker.get("id", ""),
            "marker_cx": marker.get("cx", ""),
            "objects_json": json.dumps((scene_now or {}).get("objects") or []),
            "mode": payload["mode"],
            "mission_id": (state.mission or {}).get("id") or "",
            "mission_state": (state.mission or {}).get("phase") or "idle",
            "target_marker": (state.mission or {}).get("target_marker") if state.mission else "",
            "cmd_seq": payload["cmd_seq"],
            "scene_seq": payload["scene_seq"],
            "cmd_json": json.dumps({k: payload[k] for k in ("v", "e", "spin")}),
            "reason": payload["reason"],
            "safety_flag": payload["safety_flag"],
            "rtt_ms": "",
            "server_proc_ms": round(proc_ms, 3),
        }
        state.cycles.appendleft(row)
        mission_snapshot = dict(state.mission) if state.mission else None
        reason = payload["reason"]
        response = dict(payload)
    _ext("cycles").write(row)
    _ext("metrics").inc("sensor_posts")
    if mission_snapshot and mission_snapshot.get("id"):
        _db_call(repos.upsert_mission, mission_snapshot, device.get("kind") or "real")
    for event in events:
        remember_event("info", "mission", event, {"id": (mission_snapshot or {}).get("id")})
    if reason in INCIDENT_REASONS:
        _db_call(repos.add_incident, now, reason, json.dumps(response), "")
        if reason == "R1_ESTOP":
            _ext("alerts").emit("estop", {"reason": reason})
    _ext("bus").publish(("text", json.dumps({"type": "telemetry", "data": telemetry_locked()})))
    _db_call(repos.touch_device, int(device["id"]), now, str(body.get("fw") or ""), str(body.get("cfg") or ""))
    return response


def telemetry_locked() -> dict[str, Any]:
    state = _ext("state")
    now = _ext("clock").now_ms()
    with state.lock:
        return _telemetry(state, now)


def _telemetry(state, now: int) -> dict[str, Any]:
    sensor_stats = window(list(state.sensor_samples), now)
    frame_stats = window(list(state.frame_samples), now)
    lat = list(state.latency)
    devices = []
    for item in state.devices.values():
        age = now - int(item["last_seen_ms"])
        devices.append({**item, "age_ms": age, "online": age <= int(_ext("settings").device_online_ms)})
    motor_online = any(item["role"] == "motor" and item["online"] for item in devices)
    command_age = None
    if state.last_command:
        command_age = now - int(state.last_command["issued_ms"])
    scene_age = None if state.scene is None else now - int(state.scene_ms)
    return {
        "mode": state.mode,
        "armed": state.armed,
        "mission": public_view(state.mission),
        "sensor": None
        if state.sensor is None
        else {**state.sensor, "age_ms": now - int(state.sensor_ms)},
        "scene": None
        if state.scene is None
        else {
            "age_ms": scene_age,
            "zones": state.scene.get("zones"),
            "marker": state.scene.get("marker"),
            "quality_flag": state.scene.get("quality_flag", False),
            "seq": state.scene.get("seq", state.scene_seq),
            "edge_fracs": state.scene.get("edge_fracs"),
            "stage_ms": state.scene.get("stage_ms"),
            "objects": len(state.scene.get("objects") or []),
            "detector": state.scene.get("detector"),
        },
        "command": state.last_command,
        "why": {
            "reason": None if not state.last_command else state.last_command.get("reason"),
            "safety_flag": None if not state.last_command else state.last_command.get("safety_flag"),
            "ctx": state.ctx.to_dict(),
            "sensor": None if not state.last_inputs else state.last_inputs.get("sensor"),
            "zones": None if not state.scene else state.scene.get("zones"),
            "mode": state.mode,
            "armed": state.armed,
        },
        "link": {
            "sensor_fps": sensor_stats["fps"],
            "sensor_loss": sensor_stats["loss"],
            "jitter_ms": sensor_stats["jitter_ms"],
            "frame_fps": frame_stats["fps"],
            "frame_loss": frame_stats["loss"],
            "latency_p50": percentile(lat, 50),
            "latency_p95": percentile(lat, 95),
            "command_age_ms": command_age,
            "offset_ms": state.offset_ms,
        },
        "pose": state.pose,
        "trail": list(state.trail)[-80:],
        "pose_label": "estimated",
        "devices": devices,
        "connected": motor_online,
        "vision_degraded": state.vision_degraded,
        "cfg_mismatch": state.cfg_mismatch,
        "cfg_hash": CONFIG_HASH,
        "cfg_seen": state.cfg_seen,
        "lease": {"holder": state.lease_name, "id": state.lease_holder},
        "events": list(state.events)[:30],
        "uptime_s": max(0, (now - int(state.started_ms)) / 1000.0) if state.started_ms else 0,
        "server_time_ms": now,
    }


def public_snapshot() -> dict[str, Any]:
    data = telemetry_locked()
    return {
        "mode": data["mode"],
        "connected": bool(data["connected"]),
        "uptime_s": data["uptime_s"],
        "mission_phase": data["mission"]["phase"],
    }


def latch_estop(actor: str) -> dict[str, Any]:
    state = _ext("state")
    now = _ext("clock").now_ms()
    with state.lock:
        state.mode = "estop"
        state.armed = False
        state.manual_v = 0.0
        state.manual_spin = 0.0
        state.mission = apply_action(state.mission, "halt", now)
        mission = dict(state.mission)
    remember_event("error", "operator", "estop", {"actor": actor})
    _db_call(repos.audit, now, actor, "estop", "")
    _db_call(repos.upsert_mission, mission, "real")
    _ext("alerts").emit("estop", {"actor": actor})
    _ext("bus").publish(("text", json.dumps({"type": "telemetry", "data": telemetry_locked()})))
    return telemetry_locked()


def rearm(actor: str) -> dict[str, Any]:
    state = _ext("state")
    now = _ext("clock").now_ms()
    with state.lock:
        state.armed = True
        state.mode = "manual"
        state.manual_v = 0.0
        state.manual_spin = 0.0
        state.manual_ms = 0
        state.mission = apply_action(state.mission, "rearm", now)
    remember_event("warning", "operator", "rearm", {"actor": actor})
    _db_call(repos.audit, now, actor, "rearm", "")
    _ext("bus").publish(("text", json.dumps({"type": "telemetry", "data": telemetry_locked()})))
    return telemetry_locked()


def set_mode(mode: str, actor: str) -> None:
    state = _ext("state")
    now = _ext("clock").now_ms()
    with state.lock:
        if not state.armed or state.mode == "estop":
            from server.api.http import APIError

            raise APIError("ESTOP_LATCHED", "e-stop is latched; rearm first", 409)
        state.mode = mode
    _db_call(repos.audit, now, actor, "mode", mode)
    remember_event("info", "operator", "mode", {"mode": mode, "actor": actor})


def set_manual(v: float, spin: float) -> None:
    state = _ext("state")
    now = _ext("clock").now_ms()
    with state.lock:
        if not state.armed or state.mode == "estop":
            from server.api.http import APIError

            raise APIError("ESTOP_LATCHED", "e-stop is latched; rearm first", 409)
        state.manual_v = float(v)
        state.manual_spin = float(spin)
        state.manual_ms = now
        if state.mode != "manual":
            state.mode = "manual"


def acquire_lease(holder: str, name: str) -> None:
    state = _ext("state")
    settings = _ext("settings")
    now = _ext("clock").now_ms()
    with state.lock:
        alive = state.lease_holder and (now - state.lease_ms) <= int(settings.lease_ttl_ms)
        if alive and state.lease_holder != holder:
            from server.api.http import APIError

            raise APIError("LEASE_HELD", f"controlled by {state.lease_name or state.lease_holder}", 409)
        state.lease_holder = holder
        state.lease_name = name
        state.lease_ms = now


def release_lease(holder: str) -> None:
    state = _ext("state")
    with state.lock:
        if state.lease_holder == holder:
            state.lease_holder = ""
            state.lease_name = ""
            state.lease_ms = 0


def require_lease(holder: str) -> None:
    """Allow a control action if this holder has the lease, or nobody holds a live one.

    Every control action renews the lease, so an operator who keeps driving never loses it
    between heartbeats, and a lapsed lease is picked up again instead of refusing input.
    Another operator's live lease still blocks.
    """
    state = _ext("state")
    settings = _ext("settings")
    now = _ext("clock").now_ms()
    with state.lock:
        alive = state.lease_holder and (now - state.lease_ms) <= int(settings.lease_ttl_ms)
        if alive and state.lease_holder != holder:
            from server.api.http import APIError

            raise APIError("LEASE_HELD", f"controlled by {state.lease_name or state.lease_holder}", 409)
        if state.lease_holder != holder:
            state.lease_name = holder
        state.lease_holder = holder
        state.lease_ms = now


def assign_mission(mission_type: str, markers: list[int], dwell_ms: int | None, actor: str) -> dict:
    state = _ext("state")
    now = _ext("clock").now_ms()
    mission = make_mission(mission_type, markers, now, dwell_ms=dwell_ms, mission_id=f"m-{now}")
    with state.lock:
        if not state.armed:
            from server.api.http import APIError

            raise APIError("ESTOP_LATCHED", "e-stop is latched", 409)
        state.mission = mission
        state.confirm_pending = False
    remember_event("info", "mission", "assigned", {"id": mission["id"], "type": mission_type, "actor": actor})
    _db_call(repos.upsert_mission, mission, "real")
    return public_view(mission)


def mission_action(action: str, actor: str) -> dict:
    state = _ext("state")
    now = _ext("clock").now_ms()
    with state.lock:
        if action == "confirm":
            state.confirm_pending = True
            view = public_view(state.mission)
        else:
            state.mission = apply_action(state.mission, action, now)
            view = public_view(state.mission)
            snapshot = dict(state.mission)
    if action != "confirm":
        _db_call(repos.upsert_mission, snapshot, "real")
    remember_event("info", "mission", action, {"actor": actor})
    return view


def note_frame(jpeg: bytes, seq: int) -> None:
    state = _ext("state")
    now = _ext("clock").now_ms()
    with state.lock:
        if state.frame_seq and seq <= state.frame_seq:
            state.dropped_frames += 1
            # The camera uploads on parallel connections, so an older frame can land after a
            # newer one: keep the newer. A big step back or a long gap means the camera
            # restarted and its seq began again, so accept it.
            restarted = state.frame_seq - seq > 50 or now - int(state.frame_ms or 0) > 2000
            if not restarted:
                return
        state.frame = jpeg
        state.frame_seq = seq
        state.frame_ms = now
        state.frame_samples.append({"t": now, "seq": seq})
    worker = current_app.extensions.get("vision")
    if worker is not None:
        worker.submit(jpeg, seq)
    else:
        _ext("metrics").inc("frames_unprocessed")


def on_vision_scene(scene: dict, jpeg: bytes, seq: int) -> None:
    """Called from the vision thread. No Flask app context required."""
    # Bound later via a closure in create_app that closes over extensions.
    raise RuntimeError("replaced at startup")


def install_vision_callback(extensions: dict) -> None:
    def _callback(scene: dict, jpeg: bytes, seq: int) -> None:
        state = extensions["state"]
        now = extensions["clock"].now_ms()
        with state.lock:
            state.scene = scene
            state.scene_ms = now
            state.scene_seq = int(scene.get("seq") or seq)
            state.annotated = jpeg
            state.vision_ready = True
            summary = {
                "seq": int(seq),
                "ms": now,
                "zones": scene.get("zones"),
                "edge_fracs": scene.get("edge_fracs"),
                "stage_ms": scene.get("stage_ms"),
                "objects": len(scene.get("objects") or []),
                "marker": scene.get("marker"),
                "quality_flag": scene.get("quality_flag", False),
                "detector": scene.get("detector"),
            }
            state.vision_ring.appendleft(summary)
            if jpeg:
                state.vision_jpegs.append((int(seq), jpeg))
        header_scene = json.dumps({"type": "scene", "seq": state.scene_seq, "zones": scene.get("zones")})
        extensions["bus"].publish(("text", header_scene))
        if jpeg:
            import struct

            age = 0
            blob = struct.pack("<II", int(seq) & 0xFFFFFFFF, age) + jpeg
            extensions["bus"].publish(("bin", blob))

    extensions["vision_callback"] = _callback


def housekeeping_tick() -> None:
    state = _ext("state")
    now = _ext("clock").now_ms()
    settings = _ext("settings")
    with state.lock:
        if state.lease_holder and now - state.lease_ms > int(settings.lease_ttl_ms):
            state.lease_holder = ""
            state.lease_name = ""
        offline = []
        for item in state.devices.values():
            if now - int(item["last_seen_ms"]) > int(settings.device_online_ms):
                offline.append(item["name"])
        sensor_stats = window(list(state.sensor_samples), now)
        lat = percentile(list(state.latency), 95)
    if offline:
        _ext("alerts").emit("device_offline", {"names": offline})
    _db_call(
        repos.add_link_stat,
        {
            "ts_ms": now,
            "fps": sensor_stats["fps"],
            "loss": sensor_stats["loss"],
            "rtt_ms": None,
            "jitter_ms": sensor_stats["jitter_ms"],
            "latency_ms": lat,
            "offset_ms": state.offset_ms,
        },
    )
    _ext("bus").publish(("text", json.dumps({"type": "telemetry", "data": telemetry_locked()})))
    _ext("metrics").set("ws_clients", _ext("bus").clients)


def blank_mission() -> dict:
    return idle_mission(0)
