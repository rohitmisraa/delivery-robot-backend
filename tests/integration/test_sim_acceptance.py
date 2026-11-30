from server.config import shared_dict
from sim.engine import run_missions
from sim.world import initial_state, load_scenario, step


def test_s1_factory_three_transports():
    result = run_missions("factory", [{"type": "transport", "markers": [1, 2]}] * 3)
    assert result["completed"] == 3
    assert result["collisions"] == 0
    assert result["estops"] == 0
    assert all(trip["seconds"] < 60 for trip in result["trips"])


def test_s2_restaurant_three_deliveries():
    result = run_missions("restaurant", [{"type": "delivery", "markers": [4]}] * 3)
    assert result["completed"] == 3
    assert result["table_hits"] == 0
    assert result["collisions"] == 0


def test_s5_sensor_fault_stops_within_one_tick():
    scenario = load_scenario("factory")
    mission_state = initial_state(scenario, None, shared_dict())
    mission_state["force_sensor"] = {"d": None, "d_status": "fault", "age_ms": 0}
    mission_state = step(mission_state, scenario)
    assert mission_state["last_executed"]["stopped"] is True
    assert mission_state["last_reason"] == "R2_DIST_FAULT"
    assert abs(mission_state["pose"]["x"] - scenario["robot"]["x"]) < 1.0
