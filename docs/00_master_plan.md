# Master build plan — Robot + Backend + Dashboard

## 1. Scope

In scope:
- Robot firmware (motor board + camera board)
- Backend server: AI (vision + decision), state, logging, public API
- Dashboard: live control, sim page with 2D canvas, mission control
- Deployment: VPS (public) + robot runtime (works standalone on LAN if VPS unreachable)
- Open endpoints for future apps (Android not built, but contract must exist)

Out of scope:
- Android/iOS app (API must support it; no UI built)
- Multi-robot fleet coordination (single robot, single server)
- SLAM / encoders / real localization (dead-reckoned estimate only, labelled)

## 2. Three planes (this is the key architectural change)

Your old plan had two planes: robot ↔ server. You now need three.

  CONTROL PLANE    robot <-> server       (10 Hz /sensor, 5 Hz /frame)
  OPERATOR PLANE   browser <-> server     (WS telemetry + commands)
  APP PLANE        any client <-> server  (same public HTTP API as operator)

All three share one auth + one API contract. The dashboard is just the
first client of the APP plane. That's why the open endpoints must be
designed now — not retrofitted.

## 3. Deployment topology (VPS + robot standalone)

The robot must work "directly without any issue" even if the VPS is down.
That forces a two-tier design:

  TIER A  Robot-local safety: firmware stops on 1 s no-command, no Wi-Fi,
          d<=STOP_CM, estop. NEVER depends on the VPS.
  TIER B  Backend (VPS): vision, decision, dashboard, logging, mission.
  TIER C  Fallback: if robot loses VPS, it goes to a configurable safe
          mode — "hold" (stop and wait) or "reconnect loop". Default: hold.

Two deployment modes, same server code:

  Mode 1  LAN dev    : server on laptop, robot points at laptop IP
  Mode 2  VPS prod   : server on VPS, robot points at VPS domain over
                       WSS/HTTPS. Robot authenticates with a device token.

Latency note: VPS round-trip can be 50-300 ms. Your 1 s CMD_TTL still
holds, but the decision loop must tolerate jitter. Add jitter buffer:
server timestamps every command; firmware rejects commands older than
CMD_TTL_MS measured against its own clock offset (see §9 clocks).

## 4. Repo layout

robot/
  firmware_motor/      ESP32 dev board
  firmware_cam/        ESP32-CAM
  server/
    main.py            FastAPI app, routes
    config.py          single source of truth (all thresholds)
    state.py           live state + ages
    vision.py          YOLO + Canny + ArUco -> Scene
    decision.py        pure decide() -> Command
    logger.py          CSV cycle log
    auth.py            device tokens, operator sessions, rate limit
    missions.py        mission state machine (transport / delivery)
    ws.py              WS broadcaster (1 Hz + on-change)
    db.py              SQLite: missions, events, trials (VPS-persisted)
  sim_robot.py         fake robot (sim page + CI)
  replay.py            image folder -> /frame
  tools/
    gen_config.py      config.py -> config.json + config.h
    make_token.py      provision device tokens
  dashboard/
    index.html         live control page
    sim.html           2D canvas simulation page
    app.js / sim.js
    style.css
  docs/
  logs/

## 5. Backend — what it is, exactly

### 5.1 Processes
- FastAPI (uvicorn, single worker is fine at this scale)
- Vision worker thread (depth-1 queue, newest frame wins)
- Decision: synchronous inside /sensor (pure, fast)
- WS broadcaster (async task)
- SQLite (WAL mode) for missions/events/trial evidence

### 5.2 Endpoints — full contract

Two auth scopes:
  device   -> robot (motor board, camera board). Bearer device token.
  operator -> dashboard / future app. Bearer session or API key.

  METHOD PATH                     SCOPE    PURPOSE
  POST   /frame?seq=N             device   push JPEG (fire-and-forget)
  POST   /sensor                  device   {d, seq, ack_seq} -> command
  WS     /ws                      operator telemetry + annotated frames
  POST   /api/mode                operator {"mode": auto|manual|estop}
  POST   /api/manual              operator {"v","spin"} (bring-up/calib)
  POST   /api/mission             operator {type, target, params}
  GET    /api/mission             operator current mission state
  GET    /api/state               operator/any  snapshot (JSON)
  GET    /api/health              public       liveness (for VPS probes)
  GET    /api/trials              operator evidence rows from logs
  GET    /                      operator dashboard HTML
  GET    /sim                   operator sim page HTML

  Open (no auth, rate-limited):
  GET    /api/health
  GET    /api/state?public=1      (only non-sensitive fields: mode,
                                   connected, uptime, mission phase)

