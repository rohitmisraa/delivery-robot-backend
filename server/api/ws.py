"""Operator and device WebSockets."""

from __future__ import annotations

import json

from flask import current_app

from server.api.routes import _bearer, current_actor
from server.auth.tokens import token_hash
from server.services import cycle
from server.storage import repos


def register(sock) -> None:
    @sock.route("/ws")
    def operator_socket(ws):
        actor = current_actor()
        if actor is None:
            ws.close()
            return
        bus = current_app.extensions["bus"]
        try:
            mailbox = bus.subscribe()
        except RuntimeError:
            ws.send(json.dumps({"type": "error", "error": {"code": "RATE_LIMITED", "message": "too many listeners"}}))
            return
        try:
            ws.send(json.dumps({"type": "hello", "proto": 1, "data": cycle.telemetry_locked(), "you": actor["holder"]}))
            while True:
                incoming = ws.receive(timeout=0.5)
                if incoming:
                    _handle_operator(incoming, actor)
                _drain(ws, mailbox)
        finally:
            bus.unsubscribe(mailbox)

    @sock.route("/ws/device")
    def device_socket(ws):
        first = ws.receive(timeout=5)
        if not first:
            ws.close()
            return
        try:
            hello = json.loads(first)
        except json.JSONDecodeError:
            ws.close()
            return
        token = str(hello.get("token") or "")
        role = str(hello.get("role") or "motor")
        conn, lock = current_app.extensions["db"]
        with lock:
            row = repos.device_by_hash(conn, token_hash(token))
        if row is None or row["role"] != role or row["revoked"]:
            ws.send(json.dumps({"ok": False, "error": {"code": "UNAUTHORIZED", "message": "bad device token"}}))
            ws.close()
            return
        ws.send(json.dumps({"type": "hello", "ok": True, "role": role}))
        while True:
            raw = ws.receive(timeout=1.0)
            if raw is None:
                continue
            if isinstance(raw, (bytes, bytearray)):
                cycle.note_frame(bytes(raw), int(row["id"]))
                continue
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if message.get("op") == "frame":
                continue
            if "d_status" in message or "seq" in message:
                try:
                    command = cycle.handle_sensor(message, row)
                    ws.send(json.dumps({"ok": True, "data": command, "server_time_ms": command["server_time_ms"]}))
                except Exception as exc:
                    ws.send(json.dumps({"ok": False, "error": {"code": "BAD_JSON", "message": str(exc)}}))


def _drain(ws, mailbox) -> None:
    while not mailbox.empty():
        try:
            kind, payload = mailbox.get_nowait()
        except Exception:
            return
        ws.send(payload)


def _handle_operator(raw: str, actor: dict) -> None:
    try:
        message = json.loads(raw)
    except json.JSONDecodeError:
        return
    kind = message.get("type")
    if kind == "ping":
        return
    if kind == "estop":
        cycle.latch_estop(actor["username"])
    elif kind == "mode" and message.get("mode") in {"auto", "manual"}:
        try:
            cycle.require_lease(actor["holder"])
            cycle.set_mode(message["mode"], actor["username"])
        except Exception:
            return
    elif kind == "manual":
        try:
            cycle.require_lease(actor["holder"])
            cycle.set_manual(float(message.get("v") or 0), float(message.get("spin") or 0))
        except Exception:
            return
    _ = _bearer
