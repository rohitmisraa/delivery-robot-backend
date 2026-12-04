"""Operator, device, public and admin HTTP routes."""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, current_app, g, request

from server.api.http import APIError, ok
from server.auth.passwords import verify_password
from server.auth.sessions import issue_session, read_session
from server.auth.tokens import new_token, token_hash
from server.config import CONFIG_HASH, shared_dict
from server.services import cycle
from server.storage import repos

bp = Blueprint("api", __name__)


def _settings():
    return current_app.extensions["settings"]


def _conn():
    return current_app.extensions["db"]


def _bearer() -> str:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def current_actor() -> dict[str, Any] | None:
    settings = _settings()
    token = _bearer()
    conn, lock = _conn()
    if token.startswith("rk_"):
        with lock:
            row = repos.api_key_by_hash(conn, token_hash(token))
            if row:
                repos.touch_api_key(conn, int(row["id"]), cycle.now_ms() if False else current_app.extensions["clock"].now_ms())
        if row:
            return {
                "id": int(row["id"]),
                "username": row["name"],
                "role": "admin" if "admin" in row["scopes"] else "operator",
                "auth": "key",
                "holder": f"key:{row['id']}",
                "scopes": row["scopes"],
            }
        return None
    cookie = request.cookies.get("session", "")
    if cookie:
        payload = read_session(settings.jwt_secret, cookie)
        if payload:
            return {
                "id": int(payload["sub"]),
                "username": payload.get("name") or "operator",
                "role": payload.get("role") or "operator",
                "auth": "cookie",
                "holder": f"user:{payload['sub']}",
            }
    if not settings.auth_on():
        return {"id": 0, "username": "lan", "role": "admin", "auth": "lan", "holder": "lan"}
    return None


def require_operator(admin: bool = False) -> dict[str, Any]:
    actor = current_actor()
    if actor is None:
        raise APIError("UNAUTHORIZED", "login required", 401)
    if admin and actor["role"] != "admin":
        raise APIError("FORBIDDEN", "admin required", 403)
    if request.method in {"POST", "PUT", "DELETE"} and actor["auth"] == "cookie":
        sent = request.headers.get("X-CSRF-Token", "")
        if not sent or sent != request.cookies.get("csrf_token", ""):
            raise APIError("FORBIDDEN", "csrf token missing", 403)
    g.actor = actor
    return actor


def require_device(role: str) -> dict[str, Any]:
    settings = _settings()
    token = _bearer()
    if not token or token.startswith("rk_"):
        raise APIError("UNAUTHORIZED", "device token required", 401)
    conn, lock = _conn()
    with lock:
        row = repos.device_by_hash(conn, token_hash(token))
    if row is None:
        raise APIError("UNAUTHORIZED", "unknown device token", 401)
    if row["role"] != role:
        raise APIError("FORBIDDEN", f"{role} token required", 403)
    proto = request.headers.get("X-Proto-Version")
    if proto is not None and str(proto) != str(settings.proto_version):
        raise APIError("STALE_PROTO", "firmware protocol mismatch", 409)
    rate = settings.rate_sensor_hz if role == "motor" else settings.rate_frame_hz
    burst = settings.rate_sensor_burst if role == "motor" else settings.rate_frame_burst
    if not current_app.extensions["limiter"].allow(f"dev:{row['id']}", rate, burst):
        current_app.extensions["metrics"].inc("rate_limited")
        raise APIError("RATE_LIMITED", "slow down", 429)
    g.device = row
    return row


def _json() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("BAD_JSON", "expected a JSON object", 400)
    return data


@bp.get("/api/health")
def health():
    return ok({"status": "ok"})


@bp.get("/api/ready")
def ready():
    state = current_app.extensions["state"]
    db_ok = True
    try:
        conn, lock = _conn()
        with lock:
            conn.execute("SELECT 1").fetchone()
    except Exception:
        db_ok = False
    vision = "degraded" if state.vision_degraded else "ready"
    status = 200 if db_ok else 503
    return ok({"db": db_ok, "vision": vision}, status)


@bp.get("/api/metrics")
def metrics():
    remote = request.remote_addr or ""
    if remote not in {"127.0.0.1", "::1"} and current_actor() is None:
        raise APIError("UNAUTHORIZED", "metrics require an operator", 401)
    body = current_app.extensions["metrics"].render()
    return Response(body, mimetype="text/plain; version=0.0.4")


