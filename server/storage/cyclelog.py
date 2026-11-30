"""One CSV row per decision cycle, rotated by UTC day."""

from __future__ import annotations

import csv
import shutil
from datetime import datetime, timezone
from pathlib import Path

COLUMNS = [
    "t_iso",
    "t_ms",
    "seq",
    "d",
    "d_status",
    "scene_age_ms",
    "zone_L",
    "zone_C",
    "zone_R",
    "marker_id",
    "marker_cx",
    "objects_json",
    "mode",
    "mission_id",
    "mission_state",
    "target_marker",
    "cmd_seq",
    "scene_seq",
    "cmd_json",
    "reason",
    "safety_flag",
    "rtt_ms",
    "server_proc_ms",
]


class CycleLogger:
    def __init__(self, directory: str) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self._day = ""
        self._handle = None
        self._writer: csv.DictWriter | None = None
        self.disabled = False

    def write(self, row: dict) -> None:
        if self.disabled:
            return
        try:
            free = shutil.disk_usage(self.directory).free
        except OSError:
            free = 1 << 40
        if free < 50 * 1024 * 1024:
            self.disabled = True
            return
        day = datetime.fromtimestamp(int(row["t_ms"]) / 1000, tz=timezone.utc).strftime("%Y%m%d")
        if day != self._day or self._writer is None:
            self._open(day)
        assert self._writer is not None
        self._writer.writerow({key: row.get(key, "") for key in COLUMNS})
        if self._handle:
            self._handle.flush()

    def _open(self, day: str) -> None:
        if self._handle:
            self._handle.close()
        path = self.directory / f"cycles-{day}.csv"
        new = not path.exists()
        self._handle = path.open("a", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._handle, fieldnames=COLUMNS)
        if new:
            self._writer.writeheader()
        self._day = day

    def close(self) -> None:
        if self._handle:
            self._handle.close()
            self._handle = None
            self._writer = None
