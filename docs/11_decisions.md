# Decision log — spec reconciliation (Gate 0)

This file is the authority when it disagrees with `00_master_plan.md` or docs 01–10.
Those docs were patched where the contract itself changed (03, 04, 05, 06, 08, plus the
overview and architecture). Anything not listed here still stands.

Stack change, confirmed: the backend is **Flask**, not FastAPI. The dashboard is Jinja
templates styled with Tailwind, with Alpine.js, HTMX and uPlot. WebSockets use Flask-Sock.
Validation models are pydantic v2. The OpenAPI document is served at `/api/docs`.

## D1. Spin is rad/s, and one kinematics function owns it

`spin == 0` means arc drive from `v` (m/s) and `e` (dimensionless, + is right):

```
vL = v * (1 + K_STEER * e)
vR = v * (1 - K_STEER * e)
```

`spin != 0` means pivot in place. `v` is ignored. Positive spin is CCW:

```
vL = -spin * (WHEEL_BASE_M / 2)
vR =  spin * (WHEEL_BASE_M / 2)
```

Both wheel speeds are clamped to ±MAX_V. The same function lives in
`server/core/kinematics.py`, `dashboard/static/js/logic.js` and the motor firmware.
`WHEEL_BASE_M` is a shared config key (default 0.18 m).

## D2. Command identity and the latency chain

Every command carries `cmd_seq`, `scene_seq` and `issued_ms` (server clock).
The motor board stores the `cmd_seq` it actually applied and sends that back as `ack_seq`
on the next `/sensor` post. It must not echo its own request `seq`.

Latency (T5) is `ack receive time − scene receive time` on the server clock, joined by
`scene_seq`. The camera reads `X-Server-Time` on the `/frame` response and may send
`capture_ms` so capture-to-motor can be reconstructed as well.

## D3. E-stop latch is owned by the server

`POST /api/v1/estop` latches. `POST /api/v1/mode` and `POST /api/v1/manual` return
`409 ESTOP_LATCHED` while the latch is set. The only clear is `POST /api/v1/rearm`
with `{"confirm": true}`. Rearm lands in **manual**, not auto, and the active mission
returns to IDLE.

The firmware latch clears only when a command arrives with `armed: true`. A response
whose mode is merely not `"estop"` must not clear it. After rearm the server sends
`armed: true`.

## D4. Distance status is explicit

Clarification on evaluation order: a fresh reading with `d <= STOP_CM` is rule 4
inside `decide()`, ahead of the stale-scene slowdown. Otherwise a missing camera
would command forward motion inside the stop distance. `d_status=far` only caps
speed (`SLOW_FACTOR * MAX_V`) and then defers to marker tracking, search or cruise.
It does not force the robot to drive forward when the goal is behind it.

## D4b. Distance status values

`/sensor` sends `d` (cm or null) and `d_status`:

| d_status | Meaning | Decision |
|----------|---------|----------|
| ok | Echo received | Use `d` |
| far | Timeout, nothing within MAX_RANGE_CM, shorter than NONE_FAULT_MS | Cap speed at SLOW_FACTOR * MAX_V, still use vision |
| fault | Continuous timeout longer than NONE_FAULT_MS (default 500) | STOP |

`d is null` alone is not a fault.

## D5. TTL uses the corrected clock

The firmware keeps `clock_offset_ms` as an EWMA of `server_time_ms - local_ms`.
A command is stale when `(now_ms + clock_offset_ms) - issued_ms > ttl_ms`.
Comparing only against local `millis()` is not enough on a VPS path.

## D6. One pair of zone thresholds

`ZONE_BLOCKED` (0.50) starts an avoid. `CENTER_CLEAR` (0.40) is the release level.
After an avoid starts, the chosen side stays latched until the center zone has been
**below** `CENTER_CLEAR` for a continuous `AVOID_HOLD_MS` and the minimum hold has
elapsed. The two constants are not interchangeable.

Zone score, shared by vision and the sim:

```
score = clamp(max(edge_frac, EDGE_W * yolo_frac), 0, 1)
```

`person` boxes are weighted by `PERSON_CLASS_W` before `yolo_frac` is taken.

## D7. decide() carries an explicit context

```
decide(inputs, ctx) -> (command, ctx')
```

`ctx` holds the avoid latch, the clear-timer, and the last steering value used when
the scene goes stale ("keep heading"). It is an immutable value. Callers (server,
sim, tests) own it. Nothing inside `decide` reads a clock or a global.

