import math

import pytest

from server.config import shared_dict
from server.core.deadreckon import integrate_pose
from server.core.firmware_model import FirmwareModel
from server.core.kinematics import wheel_speeds
from server.logic.missions import advance, make_mission
from server.logic.scoring import zone_score

CFG = shared_dict()


def test_positive_spin_is_ccw():
    left, right = wheel_speeds(0, 0, 1.0, CFG)
    assert left < 0 and right > 0
    pose = integrate_pose({"x": 0.0, "y": 0.0, "theta": 0.0}, 0, 0, 1.0, 0.2, CFG)
    assert pose["theta"] > 0


def test_positive_steer_turns_right():
    left, right = wheel_speeds(0.3, 0.5, 0.0, CFG)
    assert left > right
    pose = integrate_pose({"x": 0.0, "y": 0.0, "theta": 0.0}, 0.3, 0.5, 0.0, 0.5, CFG)
    assert pose["theta"] < 0


def test_zone_score_matches_the_formula():
    assert zone_score(0.2, 0.9, 0.8) == pytest.approx(0.72)
    assert zone_score(0.9, 0.1, 0.8) == 0.9
    assert zone_score(2, -1, 0.8) == 1.0


def test_transport_confirm_dwell_and_home():
    mission = make_mission("transport", [1, 2], 0, cfg=CFG)
    assert mission["phase"] == "moving"
    assert mission["target_marker"] == 1
    seen = {"id": 1, "cx": 0.5, "dist_cm": 30}
    for _ in range(3):
        mission, events = advance(mission, {"marker": seen}, 100, 1000, CFG)
    assert "arrived" in events
    assert mission["phase"] == "awaiting_confirm"
    mission, events = advance(mission, {"marker": seen, "confirm": True}, 100, 1100, CFG)
    assert mission["phase"] == "moving" and mission["target_marker"] == 2
    drop = {"id": 2, "cx": 0.5, "dist_cm": 20}
    for _ in range(3):
        mission, _events = advance(mission, {"marker": drop}, 100, 2000, CFG)
    assert mission["phase"] == "dwelling"
    mission, _events = advance(mission, {}, int(CFG["MISSION_DWELL_MS"]), 4000, CFG)
    assert mission["phase"] == "returning"
    assert mission["target_marker"] == int(CFG["HOME_MARKER_ID"])


def test_search_times_out():
    mission = make_mission("delivery", [4], 0, cfg=CFG)
    mission, events = advance(mission, {"marker": None}, 100, 100, CFG)
    assert mission["phase"] == "searching"
    mission, events = advance(mission, {"marker": None}, int(CFG["SEARCH_TIMEOUT_MS"]), 9000, CFG)
    assert mission["phase"] == "failed"
    assert "failed" in events


def test_firmware_stops_when_the_server_goes_quiet():
    model = FirmwareModel(CFG)
    for index in range(10):
        issued = index * 50
        command = {
            "v": 0.4,
            "e": 0.0,
            "spin": 0.0,
            "armed": True,
            "issued_ms": issued,
            "server_time_ms": issued,
            "ttl_ms": 1000,
            "cmd_seq": index + 1,
        }
        model.apply_command(command, issued)
        live = model.outputs(issued, {"d": 100, "d_status": "ok"})
        assert live["stopped"] is False
        dead = model.outputs(issued + 1000, {"d": 100, "d_status": "ok"})
        assert dead["stopped"] is True
        assert dead["reason"] == "ttl"


def test_sensor_fault_stops_and_a_single_timeout_does_not():
    model = FirmwareModel(CFG)
    command = {"v": 0.3, "e": 0, "spin": 0, "armed": True, "issued_ms": 0, "server_time_ms": 0, "ttl_ms": 1000, "cmd_seq": 1}
    for _ in range(5):
        model.apply_command(command, 0)
        assert model.classify_echo(False, 0) == "far"
        moving = model.outputs(0, {"d": None, "d_status": "far"})
        assert moving["v"] > 0
        assert model.classify_echo(False, 500) == "fault"
        stopped = model.outputs(10, {"d": None, "d_status": "fault"})
        assert stopped["stopped"] is True
        model.classify_echo(True, 600)


def test_forward_block_allows_spin():
    model = FirmwareModel(CFG)
    command = {"v": 0.4, "e": 0, "spin": 0.4, "armed": True, "issued_ms": 0, "server_time_ms": 0, "ttl_ms": 1000, "cmd_seq": 3}
    model.apply_command(command, 0)
    out = model.outputs(0, {"d": 10, "d_status": "ok"})
    assert out["spin"] == 0.4
    command["spin"] = 0
    model.apply_command(command, 0)
    blocked = model.outputs(0, {"d": 10, "d_status": "ok"})
    assert blocked["v"] == 0


def test_estop_clears_only_when_armed():
    model = FirmwareModel(CFG)
    model.apply_command({"v": 0, "e": 0, "spin": 0, "armed": False, "issued_ms": 0, "server_time_ms": 0, "ttl_ms": 1000, "cmd_seq": 1}, 0)
    assert model.outputs(0, {"d": 100, "d_status": "ok"})["reason"] == "estop"
    model.apply_command({"v": 0.2, "e": 0, "spin": 0, "armed": True, "issued_ms": 10, "server_time_ms": 10, "ttl_ms": 1000, "cmd_seq": 2, "mode": "manual"}, 10)
    assert model.estop is False
    assert model.outputs(10, {"d": 100, "d_status": "ok"})["v"] == 0.2


def test_heading_wrap_stays_in_range():
    pose = {"x": 0.0, "y": 0.0, "theta": math.pi - 0.01}
    pose = integrate_pose(pose, 0, 0, 1.0, 0.1, CFG)
    assert -math.pi < pose["theta"] <= math.pi


def test_goto_visits_each_marker_then_finishes():
    mission = make_mission("goto", [1, 2], 0, cfg=CFG)
    assert mission["phase"] == "moving" and mission["target_marker"] == 1
    for target, dist in ((1, 30), (2, 25)):
        seen = {"id": target, "cx": 0.5, "dist_cm": dist}
        for tick in range(3):
            mission, _events = advance(mission, {"marker": seen}, 100, 100 * tick, CFG)
    assert mission["phase"] == "done" and not mission["active"]


def test_goto_home_is_a_return_and_loop_restarts():
    mission = make_mission("goto", [0], 0, cfg=CFG)
    assert mission["phase"] == "returning"
    looping = make_mission("goto", [4], 0, cfg=CFG, loop=True)
    seen = {"id": 4, "cx": 0.5, "dist_cm": 20}
    for tick in range(3):
        looping, _events = advance(looping, {"marker": seen}, 100, 100 * tick, CFG)
    assert looping["active"] and looping["index"] == 0


def test_goto_needs_a_marker():
    with pytest.raises(ValueError):
        make_mission("goto", [], 0, cfg=CFG)
