# Requirements

## Functional
F1. Manual drive (direction pad) from dashboard.
F2. Auto mode steers toward ArUco target, avoids obstacles.
F3. Stop within STOP_CM of any obstacle in the forward zone.
F4. Stop within 1 s of losing server or Wi-Fi.
F5. Dashboard shows live frame, zones, mode, link health.
F6. E-STOP halts immediately and requires explicit re-arm.

## Non-functional
N1. Capture-to-motor latency < 1 s (p95), measured via ack_seq.
N2. Vision >= 4.5 fps over 10 min, < 5% dropped frames.
N3. Command loop 10 Hz ± 20%.
N4. All thresholds in config.py; mirrors generated, never hand-edited.

## Safety envelope (hard limits, enforced in firmware)
S1. Max linear speed: MAX_V (config, start 0.4 m/s)
S2. Max turn rate: MAX_SPIN
S3. STOP_CM = 30 (forward motion blocked; turn-in-place allowed)
S4. Command TTL = 1000 ms; expiry => stop
S5. Wi-Fi down > 1000 ms => stop
S6. Distance stale > 200 ms => stop (vision alone is not enough)
S7. Scene stale > 1000 ms => slow (auto mode only)