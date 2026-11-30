"""Dead reckoning from commanded wheel speeds. Always an estimate."""

from __future__ import annotations

import math
from typing import Any

from server.core.kinematics import wheel_speeds


def wrap_angle(theta: float) -> float:
    twopi = math.tau
    theta = math.fmod(theta, twopi)
    if theta > math.pi:
        theta -= twopi
    elif theta <= -math.pi:
        theta += twopi
    return theta


def integrate_pose(
    pose: dict[str, float],
    v: float,
    e: float,
    spin: float,
    dt: float,
    cfg: dict[str, Any],
) -> dict[str, float]:
    """pose x,y in meters, theta in radians. dt in seconds."""
    left, right = wheel_speeds(v, e, spin, cfg)
    wheel_base = float(cfg["WHEEL_BASE_M"])
    linear = (left + right) / 2.0
    omega = (right - left) / wheel_base if wheel_base else 0.0
    mid = float(pose["theta"]) + omega * dt / 2.0
    return {
        "x": float(pose["x"]) + linear * math.cos(mid) * dt,
        "y": float(pose["y"]) + linear * math.sin(mid) * dt,
        "theta": wrap_angle(float(pose["theta"]) + omega * dt),
    }


def integrate_cm(
    pose_cm: dict[str, float],
    v: float,
    e: float,
    spin: float,
    dt: float,
    cfg: dict[str, Any],
) -> dict[str, float]:
    """Same integration with x,y expressed in centimetres."""
    pose_m = {
        "x": float(pose_cm["x"]) / 100.0,
        "y": float(pose_cm["y"]) / 100.0,
        "theta": float(pose_cm["theta"]),
    }
    out = integrate_pose(pose_m, v, e, spin, dt, cfg)
    return {"x": out["x"] * 100.0, "y": out["y"] * 100.0, "theta": out["theta"]}


def integrate_wheels_cm(
    pose_cm: dict[str, float],
    left: float,
    right: float,
    dt: float,
    cfg: dict[str, Any],
) -> dict[str, float]:
    """Advance a pose in centimetres from measured wheel speeds in m/s."""
    wheel_base = float(cfg["WHEEL_BASE_M"])
    linear = (left + right) / 2.0
    omega = (right - left) / wheel_base if wheel_base else 0.0
    mid = float(pose_cm["theta"]) + omega * dt / 2.0
    return {
        "x": float(pose_cm["x"]) + linear * 100.0 * math.cos(mid) * dt,
        "y": float(pose_cm["y"]) + linear * 100.0 * math.sin(mid) * dt,
        "theta": wrap_angle(float(pose_cm["theta"]) + omega * dt),
    }
