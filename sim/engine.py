"""Run a scenario until its missions finish. Used by acceptance tests and sim_robot."""

from __future__ import annotations

import copy
from typing import Any

from server.config import shared_dict
from server.logic.missions import make_mission
from sim.world import initial_state, load_scenario, step


def run_missions(
    scenario_name: str,
    specs: list[dict[str, Any]],
    max_trip_s: float = 60.0,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = cfg or shared_dict()
    scenario = load_scenario(scenario_name)
    state: dict[str, Any] | None = None
    trips: list[dict[str, Any]] = []
    for index, spec in enumerate(specs):
        now = 0 if state is None else int(state["now_ms"])
        mission = make_mission(
            spec["type"],
            list(spec["markers"]),
            now,
            dwell_ms=spec.get("dwell_ms"),
            mission_id=spec.get("id") or f"{scenario_name}-{index}",
            cfg=cfg,
        )
        if state is None:
            state = initial_state(scenario, mission, cfg)
        else:
            state = copy.deepcopy(state)
            state["mission"] = mission
        start_t = float(state["t_s"])
        ticks = int(max_trip_s * 1000 / int(state["dt_ms"]))
        finished = False
        phase = mission["phase"]
        for _ in range(ticks):
            state = step(state, scenario, cfg)
            phase = state["mission"]["phase"]
            if phase == "done":
                finished = True
                break
            if phase in {"failed", "cancelled", "halted"}:
                break
        trips.append(
            {
                "done": finished,
                "seconds": float(state["t_s"]) - start_t,
                "phase": phase,
                "result": state["mission"].get("result") or "",
                "last_reason": state.get("last_reason") or "",
                "pose": dict(state["pose"]),
            }
        )
        if not finished:
            break
    assert state is not None
    return {
        "trips": trips,
        "collisions": int(state["collisions"]),
        "table_hits": int(state["table_hits"]),
        "estops": int(state["estops"]),
        "stops": int(state["stops"]),
        "min_clearance": float(state["min_clearance"]),
        "pose": dict(state["pose"]),
        "completed": sum(1 for trip in trips if trip["done"]),
    }
