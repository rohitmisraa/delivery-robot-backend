import hypothesis.strategies as st
from hypothesis import given, settings

from server.config import shared_dict
from server.logic.decision import DecideCtx, decide

CFG = shared_dict()
MAX_V = float(CFG["MAX_V"])
MAX_SPIN = float(CFG["MAX_SPIN"])


def auto(**kwargs):
    inputs = {
        "sensor": {"d": 200.0, "d_status": "ok", "age_ms": 0},
        "scene": {
            "age_ms": 0,
            "zones": {"L": 0.0, "C": 0.0, "R": 0.0},
            "marker": None,
            "markers": [],
            "quality_flag": False,
        },
        "mode": {"mode": "auto", "armed": True, "manual_v": 0.0, "manual_spin": 0.0, "manual_age_ms": 0},
        "mission": {"active": False, "phase": "idle", "target_marker": None},
        "now_ms": 10_000,
        "cfg": CFG,
    }
    for key, value in kwargs.items():
        if isinstance(value, dict) and isinstance(inputs.get(key), dict):
            inputs[key].update(value)
        else:
            inputs[key] = value
    return inputs


def test_estop_and_disarmed_are_zero():
    for mode in ({"mode": "estop", "armed": True}, {"mode": "auto", "armed": False}):
        command, _ctx = decide(auto(mode=mode), DecideCtx())
        assert command.reason == "R1_ESTOP"
        assert command.v == 0 and command.spin == 0 and command.armed is False


def test_distance_fault_and_stale_stop():
    fault, _ctx = decide(auto(sensor={"d": None, "d_status": "fault", "age_ms": 0}), DecideCtx())
    stale, _ctx = decide(auto(sensor={"d": 10, "d_status": "ok", "age_ms": 5000}), DecideCtx())
    assert fault.reason == "R2_DIST_FAULT" and fault.v == 0
    assert stale.reason == "R2_DIST_STALE" and stale.spin == 0


def test_close_obstacle_stops_even_without_a_scene():
    command, _ctx = decide(auto(sensor={"d": 20, "d_status": "ok", "age_ms": 0}, scene=None), DecideCtx())
    assert command.reason == "R5_STOP_SPIN"
    assert command.v == 0 and command.spin == 0


def test_close_obstacle_spins_toward_the_freer_side():
    left, _ctx = decide(
        auto(sensor={"d": 20, "d_status": "ok", "age_ms": 0}, scene={"zones": {"L": 0.1, "C": 0.2, "R": 0.9}}),
        DecideCtx(),
    )
    right, _ctx = decide(
        auto(sensor={"d": 20, "d_status": "ok", "age_ms": 0}, scene={"zones": {"L": 0.9, "C": 0.2, "R": 0.1}}),
        DecideCtx(),
    )
    assert left.spin > 0
    assert right.spin < 0
    assert left.v == 0 and right.v == 0


def test_manual_is_clamped_and_deadman_stops():
    held, _ctx = decide(
        auto(mode={"mode": "manual", "armed": True, "manual_v": 9, "manual_spin": -9, "manual_age_ms": 0}),
        DecideCtx(),
    )
    assert held.reason == "R3_MANUAL"
    assert held.v == MAX_V and held.spin == -MAX_SPIN
    dead, _ctx = decide(
        auto(mode={"mode": "manual", "armed": True, "manual_v": 0.2, "manual_spin": 0, "manual_age_ms": 5000}),
        DecideCtx(),
    )
    assert dead.reason == "R3_DEADMAN" and dead.v == 0


def test_stale_scene_keeps_last_heading_slowly():
    command, ctx = decide(auto(scene=None), DecideCtx(last_e=-0.3))
    assert command.reason == "R4_SCENE_STALE"
    assert command.v == MAX_V * float(CFG["SLOW_FACTOR"])
    assert command.e == -0.3
    assert ctx.last_e == -0.3


def test_avoid_latch_holds_then_releases():
    blocked = auto(
        now_ms=0,
        sensor={"d": 100, "d_status": "ok", "age_ms": 0},
        scene={"zones": {"L": 0.1, "C": 0.9, "R": 0.8}},
    )
    command, ctx = decide(blocked, DecideCtx())
    assert command.reason == "R6_AVOID" and ctx.avoid_side == "L" and ctx.avoid_latched
    clear = auto(now_ms=500, scene={"zones": {"L": 0.1, "C": 0.1, "R": 0.1}})
    command, ctx = decide(clear, ctx)
    assert ctx.avoid_latched and command.reason == "R6_AVOID"
    later = auto(now_ms=1200, scene={"zones": {"L": 0.0, "C": 0.1, "R": 0.0}})
    command, ctx = decide(later, ctx)
    assert ctx.avoid_latched is False
    assert command.reason != "R6_AVOID"


def test_far_search_does_not_drive_forward():
    inputs = auto(
        sensor={"d": None, "d_status": "far", "age_ms": 0},
        mission={"active": True, "phase": "searching", "target_marker": 1},
    )
    command, _ctx = decide(inputs, DecideCtx())
    assert command.reason == "R9_SEARCH"
    assert command.v == 0 and command.spin > 0


def test_dwell_holds():
    command, _ctx = decide(auto(mission={"active": True, "phase": "dwelling", "target_marker": 2}), DecideCtx())
    assert command.reason == "R_HOLD" and command.v == 0


def test_track_and_cruise():
    cruise, _ctx = decide(auto(), DecideCtx())
    assert cruise.reason == "R9_CRUISE" and cruise.v == MAX_V
    tracked, _ctx = decide(
        auto(
            mission={"active": True, "phase": "moving", "target_marker": 4},
            scene={"marker": {"id": 4, "cx": 0.8, "dist_cm": 200}, "markers": [{"id": 4, "cx": 0.8, "dist_cm": 200}]},
        ),
        DecideCtx(),
    )
    assert tracked.reason == "R8_TRACK" and tracked.e > 0


@given(
    distance=st.floats(min_value=0, max_value=30, allow_nan=False, allow_infinity=False),
    center=st.floats(min_value=0, max_value=1, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=40, deadline=None)
def test_never_drives_into_a_close_obstacle(distance, center):
    command, _ctx = decide(
        auto(sensor={"d": distance, "d_status": "ok", "age_ms": 0}, scene={"zones": {"L": 0.2, "C": center, "R": 0.2}}),
        DecideCtx(),
    )
    assert command.v <= 1e-9


@given(
    speed=st.floats(min_value=-5, max_value=5, allow_nan=False, allow_infinity=False),
    spin=st.floats(min_value=-5, max_value=5, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=30, deadline=None)
def test_outputs_stay_inside_the_envelope(speed, spin):
    command, _ctx = decide(
        auto(mode={"mode": "manual", "armed": True, "manual_v": speed, "manual_spin": spin, "manual_age_ms": 0}),
        DecideCtx(),
    )
    assert abs(command.v) <= MAX_V + 1e-9
    assert abs(command.spin) <= MAX_SPIN + 1e-9


def test_same_inputs_same_command():
    inputs = auto()
    first, ctx_a = decide(inputs, DecideCtx())
    second, ctx_b = decide(inputs, DecideCtx())
    assert first.to_dict() == second.to_dict()
    assert ctx_a.to_dict() == ctx_b.to_dict()
