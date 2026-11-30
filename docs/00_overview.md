# Overview

A two-ESP32 robot (motor + ultrasonic board, camera board) reports to a Flask server.
The server runs vision and the decision function and serves the operator dashboard.
The same HTTP contract is the app plane for a future phone client.

Authority and the safety split are unchanged:

1. Firmware safety wins: Wi-Fi loss, stale command, distance fault, `d <= STOP_CM`, e-stop latch.
2. Server mode wins next: estop over manual over auto.
3. `decide()` output applies only in auto, and only when the firmware has accepted the command.

The camera board is uplink only. Commands ride back on the motor board's `/sensor`
response, or on `WSS /ws/device` in the VPS deployment. See `docs/11_decisions.md`
for the reconciled command, clock and mission rules.

## Planes

- Control: robot ↔ server. Sensor at 10 Hz, frames at about 5 Hz.
- Operator: browser ↔ server. WebSocket telemetry and the REST API.
- App: any other client ↔ the same REST API.

## Clocks

- Vision: about 5 fps, fire-and-forget JPEG.
- Sensor and command: 10 Hz.
- Motor PWM: 50 Hz on the motor board.
- Safety: every motor tick, highest priority.
- Time authority: the server. Firmware stores an EWMA offset and judges command TTL
  against `issued_ms` on that corrected clock.
