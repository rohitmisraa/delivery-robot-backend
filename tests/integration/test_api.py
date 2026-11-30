import json

from server.config import CONFIG_HASH, shared_dict
from server.logic.decision import DecideCtx, decide
from tests.conftest import auth_headers, login, provision

CFG = shared_dict()


def test_estop_requires_explicit_rearm(client):
    csrf = login(client)
    headers = auth_headers(csrf)
    assert client.post("/api/v1/control/acquire", headers=headers).status_code == 200
    for _ in range(5):
        assert client.post("/api/v1/estop", headers=headers).status_code == 200
        mode = client.post("/api/v1/mode", json={"mode": "auto"}, headers=headers)
        manual = client.post("/api/v1/manual", json={"v": 0.2, "spin": 0}, headers=headers)
        assert mode.status_code == 409 and mode.get_json()["error"]["code"] == "ESTOP_LATCHED"
        assert manual.status_code == 409
        bare = client.post("/api/v1/rearm", json={}, headers=headers)
        assert bare.status_code == 400
        rearmed = client.post("/api/v1/rearm", json={"confirm": True}, headers=headers)
        assert rearmed.status_code == 200
        body = rearmed.get_json()["data"]
        assert body["armed"] is True and body["mode"] == "manual"
        assert client.post("/api/v1/mode", json={"mode": "auto"}, headers=headers).status_code == 200


def test_public_snapshot_hides_secrets_and_rate_limits(tmp_path):
    from server.app import create_app

    app = create_app(
        {
            "db_path": str(tmp_path / "pub.db"),
            "log_dir": str(tmp_path / "logs"),
            "auth_required": True,
            "start_threads": False,
            "vision_enabled": False,
            "jwt_secret": "super-secret-value",
            "rate_public_per_min": 0,
            "rate_public_burst": 5,
        }
    )
    client = app.test_client()
    last = None
    for _ in range(5):
        last = client.get("/api/v1/state?public=1")
        assert last.status_code == 200
        data = last.get_json()["data"]
        assert set(data) == {"mode", "connected", "uptime_s", "mission_phase"}
    blocked = client.get("/api/v1/state?public=1")
    assert blocked.status_code == 429
    assert blocked.get_json()["error"]["code"] == "RATE_LIMITED"
    blob = json.dumps(last.get_json())
    assert "super-secret-value" not in blob
    assert "token" not in blob


def test_sim_sensor_matches_decide(app, client):
    csrf = login(client)
    headers = auth_headers(csrf)
    assert client.post("/api/v1/control/acquire", headers=headers).status_code == 200
    assert client.post("/api/v1/mode", json={"mode": "auto"}, headers=headers).status_code == 200
    token = provision(app, role="motor", kind="sim")
    cases = [
        {"d": 180.0, "d_status": "ok", "zones": {"L": 0.0, "C": 0.0, "R": 0.0}, "marker": None},
        {"d": 40.0, "d_status": "ok", "zones": {"L": 0.0, "C": 0.1, "R": 0.0}, "marker": {"id": 1, "cx": 0.7, "dist_cm": 90}},
        {"d": 15.0, "d_status": "ok", "zones": {"L": 0.2, "C": 0.8, "R": 0.9}, "marker": None},
        {"d": None, "d_status": "far", "zones": {"L": 0.0, "C": 0.0, "R": 0.0}, "marker": None},
        {"d": None, "d_status": "fault", "zones": {"L": 0.0, "C": 0.0, "R": 0.0}, "marker": None},
    ]
    for index, case in enumerate(cases, start=1):
        scene = {
            "age_ms": 0,
            "zones": case["zones"],
            "marker": case["marker"],
            "markers": [case["marker"]] if case["marker"] else [],
            "quality_flag": False,
        }
        response = client.post(
            "/sensor",
            json={
                "seq": index,
                "d": case["d"],
                "d_status": case["d_status"],
                "ack_seq": index - 1,
                "uptime_ms": index * 100,
                "cfg": CONFIG_HASH,
                "fw": "sim-test",
                "scene": scene,
            },
            headers={"Authorization": f"Bearer {token}", "X-Proto-Version": "1"},
        )
        assert response.status_code == 200, response.get_json()
        got = response.get_json()["data"]
        expected, _ctx = decide(
            {
                "sensor": {"d": case["d"], "d_status": case["d_status"], "age_ms": 0},
                "scene": scene,
                "mode": {"mode": "auto", "armed": True, "manual_v": 0, "manual_spin": 0, "manual_age_ms": 0},
                "mission": {"active": False, "phase": "idle", "target_marker": None},
                "now_ms": got["issued_ms"],
                "cfg": CFG,
            },
            DecideCtx(),
        )
        assert got["reason"] == expected.reason
        assert got["v"] == expected.to_dict()["v"]
        assert got["e"] == expected.to_dict()["e"]
        assert got["spin"] == expected.to_dict()["spin"]
        assert "server_time_ms" in got
        assert got["cmd_seq"] == index


def test_real_token_cannot_inject_a_scene(app, client):
    csrf = login(client)
    headers = auth_headers(csrf)
    client.post("/api/v1/control/acquire", headers=headers)
    client.post("/api/v1/mode", json={"mode": "auto"}, headers=headers)
    token = provision(app, role="motor", kind="real")
    response = client.post(
        "/sensor",
        json={
            "seq": 1,
            "d": 200,
            "d_status": "ok",
            "ack_seq": 0,
            "cfg": CONFIG_HASH,
            "fw": "motor",
            "scene": {"age_ms": 0, "zones": {"L": 0, "C": 0, "R": 0}, "marker": None, "quality_flag": False},
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    # No camera frame has arrived, so the injected scene is ignored and vision is stale.
    assert response.get_json()["data"]["reason"] == "R4_SCENE_STALE"


def test_wrong_proto_is_rejected(app, client):
    token = provision(app, role="motor", kind="real")
    response = client.post(
        "/sensor",
        json={"seq": 1, "d": 100, "d_status": "ok"},
        headers={"Authorization": f"Bearer {token}", "X-Proto-Version": "99"},
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "STALE_PROTO"


def test_openapi_is_served(client):
    response = client.get("/api/docs/openapi.json")
    assert response.status_code == 200
    document = response.get_json()
    assert document["info"]["title"] == "Robot API"
    assert "/api/health" in document["paths"] or any("/health" in path for path in document["paths"])
