"""Depth-1 vision thread. The newest frame replaces anything not yet processed."""

from __future__ import annotations

import threading
from typing import Any, Callable

from server.vision.annotate import annotate
from server.vision.pipeline import decode_jpeg, encode_jpeg, process_image


class VisionWorker:
    def __init__(self, detector: Any, cfg: dict[str, Any], on_scene: Callable[[dict[str, Any], bytes, int], None]) -> None:
        self.detector = detector
        self.cfg = cfg
        self.on_scene = on_scene
        self._cond = threading.Condition()
        self._pending: tuple[bytes, int] | None = None
        self._stop = False
        self.thread: threading.Thread | None = None
        self.degraded = getattr(detector, "name", "none") != "yolov8n"
        self.processed = 0
        self.errors = 0

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, name="vision", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        if self.thread:
            self.thread.join(timeout=2)

    def submit(self, jpeg: bytes, seq: int) -> None:
        with self._cond:
            self._pending = (jpeg, seq)
            self._cond.notify()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while self._pending is None and not self._stop:
                    self._cond.wait(timeout=0.5)
                if self._stop and self._pending is None:
                    return
                payload, seq = self._pending
                self._pending = None
            try:
                image = decode_jpeg(payload)
                result = process_image(image, seq, self.detector, self.cfg)
                drawn = annotate(result["frame"], result["scene"])
                jpeg = encode_jpeg(drawn)
                self.on_scene(result["scene"], jpeg, seq)
                self.processed += 1
            except Exception:
                self.errors += 1
