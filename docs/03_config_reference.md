# Config reference

`server/config.py` is the single source of truth for every shared threshold.
`tools/gen_config.py` emits `firmware_motor/config.h`, `firmware_cam/config.h` and
`dashboard/static/config.js`, each stamped with `CONFIG_HASH`. CI fails if a mirror
drifts. Never hand-edit a mirror.

Server-only settings are environment variables prefixed `ROBOT_` (see the bottom
table). They are not hashed and not copied into firmware.

## Shared keys

| Key | Default | Units | Used by |
|-----|---------|-------|---------|
| STOP_CM | 30 | cm | decision, firmware |
| SLOW_CM | 60 | cm | decision |
| MAX_V | 0.40 | m/s | decision, firmware, kinematics |
| MAX_SPIN | 1.20 | rad/s | decision, firmware |
| K_STEER | 1.2 | - | kinematics (arc drive) |
| K_TARGET | 1.0 | - | decision, steer toward marker |
| CMD_TTL_MS | 1000 | ms | firmware TTL on corrected clock |
| SCENE_STALE_MS | 1000 | ms | decision |
| DIST_STALE_MS | 200 | ms | decision |
| SENSOR_HZ | 10 | Hz | firmware |
| MOTOR_HZ | 50 | Hz | firmware |
| YOLO_CONF | 0.40 | - | vision |
| YOLO_IMGSZ | 320 | px | vision |
| EDGE_W | 0.8 | - | zone score |
| ZONE_BLOCKED | 0.50 | - | decision, avoid trigger |
| CENTER_CLEAR | 0.40 | - | decision, avoid release |
| AVOID_HOLD_MS | 600 | ms | decision hysteresis |
| AVOID_SPIN | 0.8 | rad/s | decision, spin toward free side |
| AVOID_STEER | 0.8 | - | decision, latched arc steer |
| PWM_MIN | 0.45 | fraction | firmware |
| TRIM_L | 1.00 | - | firmware |
| TRIM_R | 1.00 | - | firmware |
| WHEEL_BASE_M | 0.18 | m | kinematics, firmware, sim |
| ARUCO_DICT | DICT_4X4_50 | - | vision |
| MARKER_SIZE_CM | 15 | cm | vision range |
| CAM_FOCAL_PX | 320 | px | vision range, from calibration |
| ARRIVE_CM | 40 | cm | missions |
| HOME_MARKER_ID | 0 | id | missions |
| SEARCH_SPIN | 0.6 | rad/s | decision, search |
| SEARCH_TIMEOUT_MS | 8000 | ms | missions |
| MANUAL_TTL_MS | 400 | ms | decision deadman |
| MAX_RANGE_CM | 500 | cm | firmware, ultrasonic timeout |
| NONE_FAULT_MS | 500 | ms | firmware, d_status=fault |
| MARKER_CENTER_TOL | 0.15 | fraction | missions, arrival |
| ARRIVE_HOLD_FRAMES | 3 | frames | missions |
| PERSON_CLASS_W | 1.5 | - | vision, person stand-off |
| SLOW_FACTOR | 0.5 | - | decision, stale / far / slow |
| FOV_DEG | 70 | deg | sim camera model |
| ROBOT_RADIUS_CM | 16 | cm | sim collision |
| MISSION_DWELL_MS | 1000 | ms | missions |
| GLARE_SAT_FRAC | 0.15 | fraction | vision quality flag |
| DARK_FRAC | 0.50 | fraction | vision quality flag |
| ZONE_LOWER_FRAC | 0.60 | fraction | vision, lower frame used for zones |

`d_status=far` and scene-stale both scale speed by `SLOW_FACTOR`. They do not share a threshold with `ZONE_BLOCKED`.

## Server-only environment

| Env | Default | Meaning |
|-----|---------|---------|
| ROBOT_SERVER_MODE | lan | `lan` or `vps` |
| ROBOT_PUBLIC_BASE_URL | http://127.0.0.1:8000 | advertised origin |
| ROBOT_JWT_SECRET | dev-secret-change-me | operator session HMAC. Change on the VPS. |
| ROBOT_DB_PATH | data/robot.db | SQLite file |
| ROBOT_LOG_DIR | logs | CSV cycle logs |
| ROBOT_AUTH_REQUIRED | unset | unset: on for vps, off for lan |
| ROBOT_ALERT_WEBHOOK_URL | empty | optional incident webhook |
| ROBOT_MODEL_PATH | models/yolov8n.onnx | YOLOv8n ONNX. Missing file degrades to edges + ArUco |
| ROBOT_BIND_HOST | 127.0.0.1 | refused if auth is off and host is not loopback |
| ROBOT_BIND_PORT | 8000 | listen port |
| ROBOT_FALLBACK_MODE | hold | documented for firmware; robot holds when the server is gone |

The motor board sends `cfg` (the hash) with every sensor post. The live page badges a mismatch.
