"""JSON envelope and API errors."""

from __future__ import annotations

from flask import current_app, jsonify


class APIError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}


def now_ms() -> int:
    return int(current_app.extensions["clock"].now_ms())


def ok(data: dict | list, status: int = 200):
    return jsonify({"ok": True, "data": data, "server_time_ms": now_ms()}), status


def fail(code: str, message: str, status: int, details: dict | None = None):
    body = {
        "ok": False,
        "error": {"code": code, "message": message, "details": details or {}},
        "server_time_ms": now_ms(),
    }
    response = jsonify(body)
    response.status_code = status
    if code == "RATE_LIMITED":
        response.headers["Retry-After"] = "1"
    return response
