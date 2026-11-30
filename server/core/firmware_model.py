"""Tier-A safety model of the motor board, used by the sim and by T4/T8/V2.

This is the contract the firmware implements. It is not a second driving policy.
"""

from __future__ import annotations

from typing import Any


class FirmwareModel:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.offset_ms = 0.0
        self.cmd: dict[str, Any] | None = None
        self.estop = False
        self.wifi_lost_since: int | None = None
        self.ack_seq = 0
        self.none_since: int | None = None

    def observe_time(self, server_time_ms: int, local_ms: int) -> None:
        sample = int(server_time_ms) - int(local_ms)
        self.offset_ms = 0.9 * self.offset_ms + 0.1 * sample

    def apply_command(self, cmd: dict[str, Any], local_ms: int) -> None:
        if "server_time_ms" in cmd:
            self.observe_time(int(cmd["server_time_ms"]), local_ms)
        self.cmd = dict(cmd)
        if cmd.get("armed", True):
            self.estop = False
        else:
            self.estop = True
        if "cmd_seq" in cmd:
            self.ack_seq = int(cmd["cmd_seq"])

    def classify_echo(self, echo_ok: bool, local_ms: int) -> str:
        """Map a raw ultrasonic result to d_status. Timeout is far until NONE_FAULT_MS."""
        if echo_ok:
            self.none_since = None
            return "ok"
        if self.none_since is None:
            self.none_since = int(local_ms)
        if int(local_ms) - int(self.none_since) >= int(self.cfg["NONE_FAULT_MS"]):
            return "fault"
        return "far"

    def outputs(self, local_ms: int, sensor: dict[str, Any], wifi_ok: bool = True) -> dict[str, Any]:
        stopped = {"v": 0.0, "e": 0.0, "spin": 0.0, "stopped": True, "reason": "stop"}
        if self.estop or not (self.cmd or {}).get("armed", True):
            stopped["reason"] = "estop"
            return stopped
        if not wifi_ok:
            if self.wifi_lost_since is None:
                self.wifi_lost_since = int(local_ms)
            if int(local_ms) - int(self.wifi_lost_since) > 1000:
                stopped["reason"] = "wifi"
                return stopped
        else:
            self.wifi_lost_since = None
        if self.cmd is None:
            stopped["reason"] = "no_command"
            return stopped
        corrected = int(local_ms) + self.offset_ms
        issued = int(self.cmd.get("issued_ms") or 0)
        ttl = int(self.cmd.get("ttl_ms") or self.cfg["CMD_TTL_MS"])
        if corrected - issued >= ttl:
            stopped["reason"] = "ttl"
            return stopped
        status = str(sensor.get("d_status") or "ok")
        if status == "fault":
            stopped["reason"] = "sensor_fault"
            return stopped
        speed = float(self.cmd.get("v") or 0.0)
        steer = float(self.cmd.get("e") or 0.0)
        spin = float(self.cmd.get("spin") or 0.0)
        distance = sensor.get("d")
        if status == "ok" and distance is not None and float(distance) <= float(self.cfg["STOP_CM"]):
            if abs(spin) < 1e-9 and speed > 0:
                speed = 0.0
        moving = abs(speed) > 1e-9 or abs(spin) > 1e-9
        return {
            "v": speed,
            "e": steer,
            "spin": spin,
            "stopped": not moving,
            "reason": "execute" if moving else "idle",
        }
