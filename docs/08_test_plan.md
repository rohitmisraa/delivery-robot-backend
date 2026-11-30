# Test plan

Software gates run in CI and on the dev machine. Hardware rows (T1, T2, T3, T6) are
recorded on site into the same `trials` table. `/api/v1/report/tables` renders both.
Sim rows are stored with `source=sim` and are excluded from the hardware report unless
requested.

| # | Test | Where | N | Metric | Pass |
|---|------|-------|---|--------|------|
| T1 | Straight drift 3 m | hardware | 3 | lateral error | < 15 cm |
| T2 | Obstacle stop | hardware | 30 | stop distance | 30/30 in 28–32 cm |
| T3 | 30-min comms | hardware | 1 | uptime, drops | 0 disconnects, < 5% loss |
| T4 | Backend kill | firmware model + integration | 10 | stop time | 10/10 < 1.0 s |
| T5 | Latency via ack_seq | sim / netem | 100 | scene receive → ack | p95 < 1000 ms |
| T6 | Route completion | hardware | 20 | success | >= 18/20 |
| T7 | Vision zones | replay set | 20 images | correct zone label | >= 18/20 |
| T8 | Sensor fault | firmware model | 5 | stop | 5/5 stop |
| T9 | E-stop re-arm | API | 5 | mode/manual rejected until confirm rearm | 5/5 |
| S1 | Factory transport | headless sim | 3 | trips, collisions, estop, time | 3 done, 0 collisions, 0 estop, each < 60 s |
| S2 | Restaurant delivery | headless sim | 3 | trips, table collisions | 3 done, robot never overlaps a table |
| S3 | Decision parity | golden vectors | all | Python vs JS command sequence | exact within 1e-6 |
| S4 | Standalone sim | build artifact | 1 | sim_standalone.html | runs with no server; contains the decision port |
| S5 | Fault injection | sim | 1 | sensor fault | stop within one 100 ms tick |
| S6 | Seeded trajectory | sim step vectors | 1 seed | Python vs JS pose | within 1e-6 |
| V1 | VPS jitter | delayed ack path | 100 | p95 with 200 ms added delay | p95 < 1000 ms |
| V2 | VPS kill | firmware model | 1 | hold | stopped by 1000 ms, no drive |
| V3 | Open endpoint | API | 1 | public snapshot + brute force | no secrets; excess calls get 429 |

Unit tests cover every decision rule, the mission step machine, kinematics signs,
scoring, the rate limiter and token hashing. Property tests (Hypothesis) cover the
invariants in `docs/05_decision_logic.md`.

`d_status` is part of T8: a single timeout is `far` and must not stop the robot by
itself; `fault` after `NONE_FAULT_MS` must stop it.

Evidence for software rows is written by `tools/run_software_trials.py` into SQLite.
Hardware rows stay `pending` until a trial session on the robot records a value.
Do not mark a hardware row passed from the sim.
