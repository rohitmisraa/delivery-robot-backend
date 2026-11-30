# Architecture

## Processes

- `firmware_motor/` ESP32: ultrasonic task, network task, 50 Hz motor loop, safety FSM.
- `firmware_cam/` ESP32-CAM: capture and `/frame` (or device WS) client. No commands.
- `server/` Flask app: HTTP, WebSocket, vision worker thread, housekeeping thread.
- `dashboard/` Jinja pages, Tailwind CSS, Alpine.js. The sim page can also be built
  as a single file with no server.

One Python process. In-memory state is guarded by a lock. SQLite is WAL mode with
one writer lock. If the database is busy, cycle rows still go to CSV.

## Threads

- Request threads. `decide()` runs inside the sensor handler. It is pure and fast.
- Vision worker. Queue depth 1. The newest frame replaces an unprocessed one.
- Housekeeping, 1 Hz: link windows, device offline, manual deadman, mission timers,
  telemetry tick, retention.
- Each operator WebSocket has its own bounded queue. A slow browser cannot stall `/sensor`.

## Modules

- `server/config.py` shared constants. `server/settings.py` environment.
- `server/logic/decision.py`, `scoring.py`, `missions.py` pure logic.
- `server/core/kinematics.py`, `deadreckon.py`, `firmware_model.py` shared motion model.
- `server/vision/` ONNX YOLOv8n, Canny, ArUco. Missing model degrades to edges + markers.
- `server/auth/` device tokens, operator sessions, API keys, rate limits.
- `server/storage/` SQLite migrations, cycle CSV, trials, incidents.
- `sim/` scenarios, headless world, `sim_robot.py`, latency proxy.

## State

Latest frame, scene and sensor, each with a server receive time. Mode and armed flag.
Mission. Per-device presence, firmware version and config hash. Link and latency windows.
Last decision, including `reason` and context, for the dashboard "why" panel.

## Logging

One CSV row per decision cycle: time, seq, distance, `d_status`, zones, marker, mode,
mission, `cmd_seq`, `scene_seq`, `reason`, `safety_flag`, rtt, server processing time.
Daily rotation under `logs/`.