@bp.post("/api/v1/auth/login")
def login():
    settings = _settings()
    ip = request.remote_addr or "local"
    limiter = current_app.extensions["limiter"]
    if not limiter.allow(f"login:{ip}", settings.rate_login_per_min / 60.0, 8):
        raise APIError("RATE_LIMITED", "too many login attempts", 429)
    data = _json()
    username = str(data.get("username") or "")
    password = str(data.get("password") or "")
    conn, lock = _conn()
    with lock:
        user = repos.user_by_name(conn, username)
    if user is None or not verify_password(password, user["password_hash"]):
        raise APIError("UNAUTHORIZED", "invalid credentials", 401)
    token = issue_session(settings.jwt_secret, int(user["id"]), user["username"], user["role"], settings.session_ttl_s)
    csrf = secrets.token_urlsafe(24)
    response, status = ok({"username": user["username"], "role": user["role"]})
    response.set_cookie("session", token, httponly=True, samesite="Lax")
    response.set_cookie("csrf_token", csrf, httponly=False, samesite="Lax")
    return response, status


@bp.post("/api/v1/auth/logout")
def logout():
    response, status = ok({"logged_out": True})
    response.delete_cookie("session")
    response.delete_cookie("csrf_token")
    return response, status


@bp.get("/api/v1/auth/me")
def me():
    actor = require_operator()
    return ok({"username": actor["username"], "role": actor["role"], "auth": actor["auth"]})


@bp.post("/api/v1/auth/keys")
def create_key():
    actor = require_operator(admin=True)
    data = _json()
    name = str(data.get("name") or "app")
    scopes = str(data.get("scopes") or "read,control")
    raw = new_token("rk_")
    conn, lock = _conn()
    now = current_app.extensions["clock"].now_ms()
    with lock:
        key_id = repos.insert_api_key(conn, name, token_hash(raw), scopes, now)
        repos.audit(conn, now, actor["username"], "api_key", name)
    return ok({"id": key_id, "token": raw, "scopes": scopes})


@bp.get("/api/v1/auth/keys")
def list_keys():
    require_operator(admin=True)
    conn, lock = _conn()
    with lock:
        return ok({"keys": repos.list_api_keys(conn)})


@bp.delete("/api/v1/auth/keys/<int:key_id>")
def delete_key(key_id: int):
    actor = require_operator(admin=True)
    conn, lock = _conn()
    now = current_app.extensions["clock"].now_ms()
    with lock:
        repos.revoke_api_key(conn, key_id)
        repos.audit(conn, now, actor["username"], "revoke_key", str(key_id))
    return ok({"revoked": key_id})


@bp.get("/api/v1/state")
def state_snapshot():
    if request.args.get("public") == "1":
        settings = _settings()
        ip = request.remote_addr or "local"
        allowed = current_app.extensions["limiter"].allow(
            f"pub:{ip}",
            settings.rate_public_per_min / 60.0,
            settings.rate_public_burst,
        )
        if not allowed:
            current_app.extensions["metrics"].inc("rate_limited")
            raise APIError("RATE_LIMITED", "slow down", 429)
        return ok(cycle.public_snapshot())
    require_operator()
    data = cycle.telemetry_locked()
    data["you"] = g.actor["holder"]
    return ok(data)


@bp.post("/sensor")
def sensor():
    device = require_device("motor")
    data = _json()
    if "seq" not in data or "d_status" not in data:
        raise APIError("BAD_JSON", "seq and d_status are required", 400)
    if data["d_status"] not in {"ok", "far", "fault"}:
        raise APIError("BAD_UNITS", "d_status must be ok, far or fault", 400)
    if data.get("d") is not None:
        try:
            distance = float(data["d"])
        except (TypeError, ValueError):
            raise APIError("BAD_UNITS", "d must be centimetres", 400) from None
        if distance < 0 or distance > 5000:
            raise APIError("BAD_UNITS", "d out of range", 400)
        data["d"] = distance
    if data["d_status"] != "ok":
        data["d"] = data.get("d")
    try:
        data["seq"] = int(data["seq"])
    except (TypeError, ValueError):
        raise APIError("BAD_JSON", "seq must be an int", 400) from None
    payload = cycle.handle_sensor(data, device)
    return ok(payload)