Future-app additions (contract reserved, not built):
  POST   /api/mission/cancel      operator
  GET    /api/missions/history    operator
  WS     /ws/device               device  (bidirectional, replaces
                                   command-in-response when needed)
  POST   /api/app/device          operator provisions a new device token

Every response includes a `server_time_ms` field. Clients sync to it.

### 5.3 Missions module (new — this is what your sim page drives)

missions.py is a small state machine, shared by real robot and sim:

  Mission types:
    TRANSPORT  target=marker_id  pick -> go -> arrive -> wait -> return
    DELIVERY   target=marker_id  go -> arrive -> dwell -> return
    PATROL     list of markers   loop (future, stub only)

  States: IDLE -> ASSIGNED -> MOVING -> ARRIVED -> DWELLING -> RETURNING
          -> DONE   (any state --ESTOP--> HALTED, --cancel--> CANCELLED)

  Progress: computed from commanded motion (dead reckoning) AND marker
  sighting (ArUco). Progress is "estimated", labelled everywhere.

  Mission events -> db.events + WS push (dashboard mission panel).

### 5.4 Config (unchanged source of truth, one addition)

Add:
  SERVER_MODE         "lan" | "vps"
  PUBLIC_BASE_URL     e.g. https://bot.example.com
  JWT_SECRET / API_KEY
  DEVICE_TOKEN_TTL
  MISSION_DWELL_MS
  MISSION_RETURN_ON_COMPLETE = True
  FALLBACK_MODE       "hold" | "reconnect"   # robot loses VPS
  CMD_TTL_MS          1000  (also protects against VPS jitter)

gen_config.py emits config.h for both firmware boards (server URL,
device token, TTLs) — never hand-edit.

### 5.5 Logging & evidence
Same CSV schema as before, plus:
  mission_id, mission_state, target_marker
Trial rows (T1..T9 from docs/08) are pulled into SQLite on VPS so
/api/trials serves your report tables directly.

## 6. Robot firmware — change for VPS

Motor board (firmware_motor):
- Boot: read config.h for SERVER_URL, DEVICE_TOKEN.
- /sensor POST now targets VPS over HTTPS (TLS) in prod; plain HTTP in LAN.
- Firmware maintains clock offset = server_time_ms - local_ms (EWMA).
  CMD_TTL is evaluated against this offset. This is what makes the
  100 ms LAN design survive 200 ms VPS jitter.
- Safety FSM unchanged (Tier A): Wi-Fi down, cmd stale, sensor fault,
  d<=STOP_CM, estop. FALLBACK_MODE="hold" means: on VPS loss, stop and
  keep retrying; never drive blind.
- Reconnect: exponential backoff 1,2,4,8 s cap.

Camera board (firmware_cam):
- POST /frame over HTTPS to VPS in prod. Bearer device token.
- Drop-on-failure (no queue), 5 fps target.

Both boards: hardware watchdog, status LED, wheels-up calibration mode.

## 7. Dashboard — scope expanded

Two pages, one codebase.

### 7.1 Live page (/)
- Live annotated camera tile (boxes + zone shading)
- 2D dead-reckoned path (label: "estimated")
- Mode buttons Auto / Manual / E-STOP (estop latches; needs re-arm)
- Manual arrow pad
- Link health: fps, lost %, latency graph, time-since-command
- Mission panel: current mission, target, state, progress
- Event log (from WS)

### 7.2 Simulation page (/sim) — REQUIRED, first-class

Purpose: demonstrate the robot behaving as it would in a factory
(transport) or restaurant (delivery), with zero hardware.

Design:
- 2D canvas world, top-down, e.g. 800x600 logical units.
- Static layout per scenario:
    Factory:   grid of bins/racks, pick stations, drop stations,
               2 workers (moving obstacles)
    Restaurant: tables (markers), kitchen pass, 2 waiters walking,
               a door
- Robot entity: position, heading, commanded v/spin from the SAME
  decision.py used by the real robot. No separate logic. The sim is a
  fake robot adapter — exactly what sim_robot.py was, promoted to a page.
- Sensors synthesized from geometry:
    distance  = ray-cast forward, clamp to STOP/ SLOW thresholds
    scene     = zones from nearby entities (people=blocked, floor=free)
    marker    = ArUco stand-in (table/bin id, apparent size from range)
- Tick loop 10 Hz (matches sensor rate). Canvas redraws 30 fps.
- Same WS feed the live page uses: the sim page can run two ways:
    (a) In-browser: pure client-side sim (no server needed) — for
        presentations. Uses a bundled decision.js mirror of decision.py.
    (b) Server-driven: sim_robot.py posts to the same /sensor + /frame
        endpoints as the real robot, and the live page shows it. Server
        cannot tell real from sim (this is the CI path).
