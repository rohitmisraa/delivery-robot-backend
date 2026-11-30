"""Re-run decide() over a cycle CSV and report reason mismatches."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from server.config import shared_dict
from server.logic.decision import DecideCtx, decide


def replay(path: Path) -> dict[str, int]:
    cfg = shared_dict()
    ctx = DecideCtx()
    checked = 0
    mismatched = 0
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            marker = None
            if row.get("marker_id"):
                marker = {"id": int(float(row["marker_id"])), "cx": float(row.get("marker_cx") or 0.5), "dist_cm": 80}
            zones = {
                "L": float(row["zone_L"] or 0),
                "C": float(row["zone_C"] or 0),
                "R": float(row["zone_R"] or 0),
            }
            distance = None if row.get("d") in ("", None) else float(row["d"])
            inputs = {
                "sensor": {"d": distance, "d_status": row.get("d_status") or "ok", "age_ms": 0},
                "scene": {"age_ms": int(float(row.get("scene_age_ms") or 0)), "zones": zones, "marker": marker, "quality_flag": False},
                "mode": {
                    "mode": "auto" if row.get("mode") != "manual" else "manual",
                    "armed": True,
                    "manual_v": 0,
                    "manual_spin": 0,
                    "manual_age_ms": 0,
                },
                "mission": {
                    "active": bool(row.get("mission_id")),
                    "phase": row.get("mission_state") or "idle",
                    "target_marker": int(float(row["target_marker"])) if row.get("target_marker") else None,
                },
                "now_ms": int(float(row.get("t_ms") or 0)),
                "cfg": cfg,
            }
            command, ctx = decide(inputs, ctx)
            checked += 1
            if row.get("reason") and command.reason != row["reason"]:
                mismatched += 1
    return {"checked": checked, "mismatched": mismatched}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    args = parser.parse_args()
    print(replay(Path(args.csv)))


if __name__ == "__main__":
    main()
