# Decision logic

```
decide(inputs, ctx) -> (command, ctx')
```

`inputs` bundles sensor, scene, mode, mission, `now_ms` and the shared config.
`ctx` is the avoid latch and the last steering command. Both are plain data.
The function does not read the wall clock or any global mutable state.

`command` is `{v, e, spin, mode, ttl_ms, safety_flag, reason, armed}`.
`v` is m/s, `e` is dimensionless (+ right), `spin` is rad/s (+ CCW).
Non-zero `spin` means pivot; kinematics ignores `v` in that case.

## Order

A known-close obstacle is evaluated before a stale scene. The earlier draft listed
scene-stale first, which commanded `SLOW_FACTOR * MAX_V` forward even when
`d <= STOP_CM`. That violates the invariant below. Firmware would also refuse,
but `decide()` itself must not ask for it. `d_status=far` is a speed cap that
defers to vision (docs/11 D4), not a terminal "drive forward" branch, otherwise
a clear ultrasonic reading would make search and marker tracking unreachable.

1. `mode == estop` or `armed` is false.
   STOP, `mode=estop`, `armed=false`, `reason=R1_ESTOP`, `safety_flag=estop`.
2. `d_status == fault` or sensor age `> DIST_STALE_MS`.
   STOP. `reason=R2_DIST_FAULT` or `R2_DIST_STALE`.
3. `mode == manual`.
   If `manual_age_ms > MANUAL_TTL_MS`: STOP, `reason=R3_DEADMAN`.
   Else clamp `v` to ±MAX_V and `spin` to ±MAX_SPIN, `reason=R3_MANUAL`.
4. `d_status == ok` and `d <= STOP_CM`.
   `v = 0`. If the scene is fresh, spin toward the freer side at `AVOID_SPIN`
   (+ CCW when left is freer). If the scene is missing or stale, spin is 0.
   `reason=R5_STOP_SPIN`, `safety_flag=stop_zone`.
5. Scene missing, scene age `> SCENE_STALE_MS`, or `quality_flag`.
   `v = SLOW_FACTOR * MAX_V`, `e = ctx.last_e`, `reason=R4_SCENE_STALE` or `R4_QUALITY`.
6. Center zone `>= ZONE_BLOCKED`, or an avoid is already latched and not yet released.
   Steer to the latched side at `AVOID_STEER` with `v = SLOW_FACTOR * MAX_V`.
   `reason=R6_AVOID`. See hysteresis.
7. Mission phase is `dwelling`, `awaiting_confirm`, `paused`, `halted`, `done`,
   `cancelled` or `failed`.
   STOP, `reason=R_HOLD`. A dwell must not creep.
8. Mission is moving, searching, returning or assigned, and the target marker is visible.
   `e = clamp(K_TARGET * (cx - 0.5) * 2, -1, 1)`. Speed is the approach curve
   (down to `SLOW_FACTOR * MAX_V` at `ARRIVE_CM`), then capped again if rule 9 applies.
   `reason=R8_TRACK`, or `R7_SLOW` when the cap is active.
9. `d <= SLOW_CM` or `d_status == far` sets `speed_cap = SLOW_FACTOR * MAX_V`.
   This is not terminal. Search (pivot) is unchanged. Cruise and tracking take
   `min(v, speed_cap)`. When the cap changes a cruise or a track, `reason=R7_SLOW`.
10. Mission wants a marker and it is not visible.
    Pivot at `+SEARCH_SPIN`. `reason=R9_SEARCH`.
11. Otherwise cruise at `speed_cap` (full `MAX_V` when nothing is close).
    `e` from a visible marker, else 0. `reason=R9_CRUISE` or `R7_SLOW`.

## Hysteresis

Entering rule 6 chooses the freer side (lower zone score; left wins a tie) and sets
`avoid_hold_until_ms = now + AVOID_HOLD_MS`.

Release only when all of these are true:

- `now >= avoid_hold_until_ms`
- center has stayed `< CENTER_CLEAR` for a continuous `AVOID_HOLD_MS`
  (`clear_since_ms` resets whenever center rises back to `CENTER_CLEAR` or above)

Until then the latched side is kept, even if the other side becomes freer.

## Zone score

Computed in `server/logic/scoring.py` and again in the JS port. Vision and the sim both call it.

```
edge_frac = canny_pixels(zone) / area(zone)
yolo_frac = max over boxes in the zone of (class_weight * box_area / zone_area)
score     = clamp(max(edge_frac, EDGE_W * yolo_frac), 0, 1)
```

Zones are the vertical thirds of the frame, using the lower `ZONE_LOWER_FRAC` of the height.
A zone is blocked at `score >= ZONE_BLOCKED`.

## Invariants tested on every change

- In auto mode, `d <= STOP_CM` never produces positive `v`.
- `|v| <= MAX_V` and `|spin| <= MAX_SPIN` always.
- Stale or faulted distance produces zeros.
- E-stop produces zeros and `armed=false`.
- Equal inputs and context produce equal outputs.
- A latch never releases before `AVOID_HOLD_MS` of clear center.