@bp.post("/frame")
def frame():
    device = require_device("cam")
    blob = request.get_data(cache=False)
    limit = int(_settings().max_frame_bytes)
    if len(blob) > limit or len(blob) < 4:
        raise APIError("BAD_UNITS", "jpeg too large or empty", 400)
    if request.content_type and "jpeg" not in request.content_type and not blob.startswith(b"\xff\xd8"):
        raise APIError("BAD_UNITS", "expected image/jpeg", 400)
    try:
        seq = int(request.args.get("seq", "0"))
    except ValueError:
        raise APIError("BAD_JSON", "seq must be an int", 400) from None
    cycle.note_frame(blob, seq)
    response, status = ok({"seq": seq}, 204)
    response.headers["X-Server-Time"] = str(current_app.extensions["clock"].now_ms())
    _ = device
    return response, status


@bp.post("/api/v1/mode")
def mode():
    actor = require_operator()
    cycle.require_lease(actor["holder"])
    data = _json()
    value = str(data.get("mode") or "")
    if value not in {"auto", "manual"}:
        raise APIError("BAD_JSON", "mode must be auto or manual", 400)
    cycle.set_mode(value, actor["username"])
    return ok(cycle.telemetry_locked())


@bp.post("/api/v1/estop")
def estop():
    actor = require_operator()
    return ok(cycle.latch_estop(actor["username"]))


@bp.post("/api/v1/rearm")
def rearm():
    actor = require_operator()
    data = _json()
    if data.get("confirm") is not True:
        raise APIError("CONFIRM_REQUIRED", "send confirm true to rearm", 400)
    return ok(cycle.rearm(actor["username"]))


@bp.post("/api/v1/manual")
def manual():
    actor = require_operator()
    cycle.require_lease(actor["holder"])
    data = _json()
    try:
        speed = float(data.get("v", 0))
        spin = float(data.get("spin", 0))
    except (TypeError, ValueError):
        raise APIError("BAD_UNITS", "v and spin must be numbers", 400) from None
    cycle.set_manual(speed, spin)
    return ok({"v": speed, "spin": spin})


@bp.post("/api/v1/control/acquire")
def acquire():
    actor = require_operator()
    cycle.acquire_lease(actor["holder"], actor["username"])
    return ok({"holder": actor["holder"]})


@bp.post("/api/v1/control/release")
def release():
    actor = require_operator()
    cycle.release_lease(actor["holder"])
    return ok({"released": True})


@bp.post("/api/v1/control/heartbeat")
def heartbeat():
    actor = require_operator()
    cycle.acquire_lease(actor["holder"], actor["username"])
    return ok({"ok": True})


@bp.post("/api/v1/missions")
def create_mission():
    actor = require_operator()
    cycle.require_lease(actor["holder"])
    data = _json()
    markers = data.get("markers") or ([data["target"]] if data.get("target") is not None else [])
    if not isinstance(markers, list) or not markers:
        raise APIError("BAD_JSON", "markers required", 400)
    view = cycle.assign_mission(str(data.get("type") or ""), [int(item) for item in markers], data.get("dwell_ms"), actor["username"])
    return ok(view)


@bp.get("/api/v1/missions")
def current_mission():
    require_operator()
    return ok(cycle.telemetry_locked()["mission"])


@bp.get("/api/v1/missions/history")
def mission_history():
    require_operator()
    conn, lock = _conn()
    with lock:
        rows = repos.list_missions(conn)
    return ok({"missions": rows})


@bp.get("/api/v1/missions/<mission_id>")
def one_mission(mission_id: str):
    require_operator()
    current = cycle.telemetry_locked()["mission"]
    if current.get("id") == mission_id:
        return ok(current)
    conn, lock = _conn()
    with lock:
        rows = repos.list_missions(conn, 200)
    for row in rows:
        if row["id"] == mission_id:
            return ok(row)
    raise APIError("NOT_FOUND", "no such mission", 404)


def _mission_act(action: str):
    actor = require_operator()
    if action != "cancel":
        cycle.require_lease(actor["holder"])
    return ok(cycle.mission_action(action, actor["username"]))


@bp.post("/api/v1/missions/<mission_id>/cancel")
def cancel_mission(mission_id: str):
    _ = mission_id
    return _mission_act("cancel")


@bp.post("/api/v1/missions/<mission_id>/pause")
def pause_mission(mission_id: str):
    _ = mission_id
    return _mission_act("pause")


@bp.post("/api/v1/missions/<mission_id>/resume")
def resume_mission(mission_id: str):
    _ = mission_id
    return _mission_act("resume")


@bp.post("/api/v1/missions/<mission_id>/confirm")
def confirm_mission(mission_id: str):
    _ = mission_id
    return _mission_act("confirm")