## D8. Device transport

LAN: HTTP with `HTTPClient.setReuse(true)`. A fresh TLS handshake per 10 Hz post will
not hold the command loop.

VPS: `WSS /ws/device` is the production path, not a reserved idea. The firmware stores
the root CA in `config.h` and syncs NTP before validating the certificate. The HTTP
contract and the WS contract use the same JSON bodies.

## D9. What missions mean without a map or a gripper

- Return = drive to the marker `HOME_MARKER_ID`.
- Pick / "loaded" = a `wait_confirm` step. The robot holds until the operator sends confirm.
- Delivery dwell = a `wait_dwell` step of `MISSION_DWELL_MS`.
- Arrival = target marker centered (`|cx - 0.5| <= MARKER_CENTER_TOL`) and
  `dist_cm <= ARRIVE_CM` for `ARRIVE_HOLD_FRAMES` consecutive cycles.
- Progress is dead-reckoned and always labelled estimated.

Mission types are step lists. TRANSPORT is go-pickup, wait-confirm, go-drop, wait-dwell,
go-home. DELIVERY is go-table, wait-dwell, go-home. PATROL loops a marker list.

## D10. Sim and real share logic, not identity

`decide`, vision scoring and the mission engine do not branch on who sent the data.
Device tokens carry `kind = real | sim`. A sim token may attach a synthetic `scene`
(a cartoon frame is not a camera). A real token may not: any `scene` field is ignored.
Trial rows store `source`. `/api/v1/trials` hides sim rows unless `source=sim` or
`source=all` is passed.

## D11. Config additions

Shared (mirrored to `config.h` and `dashboard/static/config.js`, hashed):

`WHEEL_BASE_M`, `K_TARGET`, `ZONE_BLOCKED`, `ARUCO_DICT`, `MARKER_SIZE_CM`,
`CAM_FOCAL_PX`, `ARRIVE_CM`, `HOME_MARKER_ID`, `SEARCH_SPIN`, `SEARCH_TIMEOUT_MS`,
`MANUAL_TTL_MS`, `MAX_RANGE_CM`, `NONE_FAULT_MS`, `MARKER_CENTER_TOL`,
`ARRIVE_HOLD_FRAMES`, `PERSON_CLASS_W`, `SLOW_FACTOR`, `AVOID_SPIN`, `AVOID_STEER`,
`FOV_DEG`, `ROBOT_RADIUS_CM`, `MISSION_DWELL_MS`, `GLARE_SAT_FRAC`, `DARK_FRAC`,
`ZONE_LOWER_FRAC`.

`tools/gen_config.py` writes `CONFIG_HASH` into every mirror. The motor board sends
`cfg` on `/sensor`. The dashboard shows a drift badge when it disagrees with the server.

Server-only (environment, prefix `ROBOT_`, never mirrored): `SERVER_MODE`,
`PUBLIC_BASE_URL`, `JWT_SECRET`, DB path, rate limits, retention, `ALERT_WEBHOOK_URL`,
`AUTH_REQUIRED`.

Auth default: required when `SERVER_MODE=vps`, off when `SERVER_MODE=lan`.
The process refuses to bind a non-loopback interface while auth is off.

## D12. Firmware structure that the backend assumes

Tracked here so the server's timeouts match the sketch:

- Ultrasonic and network run on their own FreeRTOS tasks. `pulseIn` and HTTP must not
  block the 50 Hz motor loop.
- Hardware watchdog is about 2 s, not 30 s.
- Wi-Fi reconnect is non-blocking, with backoff 1, 2, 4, 8 s.
- `FALLBACK_MODE=hold`: on VPS loss the motor task stops and the net task keeps retrying.
  The robot never drives blind.

## D13. Operator control lease

One controller session at a time (`POST /api/v1/control/acquire`, heartbeat, release).
Other connected browsers are viewers. E-STOP is accepted from any operator session,
with or without the lease. Manual commands die after `MANUAL_TTL_MS` without a refresh
(closed tab is a deadman).

## D14. Parity between Python and JS

`decide`, mission `advance`, kinematics and dead reckoning are hand-ported to
`dashboard/static/js/logic.js`. `tools/gen_vectors.py` writes golden input/output cases
from the Python implementation. CI runs those cases through the JS port and fails on
any difference beyond 1e-6. That is the S3/S6 proof. The sim page does not carry a
second driving policy.