- UI controls: scenario picker (Factory / Restaurant), mission assign
  (pick a table/bin), speed slider, pause, reset, "show ground truth vs
  estimated path".
- Mission outcome panel: trips completed, time per trip, collisions
  (should be 0), stops-triggered count.

Acceptance for /sim:
  S1. Factory scenario: 3 consecutive transport missions complete with
      0 collisions, no estop, under 60 s each.
  S2. Restaurant scenario: 3 delivery missions complete, robot never
      enters a table cell.
  S3. Same decide() produces identical command sequence in server-driven
      mode as the real robot would for identical inputs (assert in test).
  S4. sim.html runs standalone (no server) for demo.

### 7.3 Keep two files in sync — mechanically
decision.py must not be duplicated by hand into sim.js.
gen_config.py also emits decision.js (literal JS port) OR sim.html
imports a small pyodide-free transpile artifact. Simplest rule that
works: single decision logic file, generated JS mirror, CI diff check.
That is what makes S3 provable.

## 8. Build order (revised, gates)

GATE 0  Repo + config.py + gen_config.py + auth.py skeleton
GATE 1  decision.py + unit tests (pure, no deps)              <- offline
GATE 2  state.py + logger.py + missions.py + main.py,
        sim_robot.py; T4 + T9 pass against LAN server         <- offline
GATE 3  vision.py + replay.py; T7 on 20 images                <- offline
GATE 4  dashboard live page against sim_robot                 <- offline
GATE 5  dashboard /sim page (both modes); S1-S4 pass          <- offline
GATE 6  auth: device tokens, operator session, rate limit;
        deploy to VPS (Docker/uvicorn+systemd), health probe,
        TLS. Robot in LAN points at VPS, run T5 jitter test.  <- VPS
GATE 7  firmwares compile; wheels-up calibration
GATE 8  Hardware trials T1-T9 (docs/08), evidence -> SQLite
        -> /api/trials -> report tables.

Never advance a gate with the previous gate red. Dehradun time is
GATE 7-8 only.

## 9. Clocks (repeated here because VPS makes it critical)

Three clocks: motor board, camera board, server. Server is authority.
- Server sends server_time_ms in every /sensor response.
- Firmware stores EWMA offset; CMD_TTL evaluated on corrected time.
- Every log row carries server receive time. Latency (T5) computed
  from ack_seq: capture_ts -> motor_apply_ts, server clock.
- Without this, VPS jitter silently breaks the 1 s guarantee.

## 10. Deployment (VPS) — concrete

  - Dockerfile: python:3.11-slim + requirements; uvicorn --workers 1.
  - Caddy (or nginx) in front: TLS termination, HTTPS + WSS.
  - systemd or docker-compose restart=always.
  - Env: SERVER_MODE=vps, PUBLIC_BASE_URL, JWT_SECRET, DB path.
  - /api/health used by uptime monitor (UptimeRobot etc.).
  - SQLite WAL on a mounted volume; nightly copy to logs/backup.
  - Robot token provisioned offline via tools/make_token.py; never
    committed. Firmware config.h is generated on the dev machine.
  - Firewall: only 443 exposed. Device and operator traffic both over
    TLS. Rate-limit /frame and /sensor per device token.
  - LAN dev mode: same code, SERVER_MODE=lan, plain HTTP allowed,
    auth optional in local only (documented).

Failure modes (from docs/10) with VPS added:
  VPS down         -> robot holds (FALLBACK_MODE), dashboard shows
                      "OFFLINE"; sim page still works client-side
  TLS cert expired -> robot holds; alert from health monitor
  Token rotated    -> both boards refuse; reflash config.h
  DB locked        -> WAL + single writer; fall back to CSV only

## 11. Test mapping (unchanged + sim)

  T1-T9 as in docs/08.
  S1-S4 sim acceptance as above.
  V1 VPS jitter: T5 with 200 ms artificial latency, p95 < 1000 ms.
  V2 VPS kill: robot holds within 1 s (fallback verified).
  V3 open endpoint: /api/state?public=1 returns no secrets; brute force
     rate-limited (429).

## 12. What was actually missing before (so you know why this file exists)

  - Three planes (control / operator / app) and one shared contract
  - VPS topology + standalone fallback (robot never depends on VPS)
  - Device vs operator auth scopes; open endpoints designed, not implied
  - Missions module + state machine driving BOTH real robot and sim
  - /sim page as a real feature with acceptance tests S1-S4 and a
    mechanical guarantee that sim uses the SAME decision logic
  - Clock-offset discipline (VPS jitter makes the old assumption fail)
  - Deployment section (Docker, TLS, tokens, health, DB, firewall)