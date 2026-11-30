"""Golden input/output cases for the JS port. Python is the source."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.config import shared_dict  # noqa: E402
from server.core.deadreckon import integrate_cm  # noqa: E402
from server.core.kinematics import wheel_speeds  # noqa: E402
from server.logic.decision import DecideCtx, decide  # noqa: E402
from server.logic.missions import advance, make_mission  # noqa: E402
from server.logic.scoring import zone_score  # noqa: E402
from sim.world import initial_state, load_scenario, step  # noqa: E402

OUT = ROOT / "tests" / "vectors" / "golden.json"


def decide_case(inputs: dict, ctx: dict | None = None) -> dict:
    command, new_ctx = decide(inputs, DecideCtx.from_dict(ctx))
    return {
        "fn": "decide",
        "inputs": inputs,
        "ctx": DecideCtx.from_dict(ctx).to_dict(),
        "command": command.to_dict(),
        "ctx_out": new_ctx.to_dict(),
    }


def main() -> None:
    cfg = shared_dict()
    cases: list[dict] = []
    rng = random.Random(7)
    for index in range(30):
        distance = rng.choice([None, rng.uniform(5, 250)])
        status = "ok" if distance is not None else rng.choice(["far", "fault"])
        if rng.random() < 0.15:
            status = "fault"
        scene = {
            "age_ms": rng.choice([0, 0, 50, 5000]),
            "zones": {name: round(rng.random(), 4) for name in ("L", "C", "R")},
            "marker": None
            if rng.random() < 0.4
            else {"id": rng.choice([0, 1, 2, 4]), "cx": round(rng.random(), 4), "dist_cm": round(rng.uniform(10, 300), 2)},
            "markers": [],
            "quality_flag": rng.random() < 0.1,
        }
        if scene["marker"]:
            scene["markers"] = [scene["marker"]]
        phase = rng.choice(["idle", "moving", "searching", "dwelling", "returning"])
        inputs = {
            "sensor": {"d": distance, "d_status": status, "age_ms": rng.choice([0, 0, 50, 1000])},
            "scene": None if rng.random() < 0.1 else scene,
            "mode": {
                "mode": rng.choice(["auto", "auto", "manual", "estop"]),
                "armed": rng.random() > 0.1,
                "manual_v": round(rng.uniform(-1, 1), 3),
                "manual_spin": round(rng.uniform(-2, 2), 3),
                "manual_age_ms": rng.choice([0, 100, 5000]),
            },
            "mission": {
                "active": phase != "idle",
                "phase": phase,
                "target_marker": rng.choice([0, 1, 2, 4]),
            },
            "now_ms": 1000 * index,
            "cfg": cfg,
        }
        ctx = {
            "avoid_latched": rng.random() < 0.3,
            "avoid_side": rng.choice(["L", "R", ""]),
            "avoid_hold_until_ms": 1000 * index + rng.choice([0, 600]),
            "clear_since_ms": rng.choice([-1, 0, 400]),
            "last_e": round(rng.uniform(-1, 1), 3),
        }
        cases.append(decide_case(inputs, ctx))

    mission = make_mission("transport", [1, 2], 0, mission_id="vec", cfg=cfg)
    snap_seq = [
        {"marker": None, "confirm": False},
        {"marker": {"id": 1, "cx": 0.5, "dist_cm": 20}, "confirm": False},
        {"marker": {"id": 1, "cx": 0.5, "dist_cm": 20}, "confirm": False},
        {"marker": {"id": 1, "cx": 0.5, "dist_cm": 20}, "confirm": False},
        {"marker": {"id": 1, "cx": 0.5, "dist_cm": 20}, "confirm": True},
    ]
    now = 0
    for snap in snap_seq:
        now += 100
        nxt, events = advance(mission, snap, 100, now, cfg)
        cases.append({"fn": "advance", "mission": mission, "snap": snap, "dt_ms": 100, "now_ms": now, "cfg": cfg, "mission_out": nxt, "events": events})
        mission = nxt

    for kind, marks, loop in (("goto", [1, 2], False), ("goto", [4], True), ("transport", [1, 2], False), ("delivery", [4], False), ("patrol", [1, 2], False)):
        built = make_mission(kind, marks, 0, mission_id="mk", cfg=cfg, loop=loop)
        cases.append({"fn": "make_mission", "type": kind, "markers": marks, "loop": loop, "mission": built})

    for spin, steer, speed in ((0.0, 0.4, 0.3), (0.8, 0.0, 0.0), (-0.5, 0.0, 0.2)):
        left, right = wheel_speeds(speed, steer, spin, cfg)
        pose = integrate_cm({"x": 10.0, "y": 20.0, "theta": 0.2}, speed, steer, spin, 0.1, cfg)
        cases.append(
            {
                "fn": "motion",
                "v": speed,
                "e": steer,
                "spin": spin,
                "cfg": cfg,
                "wheels": [left, right],
                "pose": pose,
            }
        )
    cases.append({"fn": "score", "edge": 0.2, "yolo": 0.9, "edge_w": 0.8, "score": zone_score(0.2, 0.9, 0.8)})

    scenario = load_scenario("factory")
    state = initial_state(scenario, make_mission("delivery", [1], 0, mission_id="simvec", cfg=cfg), cfg)
    poses = []
    for _ in range(12):
        state = step(state, scenario, cfg)
        poses.append(
            {
                "x": state["pose"]["x"],
                "y": state["pose"]["y"],
                "theta": state["pose"]["theta"],
                "reason": state["last_reason"],
                "phase": state["mission"]["phase"],
            }
        )
    cases.append({"fn": "world", "scenario": "factory", "steps": poses})

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"cases": cases}, indent=2), encoding="utf-8")
    print(f"wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