@bp.get("/api/v1/markers")
def get_markers():
    require_operator()
    conn, lock = _conn()
    with lock:
        return ok({"markers": repos.list_markers(conn)})


@bp.post("/api/v1/markers")
def post_marker():
    actor = require_operator()
    data = _json()
    conn, lock = _conn()
    with lock:
        repos.upsert_marker(conn, data)
        repos.audit(conn, current_app.extensions["clock"].now_ms(), actor["username"], "marker", str(data.get("marker_id")))
    return ok({"saved": data.get("marker_id")})


@bp.put("/api/v1/markers/<int:marker_id>")
def put_marker(marker_id: int):
    actor = require_operator()
    data = _json()
    data["marker_id"] = marker_id
    conn, lock = _conn()
    with lock:
        repos.upsert_marker(conn, data)
        repos.audit(conn, current_app.extensions["clock"].now_ms(), actor["username"], "marker", str(marker_id))
    return ok({"saved": marker_id})


@bp.delete("/api/v1/markers/<int:marker_id>")
def remove_marker(marker_id: int):
    require_operator()
    conn, lock = _conn()
    with lock:
        repos.delete_marker(conn, marker_id)
    return ok({"deleted": marker_id})


@bp.get("/api/v1/devices")
def devices():
    require_operator(admin=True)
    conn, lock = _conn()
    with lock:
        return ok({"devices": repos.list_devices(conn)})


@bp.post("/api/v1/devices")
def create_device():
    actor = require_operator(admin=True)
    data = _json()
    role = str(data.get("role") or "motor")
    kind = str(data.get("kind") or "real")
    if role not in {"motor", "cam"} or kind not in {"real", "sim"}:
        raise APIError("BAD_JSON", "role motor|cam and kind real|sim", 400)
    raw = new_token()
    conn, lock = _conn()
    now = current_app.extensions["clock"].now_ms()
    with lock:
        device_id = repos.insert_device(conn, str(data.get("name") or role), role, kind, token_hash(raw), now)
        repos.audit(conn, now, actor["username"], "provision", str(device_id))
    return ok({"id": device_id, "token": raw, "role": role, "kind": kind})


@bp.post("/api/v1/devices/<int:device_id>/rotate")
def rotate_device(device_id: int):
    actor = require_operator(admin=True)
    raw = new_token()
    conn, lock = _conn()
    now = current_app.extensions["clock"].now_ms()
    with lock:
        repos.set_device_hash(conn, device_id, token_hash(raw))
        repos.audit(conn, now, actor["username"], "rotate", str(device_id))
    return ok({"id": device_id, "token": raw})


@bp.post("/api/v1/devices/<int:device_id>/revoke")
def revoke_device(device_id: int):
    actor = require_operator(admin=True)
    conn, lock = _conn()
    now = current_app.extensions["clock"].now_ms()
    with lock:
        repos.revoke_device(conn, device_id)
        repos.audit(conn, now, actor["username"], "revoke", str(device_id))
    return ok({"revoked": device_id})


@bp.get("/api/v1/config")
def get_config():
    require_operator()
    return ok({"shared": shared_dict(), "hash": CONFIG_HASH, "server_mode": _settings().server_mode})


@bp.get("/api/v1/events")
def events():
    require_operator()
    conn, lock = _conn()
    with lock:
        rows = repos.list_events(conn, 200)
    return ok({"events": rows})


@bp.get("/api/v1/incidents")
def incidents():
    require_operator()
    conn, lock = _conn()
    with lock:
        return ok({"incidents": repos.list_incidents(conn)})


@bp.get("/api/v1/logs/cycles")
def cycles():
    require_operator()
    state = current_app.extensions["state"]
    with state.lock:
        rows = list(state.cycles)[:200]
    return ok({"cycles": rows})


@bp.get("/api/v1/trials")
def trials():
    require_operator()
    source = request.args.get("source") or "real"
    conn, lock = _conn()
    with lock:
        return ok({"trials": repos.list_trials(conn, source)})


@bp.post("/api/v1/trials")
def add_trial():
    actor = require_operator()
    data = _json()
    data["created_ms"] = current_app.extensions["clock"].now_ms()
    conn, lock = _conn()
    with lock:
        trial_id = repos.add_trial(conn, data)
        repos.audit(conn, data["created_ms"], actor["username"], "trial", str(data.get("code")))
    return ok({"id": trial_id})


@bp.post("/api/v1/trials/runs")
def trial_run():
    require_operator()
    data = _json()
    return ok({"session_id": str(data.get("session_id") or "run"), "action": data.get("action") or "start"})


