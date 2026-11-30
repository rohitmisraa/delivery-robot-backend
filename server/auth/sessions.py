"""HMAC session tokens. Short-lived, httpOnly cookie."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue_session(secret: str, user_id: int, username: str, role: str, ttl_s: int) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    now = int(time.time())
    body = _b64(
        json.dumps(
            {"sub": user_id, "name": username, "role": role, "iat": now, "exp": now + int(ttl_s)},
            separators=(",", ":"),
        ).encode()
    )
    sig = hmac.new(secret.encode("utf-8"), f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{_b64(sig)}"


def read_session(secret: str, token: str) -> dict[str, Any] | None:
    try:
        header, body, sig = token.split(".")
        expected = hmac.new(secret.encode("utf-8"), f"{header}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(_unb64(sig), expected):
            return None
        payload = json.loads(_unb64(body))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except (ValueError, json.JSONDecodeError, KeyError):
        return None
