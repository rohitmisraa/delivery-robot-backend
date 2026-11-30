"""Differential-drive kinematics shared with firmware and the JS sim.

spin == 0: arc drive from v (m/s) and e (+ is right).
spin != 0: pivot in place, v ignored, positive spin is CCW.
"""

from __future__ import annotations

from typing import Any


def clamp(value: float, lo: float, hi: float) -> float:
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value


def wheel_speeds(v: float, e: float, spin: float, cfg: dict[str, Any]) -> tuple[float, float]:
    max_v = float(cfg["MAX_V"])
    wheel_base = float(cfg["WHEEL_BASE_M"])
    k_steer = float(cfg["K_STEER"])
    if abs(spin) > 1e-9:
        half = wheel_base / 2.0
        left = -float(spin) * half
        right = float(spin) * half
    else:
        steer = float(e)
        left = float(v) * (1.0 + k_steer * steer)
        right = float(v) * (1.0 - k_steer * steer)
    return clamp(left, -max_v, max_v), clamp(right, -max_v, max_v)
