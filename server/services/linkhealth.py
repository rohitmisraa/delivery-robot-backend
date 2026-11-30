"""Sliding windows over sensor and frame arrivals."""

from __future__ import annotations

import math
from typing import Any


def window(samples: list[dict[str, Any]], now_ms: int, window_ms: int = 10_000) -> dict[str, float]:
    recent = [item for item in samples if now_ms - int(item["t"]) <= window_ms]
    if len(recent) < 2:
        return {"fps": 0.0, "loss": 0.0, "jitter_ms": 0.0, "count": float(len(recent))}
    span_s = (int(recent[-1]["t"]) - int(recent[0]["t"])) / 1000.0
    fps = (len(recent) - 1) / span_s if span_s > 0 else 0.0
    gaps = 0
    intervals: list[float] = []
    for prev, nxt in zip(recent, recent[1:]):
        gaps += max(0, int(nxt["seq"]) - int(prev["seq"]) - 1)
        intervals.append(float(int(nxt["t"]) - int(prev["t"])))
    loss = gaps / (gaps + len(recent) - 1)
    mean = sum(intervals) / len(intervals)
    jitter = math.sqrt(sum((item - mean) ** 2 for item in intervals) / len(intervals))
    return {"fps": fps, "loss": loss, "jitter_ms": jitter, "count": float(len(recent))}


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = int(round((pct / 100.0) * (len(ordered) - 1)))
    index = min(max(index, 0), len(ordered) - 1)
    return float(ordered[index])
