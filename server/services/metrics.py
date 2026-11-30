"""Tiny Prometheus text exporter."""

from __future__ import annotations

import threading


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.counters: dict[str, float] = {}

    def inc(self, name: str, amount: float = 1.0) -> None:
        with self._lock:
            self.counters[name] = self.counters.get(name, 0.0) + amount

    def set(self, name: str, value: float) -> None:
        with self._lock:
            self.counters[name] = float(value)

    def render(self) -> str:
        with self._lock:
            items = sorted(self.counters.items())
        lines = [f"# TYPE {name} gauge\n{name} {value}" for name, value in items]
        return ("\n".join(lines) + "\n") if lines else "\n"
