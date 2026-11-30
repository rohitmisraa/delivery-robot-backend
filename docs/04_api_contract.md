# API contract

Versioned operator API is `/api/v1`. Device ingest stays unversioned because the path
is compiled into the firmware. Every JSON body, success or error, includes
`server_time_ms`. Clients treat that as the time authority.

Success: `{"ok": true, "data": {...}, "server_time_ms": <int>}`
Error: `{"ok": false, "error": {"code": "...", "message": "...", "details": {}}, "server_time_ms": <int>}`

Stable error codes include `BAD_JSON`, `BAD_UNITS`, `UNAUTHORIZED`, `FORBIDDEN`,
`ESTOP_LATCHED`, `LEASE_HELD`, `RATE_LIMITED`, `NOT_FOUND`, `CONFIRM_REQUIRED`,
`STALE_PROTO`. HTTP status matches the code (400, 401, 403, 404, 409, 429).

Device calls send `X-Proto-Version: 1`. A mismatch returns `409 STALE_PROTO`.

## Auth scopes

- `device` bearer token, role `motor` or `cam`, kind `real` or `sim`.
- `operator` session cookie or `Authorization: Bearer` API key.
- Mutating operator requests that use the cookie must echo `X-CSRF-Token`.
- API-key clients skip CSRF and send the key instead.

Open, rate-limited, no auth: `GET /api/health`, `GET /api/ready`, `GET /api/v1/state?public=1`.

## POST /sensor

Scope: device role `motor`.

```
{
  "seq": 12,
  "d": 84.0,
  "d_status": "ok",
  "ack_seq": 11,
  "uptime_ms": 5000,
  "cfg": "<CONFIG_HASH>",
  "fw": "motor-0.2"
}
```

`d` is centimetres, or `null` when there is no echo. `d_status` is `ok`, `far` or `fault`.
`ack_seq` is the `cmd_seq` last applied, not this request's `seq`.

A sim-kind token may also send `scene` (zones, marker, quality_flag). A real-kind token's
`scene` field is discarded.

```
{
  "cmd_seq": 40,
  "scene_seq": 39,
  "issued_ms": 1710000000000,
  "v": 0.2,
  "e": -0.1,
  "spin": 0.0,
  "mode": "auto",
  "armed": true,
  "ttl_ms": 1000,
  "safety_flag": "",
  "reason": "R8_TRACK"
}
```

`spin` is rad/s, CCW positive, and overrides `v` when non-zero (see docs/11 D1).
`e` is dimensionless, right positive, used only while `spin == 0`.

## POST /frame?seq=N&capture_ms=M

Scope: device role `cam`. Body is `image/jpeg`, at most 100 KB. `204` on accept.
Response header `X-Server-Time` is the server clock in milliseconds. The newest frame
wins; older queued frames are dropped.

## WS /ws/device

Scope: device. First message is `{"op":"auth","token":"...","role":"motor"|"cam"}`.
Then the same JSON as `/sensor` and `/frame` (frames may be binary JPEG with a small
header). Commands come back as JSON text. This is the VPS path. LAN may use HTTP.

## WS /ws

Scope: operator. Server messages:

- `hello` proto, server time, full snapshot
- `telemetry` at 1 Hz and on change
- `event`, `mission`, `link`
- binary frame: 8 byte header (`seq` uint32 LE, `age_ms` uint32 LE) then JPEG
- `pong`

Client messages: `mode`, `estop`, `manual` `{v, spin, n}`, `ping`, `subscribe`.

## Operator REST

| Method | Path | Purpose |
|--------|------|---------|
| POST | /api/v1/auth/login | set session + csrf cookies |
| POST | /api/v1/auth/logout | clear session |
| GET | /api/v1/auth/me | current operator |
| POST | /api/v1/auth/keys | create API key (admin) |
| DELETE | /api/v1/auth/keys/<id> | revoke API key |
| POST | /api/v1/mode | `{"mode":"auto"\|"manual"}` |
| POST | /api/v1/estop | latch halt |
| POST | /api/v1/rearm | `{"confirm": true}` required |
| POST | /api/v1/manual | `{"v","spin"}`, refresh faster than MANUAL_TTL_MS |
| POST | /api/v1/control/acquire | take the single controller lease |
| POST | /api/v1/control/release | give it back |
| POST | /api/v1/control/heartbeat | extend the lease |
| POST | /api/v1/missions | create TRANSPORT, DELIVERY or PATROL |
| GET | /api/v1/missions | active mission |
| GET | /api/v1/missions/<id> | one mission |
| POST | /api/v1/missions/<id>/cancel | cancel |
| POST | /api/v1/missions/<id>/pause | pause |
| POST | /api/v1/missions/<id>/resume | resume |
| POST | /api/v1/missions/<id>/confirm | operator loaded / delivered |
| GET | /api/v1/missions/history | past missions |
| GET/POST/PUT/DELETE | /api/v1/markers | ArUco registry |
| GET | /api/v1/state | full snapshot |
| GET | /api/v1/frame.jpg | latest annotated JPEG |
| GET | /api/v1/stream.mjpg | multipart JPEG |
| GET | /api/v1/trials | evidence rows. Default `source=real` |
| POST | /api/v1/trials | record a row |
| POST | /api/v1/trials/runs | start or stop a capture session |
| GET | /api/v1/trials/export.csv | spreadsheet |
| GET | /api/v1/report/tables | markdown tables |
| GET | /api/v1/logs/cycles | recent decision rows |
| GET | /api/v1/events | event log |
| GET | /api/v1/incidents | stops, avoids, faults |
| GET/POST | /api/v1/devices | list / provision (token returned once) |
| POST | /api/v1/devices/<id>/rotate | new token once |
| POST | /api/v1/devices/<id>/revoke | refuse the old token |
| GET | /api/v1/config | effective shared config + hash |
| GET | /api/metrics | Prometheus text, operator or localhost |
| GET | /api/health | liveness |
| GET | /api/ready | DB up and vision model status |
| GET | /api/v1/state?public=1 | mode, connected, uptime_s, mission_phase only |
| GET | /api/docs | OpenAPI UI |
| GET | /api/openapi.json | OpenAPI document |

HTML pages (operator, or open in LAN with the auth-disabled banner):
`/`, `/sim`, `/missions`, `/trials`, `/vision`, `/logs`, `/devices`, `/settings`, `/login`.

## Public snapshot

`GET /api/v1/state?public=1` returns only `mode`, `connected`, `uptime_s`, `mission_phase`.
No tokens, no URLs with secrets, no operator names, no raw sensor history.

## Command semantics reminder

- `armed: false` means the e-stop latch is set. Firmware stops.
- Mode changes while latched are `409`.
- Manual input older than `MANUAL_TTL_MS` is treated as zero.
- `503` is not used for a missing model. Vision degrades to edges + ArUco, `vision_degraded` is set on the snapshot, and decision applies the stale/slow rule only when the scene itself is stale.
