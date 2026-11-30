"""Optional webhook. Failures are swallowed so a dead hook cannot stop the robot."""

from __future__ import annotations

import json
import threading
import urllib.request


class Alerts:
    def __init__(self, url: str) -> None:
        self.url = url
        self.sent: list[dict] = []

    def emit(self, kind: str, detail: dict) -> None:
        payload = {"kind": kind, "detail": detail}
        self.sent.append(payload)
        if not self.url:
            return

        def _send() -> None:
            try:
                data = json.dumps(payload).encode()
                req = urllib.request.Request(self.url, data=data, headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=2).read()
            except Exception:
                return

        threading.Thread(target=_send, daemon=True).start()
