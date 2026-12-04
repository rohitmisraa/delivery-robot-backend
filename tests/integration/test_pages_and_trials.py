import subprocess
import sys
from pathlib import Path

from server.core.firmware_model import FirmwareModel
from server.config import shared_dict
from sim.netem_proxy import measure
from tests.conftest import auth_headers, login

ROOT = Path(__file__).resolve().parents[2]


def test_login_and_pages_render(client):
    login_page = client.get("/login")
    assert login_page.status_code == 200
    assert b"Operator login" in login_page.data
    assert b"E-STOP" in login_page.data
    blocked = client.get("/")
    assert blocked.status_code == 302
    csrf = login(client)
    live = client.get("/")
    assert live.status_code == 200
    assert b"Hold 1s to re-arm" in live.data
    assert b"Estimated path" in live.data
    sim = client.get("/sim")
    assert sim.status_code == 200
    assert b'id="world"' in sim.data
    for path in ("/missions", "/trials", "/vision", "/logs", "/devices", "/settings"):
        page = client.get(path)
        assert page.status_code == 200, path
    markers = client.get("/partials/markers")
    assert markers.status_code == 200
    assert b"Home" in markers.data
    client.post("/api/v1/control/acquire", headers=auth_headers(csrf))
    _ = csrf


def test_firmware_sources_match_the_contract():
    motor = (ROOT / "firmware_motor" / "src" / "main.cpp").read_text(encoding="utf-8")
    cam = (ROOT / "firmware_cam" / "src" / "main.cpp").read_text(encoding="utf-8")
    # Command age is timed on the robot's clock from when the reply arrived (received_ms vs
    # ttl_ms): issued_ms is epoch ms and does not fit the firmware's 32-bit millis().
    for needle in ("cmd_seq", "d_status", "armed", "setReuse", "ttl_ms", "received_ms", "NONE_FAULT_MS",
                   "WHEEL_BASE", "/sensor", "CA_ROOTS_PEM", "STOP_CM"):
        assert needle in motor, needle
    for needle in ("setReuse", "/frame", "FRAMESIZE_QVGA", "CONFIG_HASH", "CA_ROOTS_PEM"):
        assert needle in cam, needle


def test_v1_added_delay_stays_inside_the_budget():
    stats = measure(base_ms=30, added_ms=200, jitter_ms=40, n=100, seed=1)
    assert stats["p95"] < 1000


def test_v2_and_t4_hold_when_the_command_expires():
    cfg = shared_dict()
    model = FirmwareModel(cfg)
    model.apply_command(
        {"v": 0.3, "e": 0, "spin": 0, "armed": True, "issued_ms": 0, "ttl_ms": 1000, "cmd_seq": 7, "server_time_ms": 0},
        0,
    )
    moving = model.outputs(200, {"d": 150, "d_status": "ok"})
    held = model.outputs(1000, {"d": 150, "d_status": "ok"})
    assert moving["stopped"] is False
    assert held["stopped"] is True
    assert held["reason"] == "ttl"
    assert held["v"] == 0
    assert model.ack_seq == 7


def test_standalone_sim_has_no_server_dependency():
    subprocess.check_call([sys.executable, "tools/build_sim_standalone.py"], cwd=ROOT)
    text = (ROOT / "dashboard" / "static" / "sim_standalone.html").read_text(encoding="utf-8")
    assert "RobotWorld" in text
    assert '"name": "factory"' in text or "factory" in text
    assert "<script src=" not in text and "<link " not in text
    assert "Go to" in text and "Robot camera" in text
    assert "RobotSimRender" in text and "SIM_SCENARIOS" in text and "<nav" not in text


def test_node_parity_when_node_exists():
    node = subprocess.run(["node", "tests/js/parity.mjs"], cwd=ROOT, capture_output=True, text=True)
    assert node.returncode == 0, node.stderr
    assert "parity ok" in node.stdout
