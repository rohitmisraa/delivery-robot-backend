"""Headless robot. Posts synthetic /sensor traffic, or just runs the scenario."""

from __future__ import annotations

import argparse
import json
import time
import urllib.request

from server.config import CONFIG_HASH, shared_dict
from sim.engine import run_missions
from sim.world import initial_state, load_scenario, sense, step


def run_local(scenario: str, count: int) -> dict:
    spec = {"type": "delivery", "markers": [4]} if scenario == "restaurant" else {"type": "transport", "markers": [1, 2]}
    return run_missions(scenario, [spec] * count)


def drive_server(url: str, token: str, scenario_name: str, seconds: float) -> None:
    cfg = shared_dict()
    scenario = load_scenario(scenario_name)
    spec_type = "delivery" if scenario_name == "restaurant" else "transport"
    markers = [4] if scenario_name == "restaurant" else [1, 2]
    from server.logic.missions import make_mission

    mission = make_mission(spec_type, markers, 0, mission_id="sim-robot", cfg=cfg)
    state = initial_state(scenario, mission, cfg)
    deadline = time.time() + seconds
    while time.time() < deadline:
        sensed = sense(state["pose"], scenario, state["t_s"], cfg)
        body = {
            "seq": int(state["cmd_seq"]) + 1,
            "d": sensed["sensor"]["d"],
            "d_status": sensed["sensor"]["d_status"],
            "ack_seq": int(state["cmd_seq"]),
            "cfg": CONFIG_HASH,
            "fw": "sim-robot",
            "scene": sensed["scene"],
        }
        request = urllib.request.Request(
            url.rstrip("/") + "/sensor",
            data=json.dumps(body).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Proto-Version": "1",
            },
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode())
        command = payload["data"]
        state["cmd_seq"] = int(command["cmd_seq"])
        state = step(state, scenario, cfg)
        print(command["reason"], state["mission"]["phase"], flush=True)
        if state["mission"]["phase"] in {"done", "failed", "halted"}:
            break
        time.sleep(0.1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="factory")
    parser.add_argument("--missions", type=int, default=1)
    parser.add_argument("--url", default="")
    parser.add_argument("--token", default="")
    parser.add_argument("--seconds", type=float, default=70)
    args = parser.parse_args()
    if args.url and args.token:
        drive_server(args.url, args.token, args.scenario, args.seconds)
        return
    result = run_local(args.scenario, args.missions)
    print(json.dumps({"completed": result["completed"], "collisions": result["collisions"], "estops": result["estops"]}))


if __name__ == "__main__":
    main()
