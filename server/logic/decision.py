"""decide(inputs, ctx) -> (command, ctx'). No clock, no globals."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from server.config import shared_dict


def clamp(value: float, lo: float, hi: float) -> float:
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value


HOLD_PHASES = {
    "dwelling",
    "awaiting_confirm",
    "paused",
    "halted",
    "done",
    "cancelled",
    "failed",
    "idle_hold",
}
MOVING_PHASES = {"moving", "searching", "returning", "assigned"}


@dataclass(frozen=True)
class DecideCtx:
    avoid_latched: bool = False
    avoid_side: str = ""
    avoid_hold_until_ms: int = 0
    clear_since_ms: int = -1
    last_e: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "avoid_latched": bool(self.avoid_latched),
            "avoid_side": self.avoid_side,
            "avoid_hold_until_ms": int(self.avoid_hold_until_ms),
            "clear_since_ms": int(self.clear_since_ms),
            "last_e": float(f"{float(self.last_e):.6f}"),
        }

    @staticmethod
    def from_dict(raw: dict[str, Any] | None) -> "DecideCtx":
        data = raw or {}
        clear = data.get("clear_since_ms", -1)
        return DecideCtx(
            avoid_latched=bool(data.get("avoid_latched", False)),
            avoid_side=str(data.get("avoid_side") or ""),
            avoid_hold_until_ms=int(data.get("avoid_hold_until_ms") or 0),
            clear_since_ms=int(-1 if clear is None else clear),
            last_e=float(data.get("last_e") or 0.0),
        )


@dataclass(frozen=True)
class Command:
    v: float
    e: float
    spin: float
    mode: str
    ttl_ms: int
    safety_flag: str
    reason: str
    armed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "v": float(f"{float(self.v):.6f}"),
            "e": float(f"{float(self.e):.6f}"),
            "spin": float(f"{float(self.spin):.6f}"),
            "mode": self.mode,
            "ttl_ms": int(self.ttl_ms),
            "safety_flag": self.safety_flag,
            "reason": self.reason,
            "armed": bool(self.armed),
        }


def _merged_cfg(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = shared_dict()
    if raw:
        cfg.update(raw)
    return cfg


def _zones(scene: dict[str, Any] | None) -> tuple[float, float, float] | None:
    if not scene:
        return None
    zones = scene.get("zones") or {}
    try:
        return float(zones["L"]), float(zones["C"]), float(zones["R"])
    except (KeyError, TypeError, ValueError):
        return None


def _scene_fresh(scene: dict[str, Any] | None, scene_stale_ms: int) -> bool:
    if scene is None or _zones(scene) is None:
        return False
    return int(scene.get("age_ms") or 0) <= scene_stale_ms


def _freer(left: float, right: float) -> str:
    return "L" if left <= right else "R"


def select_marker(scene: dict[str, Any] | None, target: Any) -> dict[str, Any] | None:
    """Pick the mission target when it is visible, otherwise the most centered marker."""
    if not scene:
        return None
    pool = scene.get("markers")
    if not pool:
        one = scene.get("marker")
        pool = [one] if one else []
    pool = [item for item in pool if item]
    if not pool:
        return None
    if target is not None:
        for item in pool:
            try:
                if int(item.get("id")) == int(target):
                    return item
            except (TypeError, ValueError):
                continue
        return None
    return min(pool, key=lambda item: abs(float(item.get("cx", 0.5)) - 0.5))


def _marker(scene: dict[str, Any] | None, target: Any) -> dict[str, Any] | None:
    return select_marker(scene, target)


def _marker_steer(marker: dict[str, Any] | None, k_target: float) -> float | None:
    if marker is None:
        return None
    cx = float(marker.get("cx", 0.5))
    return clamp(k_target * (cx - 0.5) * 2.0, -1.0, 1.0)


def _approach_speed(marker: dict[str, Any] | None, cfg: dict[str, Any], cap: float) -> float:
    max_v = float(cfg["MAX_V"])
    slow_v = float(cfg["SLOW_FACTOR"]) * max_v
    arrive = float(cfg["ARRIVE_CM"])
    slow_cm = float(cfg["SLOW_CM"])
    if marker is None or marker.get("dist_cm") is None:
        speed = max_v
    else:
        dist = float(marker["dist_cm"])
        if dist <= arrive:
            speed = slow_v
        else:
            span = max(slow_cm - arrive, 1.0)
            mix = clamp((dist - arrive) / span, 0.0, 1.0)
            speed = slow_v + (max_v - slow_v) * mix
    return min(speed, cap)


def _stop(mode: str, armed: bool, ttl: int, reason: str, flag: str) -> Command:
    return Command(0.0, 0.0, 0.0, mode, ttl, flag, reason, armed)


def decide(inputs: dict[str, Any], ctx: DecideCtx | dict[str, Any] | None = None) -> tuple[Command, DecideCtx]:
    if not isinstance(ctx, DecideCtx):
        ctx = DecideCtx.from_dict(ctx if isinstance(ctx, dict) else None)
    cfg = _merged_cfg(inputs.get("cfg"))
    sensor = inputs.get("sensor") or {}
    scene = inputs.get("scene")
    mode_in = inputs.get("mode") or {}
    mission = inputs.get("mission") or {}
    now = int(inputs.get("now_ms") or 0)

    mode = str(mode_in.get("mode") or "manual")
    armed = bool(mode_in.get("armed", True))
    ttl = int(cfg["CMD_TTL_MS"])
    max_v = float(cfg["MAX_V"])
    max_spin = float(cfg["MAX_SPIN"])
    slow_v = float(cfg["SLOW_FACTOR"]) * max_v
    stop_cm = float(cfg["STOP_CM"])
    slow_cm = float(cfg["SLOW_CM"])

    def finish(cmd: Command, new_ctx: DecideCtx) -> tuple[Command, DecideCtx]:
        keep = {
            "R1_ESTOP",
            "R2_DIST_FAULT",
            "R2_DIST_STALE",
            "R3_DEADMAN",
            "R5_STOP_SPIN",
            "R_HOLD",
            "R9_SEARCH",
        }
        if abs(cmd.spin) < 1e-12 and cmd.reason not in keep:
            new_ctx = replace(new_ctx, last_e=float(cmd.e))
        return cmd, new_ctx

    if mode == "estop" or not armed:
        return finish(_stop("estop", False, ttl, "R1_ESTOP", "estop"), ctx)

    d_status = str(sensor.get("d_status") or "fault")
    age_raw = sensor.get("age_ms")
    age = 10**9 if age_raw is None else int(age_raw)
    d_raw = sensor.get("d")
    distance = None if d_raw is None else float(d_raw)

    if d_status == "fault" or age > int(cfg["DIST_STALE_MS"]):
        reason = "R2_DIST_FAULT" if d_status == "fault" else "R2_DIST_STALE"
        flag = "dist_fault" if d_status == "fault" else "dist_stale"
        return finish(_stop(mode, True, ttl, reason, flag), ctx)

    if mode == "manual":
        manual_raw = mode_in.get("manual_age_ms")
        manual_age = 10**9 if manual_raw is None else int(manual_raw)
        if manual_age > int(cfg["MANUAL_TTL_MS"]):
            return finish(_stop("manual", True, ttl, "R3_DEADMAN", "manual_timeout"), ctx)
        manual_v = clamp(float(mode_in.get("manual_v") or 0.0), -max_v, max_v)
        manual_spin = clamp(float(mode_in.get("manual_spin") or 0.0), -max_spin, max_spin)
        return finish(Command(manual_v, 0.0, manual_spin, "manual", ttl, "", "R3_MANUAL", True), ctx)

    fresh = _scene_fresh(scene, int(cfg["SCENE_STALE_MS"]))
    zones = _zones(scene) if fresh else None
    close = d_status == "ok" and distance is not None and distance <= stop_cm
    if close:
        spin = 0.0
        if zones is not None:
            side = _freer(zones[0], zones[2])
            spin = float(cfg["AVOID_SPIN"]) if side == "L" else -float(cfg["AVOID_SPIN"])
            spin = clamp(spin, -max_spin, max_spin)
        return finish(Command(0.0, 0.0, spin, mode, ttl, "stop_zone", "R5_STOP_SPIN", True), ctx)

    quality = bool(scene.get("quality_flag")) if isinstance(scene, dict) else False
    if not fresh or quality:
        reason = "R4_QUALITY" if quality and fresh else "R4_SCENE_STALE"
        flag = "quality" if reason == "R4_QUALITY" else "scene_stale"
        steer = clamp(ctx.last_e, -1.0, 1.0)
        return finish(Command(slow_v, steer, 0.0, mode, ttl, flag, reason, True), ctx)

    assert zones is not None
    zone_l, zone_c, zone_r = zones
    new_ctx = ctx
    if ctx.avoid_latched:
        if zone_c < float(cfg["CENTER_CLEAR"]):
            if ctx.clear_since_ms < 0:
                new_ctx = replace(new_ctx, clear_since_ms=now)
        elif ctx.clear_since_ms >= 0:
            new_ctx = replace(new_ctx, clear_since_ms=-1)

    hold_ms = int(cfg["AVOID_HOLD_MS"])
    if new_ctx.avoid_latched:
        clear_for = now - new_ctx.clear_since_ms if new_ctx.clear_since_ms >= 0 else -1
        released = now >= new_ctx.avoid_hold_until_ms and clear_for >= hold_ms
        if released:
            new_ctx = replace(
                new_ctx,
                avoid_latched=False,
                avoid_side="",
                clear_since_ms=-1,
                avoid_hold_until_ms=0,
            )

    if (not new_ctx.avoid_latched) and zone_c >= float(cfg["ZONE_BLOCKED"]):
        new_ctx = replace(
            new_ctx,
            avoid_latched=True,
            avoid_side=_freer(zone_l, zone_r),
            avoid_hold_until_ms=now + hold_ms,
            clear_since_ms=-1,
        )

    if new_ctx.avoid_latched:
        side = new_ctx.avoid_side or _freer(zone_l, zone_r)
        steer = -float(cfg["AVOID_STEER"]) if side == "L" else float(cfg["AVOID_STEER"])
        steer = clamp(steer, -1.0, 1.0)
        return finish(Command(slow_v, steer, 0.0, mode, ttl, "avoid", "R6_AVOID", True), new_ctx)

    active = bool(mission.get("active"))
    phase = str(mission.get("phase") or "idle")
    target = mission.get("target_marker") if active else None
    # Cruise may steer at any visible marker. Tracking requires the target id.
    cruise_marker = _marker(scene, None)
    track_marker = _marker(scene, target) if active else None

    if active and phase in HOLD_PHASES:
        return finish(_stop(mode, True, ttl, "R_HOLD", "hold"), new_ctx)

    speed_cap = max_v
    capped = False
    near = d_status == "ok" and distance is not None and distance <= slow_cm
    if d_status == "far" or near:
        speed_cap = slow_v
        capped = True

    if active and phase in MOVING_PHASES:
        if track_marker is not None:
            steer = _marker_steer(track_marker, float(cfg["K_TARGET"])) or 0.0
            speed = _approach_speed(track_marker, cfg, speed_cap)
            reason = "R7_SLOW" if capped else "R8_TRACK"
            flag = "slow" if capped else ""
            return finish(Command(speed, steer, 0.0, mode, ttl, flag, reason, True), new_ctx)
        spin = clamp(float(cfg["SEARCH_SPIN"]), -max_spin, max_spin)
        return finish(Command(0.0, 0.0, spin, mode, ttl, "", "R9_SEARCH", True), new_ctx)

    steer = _marker_steer(cruise_marker, float(cfg["K_TARGET"])) or 0.0
    reason = "R7_SLOW" if capped else "R9_CRUISE"
    flag = "slow" if capped else ""
    return finish(Command(speed_cap, steer, 0.0, mode, ttl, flag, reason, True), new_ctx)


def decide_from_dict(payload: dict[str, Any]) -> dict[str, Any]:
    command, ctx = decide(payload["inputs"], payload.get("ctx"))
    return {"command": command.to_dict(), "ctx": ctx.to_dict()}
