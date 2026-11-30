# Firmware spec

Generated constants come from `config.h`. Do not edit that file. `tools/gen_config.py`
writes it, including `CONFIG_HASH`, `SERVER_BASE` and the device token placeholder.

## Motor board (`firmware_motor`)

Two FreeRTOS tasks plus the Arduino loop:

| Task | Rate | Notes |
|------|------|-------|
| Ultrasonic task | 15 Hz | median of 3. `pulseIn` stays on this task. Timeout → no echo. Continuous no-echo longer than `NONE_FAULT_MS` → `d_status=fault`, else `far`. |
| Network task | 10 Hz | HTTP keep-alive (`setReuse`) or `WSS /ws/device`. Parses the command. Records `ack_seq = cmd_seq` of the command it applied. |
| Motor loop | 50 Hz | kinematics in `docs/11` D1. Watchdog about 2 s. |
| Safety | every motor tick | highest priority |

Safety order:

1. `armed == false` → latched stop. Cleared only by a later command with `armed == true`.
2. Wi-Fi down longer than 1 s → stop. Net task keeps reconnecting (backoff 1, 2, 4, 8 s), non-blocking.
3. Command age on the corrected clock `(now + offset) - issued_ms > ttl_ms` → stop.
4. `d_status == fault` → stop.
5. `d_status == ok` and `d <= STOP_CM` → block forward motion. Pivot (`spin != 0`) is still allowed.
6. Otherwise execute the command.

`FALLBACK_MODE=hold`: losing the server is case 3. The robot stops and does not reuse an old velocity.

Clock: EWMA `offset = 0.9 * offset + 0.1 * (server_time_ms - local_ms)` from every command.
Wi-Fi connect must not block the motor loop for seconds. No 5 s busy-wait.

Wheels-up calibration: manual `v` sweep, record `PWM_MIN` and trim, then regenerate config.

## Camera board (`firmware_cam`)

QVGA, JPEG quality 12–15, about 5 fps. `POST /frame?seq=N&capture_ms=M` with the device
token, or binary frames on `/ws/device`. Drop the frame on any failure. No queue.
Read `X-Server-Time` to learn the server clock. Status LED for connected vs post error.
Separate 5 V supply from the motor driver.

## VPS TLS

`USE_WSS=1` in `config.h` selects the WebSocket client. The root CA PEM is compiled in.
NTP must be synced before the TLS handshake. LAN builds keep `USE_WSS=0` and plain HTTP.
