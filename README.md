# Delivery Robot: backend, vision and dashboard

Flask backend, vision and decision logic, operator dashboard and a top-down room simulator for a two-board (ESP32 motor + ESP32-CAM) delivery robot. Design docs are in `docs/`.

## Run locally

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt   # Windows: .venv\Scripts\pip
PYTHONPATH=. .venv/bin/python -m server                               # http://127.0.0.1:8000
```

Open `/sim` for the simulator (restaurant and factory rooms). Local mode binds to loopback only and has no login.

## Tests

```bash
pytest -q
node tests/js/parity.mjs
node tests/js/viewmodel.mjs
ruff check server sim tools tests
mypy server/core server/logic
```

## Deploy (Docker)

`deploy/docker-compose.yml` builds the app behind Caddy. Auth is always on in this mode. Set secrets through environment variables, never in the repo:

| Variable | Purpose |
| --- | --- |
| `ROBOT_JWT_SECRET` | signing key for operator sessions (required) |
| `ROBOT_SEED_ADMIN_USER` / `ROBOT_SEED_ADMIN_PASSWORD` | first admin account, created at startup if missing |
| `ROBOT_ALERT_WEBHOOK_URL` | optional alert webhook |

Firmware configs under `firmware_*/config.h` contain placeholders only. Fill in Wi-Fi and device tokens locally and do not commit them.