@bp.get("/api/v1/trials/export.csv")
def export_trials():
    require_operator()
    source = request.args.get("source") or "all"
    conn, lock = _conn()
    with lock:
        rows = repos.list_trials(conn, None if source == "all" else source)
    lines = ["code,run_no,metric,value,pass,source,note"]
    for row in rows:
        lines.append(
            f"{row['code']},{row['run_no']},{row['metric']},{row['value']},{row['pass']},{row['source']},\"{row['note'] or ''}\""
        )
    return Response("\n".join(lines) + "\n", mimetype="text/csv")


@bp.get("/api/v1/report/tables")
def report_tables():
    require_operator()
    conn, lock = _conn()
    with lock:
        rows = repos.list_trials(conn, request.args.get("source"))
    return ok({"markdown": render_report(rows)})


@bp.get("/api/v1/vision/recent")
def vision_recent():
    require_operator()
    state = current_app.extensions["state"]
    with state.lock:
        rows = list(state.vision_ring)
    return ok({"frames": rows})


@bp.get("/api/v1/vision/frames/<int:seq>")
def vision_frame(seq: int):
    require_operator()
    state = current_app.extensions["state"]
    with state.lock:
        blob = next((jpeg for item_seq, jpeg in state.vision_jpegs if item_seq == seq), None)
    if not blob:
        raise APIError("NOT_FOUND", "frame is not in the recent buffer", 404)
    return Response(blob, mimetype="image/jpeg")


@bp.post("/api/v1/vision/save")
def vision_save():
    actor = require_operator()
    state = current_app.extensions["state"]
    with state.lock:
        blob = state.annotated or state.frame
        seq = state.scene_seq or state.frame_seq
        scene = dict(state.scene or {})
    if not blob:
        raise APIError("NOT_FOUND", "no frame to save", 404)
    folder = Path(str(_settings().db_path)).parent / "dataset"
    folder.mkdir(parents=True, exist_ok=True)
    image_path = folder / f"{seq}.jpg"
    image_path.write_bytes(blob)
    meta = {key: scene.get(key) for key in ("zones", "edge_fracs", "marker", "quality_flag", "stage_ms", "detector")}
    (folder / f"{seq}.json").write_text(json.dumps(meta), encoding="utf-8")
    now = current_app.extensions["clock"].now_ms()
    conn, lock = _conn()
    with lock:
        repos.audit(conn, now, actor["username"], "dataset", str(image_path))
    return ok({"path": str(image_path), "seq": seq})


@bp.get("/api/v1/frame.jpg")
def frame_jpg():
    require_operator()
    state = current_app.extensions["state"]
    with state.lock:
        blob = state.annotated or state.frame
        seq = int(state.frame_seq or 0)
    if not blob:
        raise APIError("NOT_FOUND", "no frame yet", 404)
    # ?after=N lets a polling client skip a download when no newer frame has arrived.
    if request.args.get("after", "") == str(seq):
        response = Response(status=204)
    else:
        response = Response(blob, mimetype="image/jpeg")
    response.headers["X-Frame-Seq"] = str(seq)
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/api/v1/stream.mjpg")
def mjpeg():
    require_operator()

    def generate():
        import time as time_mod

        state = current_app.extensions["state"]
        while True:
            blob = state.annotated or state.frame
            if blob:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + blob + b"\r\n"
            time_mod.sleep(0.2)

    return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")


def render_report(rows: list[dict]) -> str:
    lines = ["| Code | Run | Metric | Value | Pass | Source |", "|---|---|---|---|---|---|"]
    for row in rows:
        verdict = "pending" if row["pass"] is None else ("pass" if row["pass"] else "fail")
        value = "-" if row["value"] is None else row["value"]
        lines.append(f"| {row['code']} | {row['run_no']} | {row['metric']} | {value} | {verdict} | {row['source']} |")
    if len(lines) == 2:
        lines.append("| — | — | — | — | — | — |")
    return "\n".join(lines)


@bp.get("/api/v1/device/hello")
def device_hello():
    device = require_device("motor") if False else None
    token = _bearer()
    if token:
        try:
            device = require_device("motor")
        except APIError:
            device = require_device("cam")
    return ok(
        {
            "proto": _settings().proto_version,
            "config_hash": CONFIG_HASH,
            "server_mode": _settings().server_mode,
            "device": None if device is None else device["name"],
        }
    )
