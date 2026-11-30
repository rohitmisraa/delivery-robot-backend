import hypothesis.strategies as st
from hypothesis import given

from server.config import shared_dict
from server.core.kinematics import wheel_speeds
from server.logic.decision import DecideCtx, decide
from server.logic.scoring import zone_score

CFG = shared_dict()


@given(
    edge=st.floats(min_value=-1, max_value=2, allow_nan=False),
    yolo=st.floats(min_value=-1, max_value=2, allow_nan=False),
)
def test_zone_score_stays_in_range(edge, yolo):
    score = zone_score(edge, yolo, float(CFG["EDGE_W"]))
    assert 0.0 <= score <= 1.0


@given(
    v=st.floats(min_value=-2, max_value=2, allow_nan=False),
    steer=st.floats(min_value=-3, max_value=3, allow_nan=False),
    spin=st.floats(min_value=-4, max_value=4, allow_nan=False),
)
def test_wheels_never_exceed_max(v, steer, spin):
    left, right = wheel_speeds(v, steer, spin, CFG)
    limit = float(CFG["MAX_V"]) + 1e-9
    assert -limit <= left <= limit
    assert -limit <= right <= limit


@given(distance=st.floats(min_value=0, max_value=30, allow_nan=False))
def test_close_obstacle_never_drives_forward(distance):
    command, _ctx = decide(
        {
            "sensor": {"d": distance, "d_status": "ok", "age_ms": 0},
            "scene": {"age_ms": 0, "zones": {"L": 0, "C": 0, "R": 0}, "marker": {"id": 1, "cx": 0.5, "dist_cm": 90}, "quality_flag": False},
            "mode": {"mode": "auto", "armed": True, "manual_v": 0, "manual_spin": 0, "manual_age_ms": 0},
            "mission": {"active": True, "phase": "moving", "target_marker": 1},
            "now_ms": 1000,
            "cfg": CFG,
        },
        DecideCtx(),
    )
    assert command.v <= 0
