# Runbook

## Software bring-up (no robot)

From the repo root, with Python 3.11+:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python tools\gen_config.py
.venv\Scripts\python tools\gen_vectors.py
.venv\Scripts\python -m pytest
.venv\Scripts\python -m server
```

The dev server listens on `127.0.0.1:8000`. LAN mode leaves operator auth off and
shows a red banner. It refuses to bind anything other than loopback while auth is off.

Create an operator once auth is on:

```
.venv\Scripts\python -m flask --app server.wsgi:app create-admin --username admin --password "change-me"
```

Provision a device token:

```
.venv\Scripts\python tools\make_token.py --name motor --role motor --kind real
```

Copy the token into the environment you pass to `gen_config.py --token`. Do not commit it.

`tools\run_software_trials.py` writes T4, T5, T7, T8, T9, S1–S6 and V1–V3 into
SQLite and prints the report. T1, T2, T3 and T6 stay pending until the hardware
session below. Do not copy sim numbers into those rows.

## Bring-up (Dehradun, day 1)
1. Power: verify 5 V/3.3 V rails, common ground, buck converter rated.
2. Wheels UP: manual mode, sweep PWM, record PWM_MIN, trim L/R.
3. Ultrasonic: tape-measure calibration; verify 30 cm stop.
4. CAM: measure fps and loss for 10 min.
5. Auto wheels-up, then floor at 30% MAX_V.

## Failure: robot keeps moving
- Kill server -> firmware must stop < 1 s. If not, power-cycle.
- Check ack_seq advancing in dashboard link health.

## Failure: CAM drops frames
- Verify separate 5 V supply, check status LED, reduce JPEG quality.

## Failure: config drift
- Run tools/gen_config.py; diff mirrors; never hot-edit config.h.