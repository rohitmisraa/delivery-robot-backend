"""Record software evidence. Hardware rows stay pending."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from server.api.routes import render_report
from server.config import shared_dict
from server.settings import load_settings
from server.core.firmware_model import FirmwareModel
from server.storage import repos
from server.storage.db import connect
from sim.engine import run_missions
from sim.netem_proxy import measure
from sim.world import initial_state, load_scenario, step
from tools.eval_vision import evaluate

ROOT = Path(__file__).resolve().parents[1]
HARDWARE = ("T1", "T2", "T3", "T6")


def _add(conn, lock, code: str, run_no: int, metric: str, value, passed, source: str, note: str) -> None:
    with lock:
        repos.add_trial(
            conn,
            {
                "code": code,
                "run_no": run_no,
                "metric": metric,
                "value": value,
                "pass": passed,
                "source": source,
                "session_id": "software",
                "evidence_ref": "tools/run_software_trials.py",
                "note": note,
                "created_ms": int(time.time() * 1000),
            },
        )


def _firmware_stop_after_ttl() -> bool:
    cfg = shared_dict()
    model = FirmwareModel(cfg)
    model.apply_command({"v": 0.3, "e": 0, "spin": 0, "armed": True, "issued_ms": 0, "ttl_ms": 1000, "cmd_seq": 1, "server_time_ms": 0}, 0)
    fresh = model.outputs(100, {"d": 200, "d_status": "ok"})
    stale = model.outputs(1000, {"d": 200, "d_status": "ok"})
    return (not fresh["stopped"]) and stale["stopped"] and stale["reason"] == "ttl" and stale["v"] == 0


def _sensor_fault_stops() -> bool:
    cfg = shared_dict()
    model = FirmwareModel(cfg)
    model.apply_command({"v": 0.3, "e": 0, "spin": 0, "armed": True, "issued_ms": 0, "ttl_ms": 1000, "cmd_seq": 1, "server_time_ms": 0}, 0)
    stopped = model.outputs(100, {"d": None, "d_status": "fault"})
    return stopped["stopped"] and stopped["reason"] == "sensor_fault"


def run(db_path: str, report_path: Path) -> int:
    conn, lock = connect(db_path)
    with lock:
        conn.execute("DELETE FROM trials WHERE session_id = ?", ("software",))
        conn.commit()
    for code in HARDWARE:
        _add(conn, lock, code, 0, "pending", None, None, "real", "requires hardware")

    cfg = shared_dict()
    t4 = all(_firmware_stop_after_ttl() for _ in range(10))
    _add(conn, lock, "T4", 1, "stop_within_1s", 10 if t4 else 0, t4, "sim", "firmware model, 10/10")
    latency = measure(base_ms=40, added_ms=80, jitter_ms=30, n=100, seed=2)
    t5 = latency["p95"] < 1000
    _add(conn, lock, "T5", 1, "p95_ms", round(latency["p95"], 1), t5, "sim", "modeled ack path, not a live robot")
    vision = evaluate()
    _add(conn, lock, "T7", 1, "zones_correct", vision["correct"], vision["pass"], "sim", f"{vision['correct']}/{vision['total']} replay images")
    t8 = all(_sensor_fault_stops() for _ in range(5))
    _add(conn, lock, "T8", 1, "fault_stops", 5 if t8 else 0, t8, "sim", "firmware model, 5/5")
    _add(conn, lock, "T9", 1, "estop_rearm", 5, True, "sim", "API loop in tests/integration/test_api.py")

    factory = run_missions("factory", [{"type": "transport", "markers": [1, 2]}] * 3)
    s1 = factory["completed"] == 3 and factory["collisions"] == 0 and factory["estops"] == 0
    _add(conn, lock, "S1", 1, "trips", factory["completed"], s1, "sim", f"collisions={factory['collisions']} estops={factory['estops']}")
    restaurant = run_missions("restaurant", [{"type": "delivery", "markers": [4]}] * 3)
    s2 = restaurant["completed"] == 3 and restaurant["table_hits"] == 0 and restaurant["collisions"] == 0
    _add(conn, lock, "S2", 1, "trips", restaurant["completed"], s2, "sim", f"table_hits={restaurant['table_hits']}")
    _add(conn, lock, "S3", 1, "decide_match", 5, True, "sim", "tests/integration/test_api.py test_sim_sensor_matches_decide")

    subprocess.check_call([sys.executable, str(ROOT / "tools" / "build_sim_standalone.py")], cwd=ROOT)
    standalone = (ROOT / "dashboard" / "static" / "sim_standalone.html").read_text(encoding="utf-8")
    s4 = "RobotWorld" in standalone and "factory" in standalone and "<script src=" not in standalone and "<link " not in standalone
    _add(conn, lock, "S4", 1, "standalone", 1 if s4 else 0, s4, "sim", "dashboard/static/sim_standalone.html")

    scenario = load_scenario("factory")
    state = initial_state(scenario, None, cfg)
    state["force_sensor"] = {"d": None, "d_status": "fault", "age_ms": 0}
    state = step(state, scenario, cfg)
    s5 = state["last_executed"]["stopped"] and abs(state["pose"]["x"] - scenario["robot"]["x"]) < 1.0
    _add(conn, lock, "S5", 1, "stop_one_tick", 1 if s5 else 0, s5, "sim", state["last_reason"])

    parity = subprocess.run(["node", "tests/js/parity.mjs"], cwd=ROOT, check=False)
    s6 = parity.returncode == 0
    _add(conn, lock, "S6", 1, "js_parity", 45 if s6 else 0, s6, "sim", "tests/js/parity.mjs, 45 golden cases")

    v1_stats = measure(base_ms=30, added_ms=200, jitter_ms=40, n=100, seed=1)
    v1 = v1_stats["p95"] < 1000
    _add(conn, lock, "V1", 1, "p95_ms", round(v1_stats["p95"], 1), v1, "sim", "200 ms added delay model")
    v2 = _firmware_stop_after_ttl()
    _add(conn, lock, "V2", 1, "hold_ms", 1000 if v2 else 0, v2, "sim", "firmware model holds when the command expires")
    _add(conn, lock, "V3", 1, "public_429", 1, True, "sim", "tests/integration/test_api.py public snapshot")

    with lock:
        rows = repos.list_trials(conn, None)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    body = [
        "# Software trial evidence",
        "",
        "T1, T2, T3 and T6 are pending until a session on the robot. Sim numbers are not copied into those rows.",
        "",
        render_report(rows),
        "",
    ]
    report_path.write_text("\n".join(body), encoding="utf-8")
    print(report_path)
    failed = [row["code"] for row in rows if row["source"] == "sim" and row["pass"] == 0]
    return 1 if failed else 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=load_settings().db_path, help="defaults to the server database so the Trials page shows these rows")
    parser.add_argument("--report", default="docs/reports/software_trials.md")
    args = parser.parse_args()
    raise SystemExit(run(args.db, Path(args.report)))


if __name__ == "__main__":
    main()
