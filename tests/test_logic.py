"""Tests for the Home Assistant independent logic (planner + learning).

Run with:  python -m pytest tests
(no Home Assistant install needed - the modules are loaded directly).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest

PKG = Path(__file__).resolve().parents[1] / "custom_components" / "ir_heat_pump"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"irhp_{name}", PKG / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


planner = _load("planner")
learning = _load("learning")

MODEL = planner.RemoteModel(
    mode_order=["cool", "dry", "fan_only", "heat"],
    fan_order=["low", "medium", "high"],
)


def state(**kw):
    s = planner.UnitState(**{"setpoints": {"cool": 24.0, "heat": 22.0}, **kw})
    return planner.normalise(s, MODEL)


# ------------------------------------------------------------------ planner
def test_power_on_mode_and_temp():
    cur = state(power=False, mode="cool")
    want = state(power=True, mode="heat", setpoints={"cool": 24.0, "heat": 24.0})
    presses = planner.plan(cur, want, MODEL)
    assert presses == ["power", "mode", "mode", "mode", "temp_up", "temp_up"]
    assert planner.reached(cur, want, MODEL).as_dict() == want.as_dict()


def test_power_off_keeps_pending_changes():
    cur = state(power=True, mode="heat")
    want = state(power=False, mode="cool", setpoints={"cool": 20.0, "heat": 22.0})
    assert planner.plan(cur, want, MODEL) == ["power"]


def test_per_mode_setpoint_after_mode_change():
    cur = state(power=True, mode="heat", setpoints={"heat": 22.0, "cool": 26.0})
    want = state(power=True, mode="cool", setpoints={"heat": 22.0, "cool": 24.0})
    # heat -> cool wraps around: one press. Then cool 26 -> 24.
    assert planner.plan(cur, want, MODEL) == ["mode", "temp_down", "temp_down"]


def test_shared_setpoint():
    model = planner.RemoteModel(
        mode_order=["cool", "heat"], fan_order=["low", "high"], per_mode_setpoint=False
    )
    cur = planner.normalise(planner.UnitState(power=True, mode="cool", setpoints={"shared": 20}), model)
    want = cur.copy()
    want.mode = "heat"
    assert planner.plan(cur, want, model) == ["mode"]


def test_fan_skipped_in_dry_and_clamping():
    cur = state(power=True, mode="cool", fan="low")
    want = state(power=True, mode="dry", fan="high")
    assert planner.plan(cur, want, MODEL) == ["mode"]
    s = state(power=True, mode="cool", setpoints={"cool": 30.0})
    assert planner.simulate(s, "temp_up", MODEL).setpoints["cool"] == 30.0


def test_buttons_ignored_when_off():
    s = state(power=False, mode="cool")
    assert planner.simulate(s, "mode", MODEL).mode == "cool"
    assert planner.simulate(state(power=True, sleep=True), "power", MODEL).sleep is False


def test_nothing_to_do():
    s = state(power=True, mode="heat", fan="medium", swing=True)
    assert planner.plan(s, s.copy(), MODEL) == []


def test_roundtrip_dict():
    s = state(power=True, mode="heat", swing=True)
    assert planner.UnitState.from_dict(s.as_dict()).as_dict() == s.as_dict()


# ----------------------------------------------------------------- learning
def _feed(learner, start, minutes, label, rate_per_h, temp0, doors=False, out=None):
    ts = start
    for m in range(minutes):
        ts = start + m * 60
        temp = temp0 + rate_per_h * m / 60
        learner.observe(ts, round(temp, 1), label, doors, outdoor=out, power=900)
    return ts


def test_learns_heating_rate_and_predicts():
    l = learning.ThermalLearner()
    t = 1_000_000.0
    t = _feed(l, t, 6 * 60, "heat", 1.2, 16.0)
    l.observe(t + 60, 20.0, None, False)  # close the last segment
    est = l.estimate(t, "heat")
    assert est.samples >= 8
    assert est.rate == pytest.approx(1.2, abs=0.15)
    minutes, _ = l.minutes_to(t, "heat", 18.0, 21.0)
    assert minutes == pytest.approx(150, rel=0.15)
    assert l.minutes_to(t, "heat", 22.0, 21.0)[0] == 0.0


def test_door_open_samples_are_separate():
    l = learning.ThermalLearner()
    t = 2_000_000.0
    t = _feed(l, t, 120, "heat", 1.0, 18.0)
    t = _feed(l, t + 60, 120, "heat", 0.5, 19.5, doors=True)
    l.observe(t + 60, 20.0, None, False)
    closed = l.estimate(t, "heat", False)
    opened = l.estimate(t, "heat", True)
    assert closed.rate == pytest.approx(1.0, abs=0.2)
    assert opened.rate == pytest.approx(0.5, abs=0.2)


def test_unreachable_when_no_data_or_too_slow():
    l = learning.ThermalLearner()
    assert l.minutes_to(0, "heat", 18.0, 21.0)[0] is None
    t = _feed(l, 0.0, 120, "cool", 0.0, 25.0)
    l.observe(t + 60, 25.0, None, False)
    assert l.minutes_to(t, "cool", 25.0, 22.0)[0] is None


def test_outdoor_model():
    l = learning.ThermalLearner()
    t = 0.0
    # Heating rate falls as the indoor/outdoor gap grows: rate = 2.0 - 0.1*gap
    for out in (0.0, 5.0, 10.0, 15.0):
        rate = 2.0 - 0.1 * (19.0 - out)
        t = _feed(l, t + 3600, 90, "heat", rate, 18.5, out=out)
        l.observe(t + 60, 20.0, None, False)
    est = l.estimate(t, "heat", False, room=19.0, outdoor=5.0)
    assert est.method == "model"
    assert est.rate == pytest.approx(0.6, abs=0.2)


def test_sessions():
    l = learning.ThermalLearner()
    l.start_session(0, "heat", 18.0, 21.0, energy=10.0, predicted=60)
    l.update_session(600, doors_open=True, tank_full=False)
    assert not l.session_reached(20.5)
    assert l.session_reached(21.0)
    rec = l.end_session(3000, 21.0, 10.6, "reached")
    assert rec["minutes"] == 50
    assert rec["energy_kwh"] == pytest.approx(0.6)
    assert rec["door_open_min"] == 10
    assert rec["kwh_per_degree"] == pytest.approx(0.2)
    restored = learning.ThermalLearner(l.as_dict())
    assert restored.sessions[-1] == rec
