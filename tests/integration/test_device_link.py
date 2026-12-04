"""The exact requests the real firmware (firmware_motor / firmware_cam src/main.cpp) sends."""

from __future__ import annotations

import json

from tests.conftest import auth_headers, login

MOTOR_KEYS = ("v", "e", "spin", "ttl_ms", "cmd_seq", "armed", "mode", "reason")


def _cli_token(app, name: str, role: str) -> str:
    result = app.test_cli_runner().invoke(args=["create-device", "--name", name, "--role", role])
    assert result.exit_code == 0, result.output
    lines = result.output.strip().splitlines()
    assert lines[0].startswith("id=") and f"role={role}" in lines[0]
    return lines[1].strip()


def _firmware_sensor(client, token: str, seq: int, d: float | None, ack: int = 0):
    # Same body layout as netTask() builds with snprintf, including a literal null distance.
    d_text = "null" if d is None else f"{d:.1f}"
    status = "far" if d is None else "ok"
    body = (
        f'{{"seq":{seq},"d":{d_text},"d_status":"{status}","ack_seq":{ack},'
        f'"uptime_ms":1234,"cfg":"x","fw":"motor-2.0"}}'
    )
    return client.post(
        "/sensor",
        data=body,
        headers={"Authorization": f"Bearer {token}", "X-Proto-Version": "1", "Content-Type": "application/json"},
    )


def test_cli_token_drives_the_motor_loop(app, client):
    token = _cli_token(app, "motor", "motor")

    first = _firmware_sensor(client, token, 1, None)
    assert first.status_code == 200, first.get_json()
    body = first.get_json()
    assert body["ok"] is True
    for key in MOTOR_KEYS:
        assert key in body["data"], key
    assert body["data"]["v"] == 0 and body["data"]["spin"] == 0  # idle until an operator drives
    assert body["data"]["armed"] is True

    csrf = login(client)
    assert client.post("/api/v1/control/acquire", headers=auth_headers(csrf)).status_code == 200
    manual = client.post("/api/v1/manual", json={"v": 0.2, "spin": 0}, headers=auth_headers(csrf))
    assert manual.status_code == 200, manual.get_json()

    driving = _firmware_sensor(client, token, 2, 120.0, ack=body["data"]["cmd_seq"]).get_json()["data"]
    assert driving["v"] > 0
    assert driving["cmd_seq"] > body["data"]["cmd_seq"]

    assert client.post("/api/v1/estop", headers=auth_headers(csrf)).status_code == 200
    stopped = _firmware_sensor(client, token, 3, 120.0).get_json()["data"]
    assert stopped["armed"] is False
    assert stopped["v"] == 0 and stopped["spin"] == 0


def test_motor_reply_parses_with_the_firmware_key_lookup(app, client):
    """firmware_motor finds values by searching for "key": in the flat data object."""
    token = _cli_token(app, "motor", "motor")
    raw = _firmware_sensor(client, token, 1, 50.0).get_data(as_text=True)
    data = json.loads(raw)["data"]
    for key in MOTOR_KEYS:
        assert raw.count(f'"{key}":') >= 1, key
        assert not isinstance(data[key], (dict, list)), key


def test_cam_frame_reaches_the_dashboard(app, client):
    token = _cli_token(app, "cam", "cam")
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"
    response = client.post(
        "/frame?seq=1&capture_ms=99",
        data=jpeg,
        headers={"Authorization": f"Bearer {token}", "X-Proto-Version": "1", "Content-Type": "image/jpeg"},
    )
    assert response.status_code == 204
    assert response.headers.get("X-Server-Time")
    with app.extensions["state"].lock:
        assert app.extensions["state"].frame == jpeg


def test_cam_token_cannot_post_sensor(app, client):
    token = _cli_token(app, "cam", "cam")
    assert _firmware_sensor(client, token, 1, 10.0).status_code == 403


def test_late_older_frame_does_not_replace_newer(app, client):
    token = _cli_token(app, "cam", "cam")
    headers = {"Authorization": f"Bearer {token}", "X-Proto-Version": "1", "Content-Type": "image/jpeg"}
    newer = b"\xff\xd8NEW" + b"\x00" * 50 + b"\xff\xd9"
    older = b"\xff\xd8OLD" + b"\x00" * 50 + b"\xff\xd9"
    assert client.post("/frame?seq=5", data=newer, headers=headers).status_code == 204
    assert client.post("/frame?seq=4", data=older, headers=headers).status_code == 204
    with app.extensions["state"].lock:
        assert app.extensions["state"].frame == newer
    # A small step back within 2 s is a late parallel upload, not a camera reboot.
    assert client.post("/frame?seq=1", data=older, headers={**headers}).status_code == 204
    with app.extensions["state"].lock:
        assert app.extensions["state"].frame == newer  # small step back, recent: still ignored


def test_drive_page_and_frame_polling(app, client):
    from tests.conftest import auth_headers, login

    csrf = login(client)
    page = client.get("/drive")
    assert page.status_code == 200 and b"drive.js" in page.data
    assert client.get("/api/v1/frame.jpg").status_code == 404  # no frame yet

    cam = _cli_token(app, "cam", "cam")
    jpeg = b"\xff\xd8" + b"\x01" * 80 + b"\xff\xd9"
    client.post("/frame?seq=7", data=jpeg, headers={"Authorization": f"Bearer {cam}", "Content-Type": "image/jpeg"})
    first = client.get("/api/v1/frame.jpg")
    assert first.status_code == 200 and first.headers["X-Frame-Seq"] == "7" and first.data == jpeg
    assert client.get("/api/v1/frame.jpg?after=7").status_code == 204

    # Driving renews the lease and a lapsed lease is picked up again instead of refusing input.
    assert client.post("/api/v1/manual", json={"v": 0.1, "spin": 0}, headers=auth_headers(csrf)).status_code == 200
    state = app.extensions["state"]
    with state.lock:
        state.lease_ms -= 60_000
    assert client.post("/api/v1/manual", json={"v": 0.1, "spin": 0}, headers=auth_headers(csrf)).status_code == 200


def test_link_timing_overrides_reach_the_robot(tmp_path):
    from server.app import create_app
    from server.storage import repos
    from server.auth.passwords import hash_password

    app = create_app({
        "db_path": str(tmp_path / "r.db"), "log_dir": str(tmp_path / "logs"), "auth_required": True,
        "start_threads": False, "vision_enabled": False, "jwt_secret": "t", "server_mode": "lan",
        "manual_ttl_ms": 1000, "cmd_ttl_ms": 1500,
    })
    conn, lock = app.extensions["db"]
    with lock:
        repos.create_user(conn, "admin", hash_password("secret"), "admin", 1)
    client = app.test_client()
    token = _cli_token(app, "motor", "motor")
    csrf = login(client)
    clock = app.extensions["clock"]
    clock.freeze(1_000_000)
    assert client.post("/api/v1/manual", json={"v": 0.2, "spin": 0}, headers=auth_headers(csrf)).status_code == 200
    clock.advance(700)  # older than the shared 400 ms, inside the 1 s override
    data = _firmware_sensor(client, token, 1, 100.0).get_json()["data"]
    assert data["v"] == 0.2 and data["ttl_ms"] == 1500
    clock.advance(500)  # 1.2 s: deadman
    assert _firmware_sensor(client, token, 2, 100.0).get_json()["data"]["v"] == 0
    app.extensions["cycles"].close()
