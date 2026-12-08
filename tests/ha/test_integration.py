"""Integration tests that run the component inside Home Assistant.

Needs: pip install pytest-homeassistant-custom-component
Run:   python -m pytest tests/ha -p no:cacheprovider
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.ir_heat_pump.const import (
    DEFAULT_ENTITIES,
    DEFAULT_OPTIONS,
    DOMAIN,
    OPT_POWER_ON_DELAY,
    OPT_PRESS_DELAY,
    OPT_TEMP_UNIT,
    OPT_TEMP_WAKE,
    OPT_TEMP_WAKE_DELAY,
)

CLIMATE = "climate.kitchen_heat_pump"
POWER = DEFAULT_ENTITIES["power_sensor"]
TEMP = DEFAULT_ENTITIES["temperature_sensor"]


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    yield


def _btn(name: str) -> str:
    return f"button.ha_kitchen_infrared_heat_pump_{name}"


async def _setup(hass: HomeAssistant, temp: str = "18.0", temp_unit: str = "°C", **options):
    hass.states.async_set(TEMP, temp, {"unit_of_measurement": temp_unit})
    hass.states.async_set(POWER, "1.0", {"unit_of_measurement": "W"})
    for door in DEFAULT_ENTITIES["door_sensors"]:
        hass.states.async_set(door, "off")
    hass.states.async_set(DEFAULT_ENTITIES["tank_full_sensor"], "off")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kitchen heat pump",
        data={"name": "Kitchen heat pump", **DEFAULT_ENTITIES},
        options={
            **DEFAULT_OPTIONS,
            OPT_PRESS_DELAY: 0.0,
            OPT_POWER_ON_DELAY: 0.0,
            OPT_TEMP_WAKE_DELAY: 0.0,
            **options,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    calls = async_mock_service(hass, "button", "press")
    return entry, calls


def _close_temp_menu(entry) -> None:
    """Pretend the unit's setpoint display has timed out."""
    entry.runtime_data._temp_menu_until = 0.0


async def _flush(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()


async def test_config_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Kitchen heat pump", **DEFAULT_ENTITIES}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["mode_order"] == DEFAULT_OPTIONS["mode_order"]


async def test_options_flow_validates(hass: HomeAssistant) -> None:
    entry, _ = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    bad = {**DEFAULT_OPTIONS, "mode_order": "cool, banana"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], bad)
    assert result["errors"] == {"mode_order": "invalid_mode_order"}


async def test_heat_command_presses_buttons(hass: HomeAssistant) -> None:
    entry, calls = await _setup(hass)
    state = hass.states.get(CLIMATE)
    assert state is not None
    assert state.state == "off"
    assert state.attributes["current_temperature"] == 18.0

    await hass.services.async_call(
        "climate", "set_hvac_mode", {"entity_id": CLIMATE, "hvac_mode": "heat"}, blocking=True
    )
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 24}, blocking=True
    )
    await _flush(hass)

    entities = [c.data["entity_id"] for c in calls]
    assert entities == [
        _btn("power"),
        _btn("mode"), _btn("mode"), _btn("mode"),
        _btn("temp"),  # opens the setpoint display
        _btn("temp"), _btn("temp"),
    ]
    state = hass.states.get(CLIMATE)
    assert state.state == "heat"
    assert state.attributes["temperature"] == 24
    assert state.attributes["pending_ir"] is False

    # A moment later, while the display is still open: no extra press.
    calls.clear()
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 25}, blocking=True
    )
    assert [c.data["entity_id"] for c in calls] == [_btn("temp")]

    # Later, once the display has closed, lowering it opens the display first.
    _close_temp_menu(entry)
    calls.clear()
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 23}, blocking=True
    )
    await _flush(hass)
    assert [c.data["entity_id"] for c in calls] == [_btn("temp_2")] * 3


async def test_sync_entities_send_nothing(hass: HomeAssistant) -> None:
    _, calls = await _setup(hass)
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.kitchen_heat_pump_sync_mode", "option": "heat"},
        blocking=True,
    )
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.kitchen_heat_pump_sync_heat_setpoint", "value": 21},
        blocking=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.kitchen_heat_pump_sync_power"}, blocking=True
    )
    await _flush(hass)
    assert calls == []
    state = hass.states.get(CLIMATE)
    assert state.state == "heat"
    assert state.attributes["temperature"] == 21

    # Now a real change only needs the difference.
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 22}, blocking=True
    )
    await _flush(hass)
    assert [c.data["entity_id"] for c in calls] == [_btn("temp")] * 2


async def test_sync_service_and_estimate(hass: HomeAssistant) -> None:
    _, calls = await _setup(hass)
    await hass.services.async_call(
        DOMAIN, "sync_state",
        {"entity_id": CLIMATE, "power": True, "hvac_mode": "cool", "cool_temperature": 25},
        blocking=True,
    )
    state = hass.states.get(CLIMATE)
    assert state.state == "cool"
    assert state.attributes["temperature"] == 25
    assert calls == []

    response = await hass.services.async_call(
        DOMAIN, "estimate_time_to_temperature",
        {"entity_id": CLIMATE, "temperature": 21},
        blocking=True, return_response=True,
    )
    result = response[CLIMATE]
    assert result["hvac_mode"] == "heat"
    assert result["minutes"] is None  # nothing learned yet
    assert result["rate_per_hour"]["confidence"] == "none"


async def test_external_raw_button_press_is_tracked(hass: HomeAssistant) -> None:
    await _setup(hass)
    hass.states.async_set(_btn("power"), "2026-01-01T00:00:00+00:00")
    await hass.async_block_till_done()
    hass.states.async_set(_btn("power"), "2026-01-01T00:01:00+00:00")
    await hass.async_block_till_done()
    assert hass.states.get(CLIMATE).state == "cool"  # power toggled on, last mode


async def test_power_verification_flags_problem(hass: HomeAssistant) -> None:
    _, calls = await _setup(hass)
    await hass.services.async_call(
        "climate", "turn_on", {"entity_id": CLIMATE}, blocking=True
    )
    await _flush(hass)
    assert [c.data["entity_id"] for c in calls] == [_btn("power")]
    # Meter still says off after the verify delay -> retry once.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=95))
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in calls] == [_btn("power")] * 2
    # Still off after the retry -> give up, show off and flag problem.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=200))
    await hass.async_block_till_done()
    assert hass.states.get(CLIMATE).state == "off"
    assert hass.states.get("binary_sensor.kitchen_heat_pump_state_may_be_out_of_sync").state == "on"


async def test_hvac_action_from_power(hass: HomeAssistant) -> None:
    await _setup(hass)
    await hass.services.async_call(
        DOMAIN, "sync_state", {"entity_id": CLIMATE, "power": True, "hvac_mode": "heat"},
        blocking=True,
    )
    hass.states.async_set(POWER, "900")
    await hass.async_block_till_done()
    assert hass.states.get(CLIMATE).attributes["hvac_action"] == "heating"
    hass.states.async_set(POWER, "40")
    await hass.async_block_till_done()
    assert hass.states.get(CLIMATE).attributes["hvac_action"] == "idle"
    hass.states.async_set(DEFAULT_ENTITIES["tank_full_sensor"], "on")
    hass.states.async_set(POWER, "900")
    await hass.async_block_till_done()
    attrs = hass.states.get(CLIMATE).attributes
    assert attrs["hvac_action"] == "idle"
    assert attrs["water_tank_full"] is True


# ------------------------------------------------------------------ Fahrenheit
FAHRENHEIT_UNIT = {OPT_TEMP_UNIT: "°F", "min_temp": 61.0, "max_temp": 86.0}


async def test_config_flow_defaults_to_fahrenheit(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Kitchen heat pump", **DEFAULT_ENTITIES}
    )
    opts = result["options"]
    assert (opts[OPT_TEMP_UNIT], opts["min_temp"], opts["max_temp"]) == ("°F", 61.0, 86.0)


async def test_fahrenheit_unit_and_sensor(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    _, calls = await _setup(hass, temp="64.4", temp_unit="°F", **FAHRENHEIT_UNIT)
    state = hass.states.get(CLIMATE)
    assert state.attributes["current_temperature"] == 64  # HA shows whole °F
    assert state.attributes["min_temp"] == 61
    assert state.attributes["max_temp"] == 86

    await hass.services.async_call(
        "climate", "set_hvac_mode", {"entity_id": CLIMATE, "hvac_mode": "heat"}, blocking=True
    )
    assert hass.states.get(CLIMATE).attributes["temperature"] == 72  # °F default
    calls.clear()
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 75}, blocking=True
    )
    # One press to open the display, then one per °F.
    assert [c.data["entity_id"] for c in calls] == [_btn("temp")] * 4

    # Sync numbers and the sync action take °F too.
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.kitchen_heat_pump_sync_heat_setpoint", "value": 70},
        blocking=True,
    )
    assert hass.states.get(CLIMATE).attributes["temperature"] == 70
    await hass.services.async_call(
        DOMAIN, "sync_state", {"entity_id": CLIMATE, "heat_temperature": 68}, blocking=True
    )
    assert hass.states.get(CLIMATE).attributes["temperature"] == 68
    assert hass.states.get(CLIMATE).attributes["heat_setpoint"] == 68


async def test_celsius_unit_in_fahrenheit_home(hass: HomeAssistant) -> None:
    """Heat pump shows °C but Home Assistant is set to °F."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    _, calls = await _setup(hass, temp="64.4", temp_unit="°F")
    await hass.services.async_call(
        DOMAIN, "sync_state",
        {"entity_id": CLIMATE, "power": True, "hvac_mode": "heat", "heat_temperature": 71.6},
        blocking=True,
    )
    state = hass.states.get(CLIMATE)
    assert state.attributes["temperature"] == 72  # 22 °C shown in °F
    assert state.attributes["current_temperature"] == 64
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 75.2}, blocking=True
    )
    # 75.2 °F = 24 °C: open the display, then two presses of a 1 °C remote.
    assert [c.data["entity_id"] for c in calls] == [_btn("temp")] * 3


async def test_learning_in_fahrenheit(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry, _ = await _setup(hass, temp="64.4", temp_unit="°F", **FAHRENHEIT_UNIT)
    learner = entry.runtime_data.learner
    import time

    start = time.time() - 4 * 3600
    for m in range(3 * 60):  # heat: +1 °C/h, readings arrive in °C internally
        learner.observe(start + m * 60, round(18.0 + m / 60, 2), "heat", False, power=900)
    learner.observe(start + 3 * 3600 + 60, 21.0, None, False)

    response = await hass.services.async_call(
        DOMAIN, "estimate_time_to_temperature",
        {"entity_id": CLIMATE, "temperature": 68, "from_temperature": 64.4},
        blocking=True, return_response=True,
    )
    result = response[CLIMATE]
    assert result["temperature_unit"] == "°F"
    assert result["rate_per_hour"]["rate"] == pytest.approx(1.8, abs=0.2)
    assert result["minutes"] == pytest.approx(120, rel=0.12)  # 3.6 °F at 1.8 °F/h

    entry.runtime_data._notify()
    await hass.async_block_till_done()
    rate = hass.states.get("sensor.kitchen_heat_pump_heating_rate")
    assert rate.attributes["unit_of_measurement"] == "°F/h"
    assert float(rate.state) == pytest.approx(1.8, abs=0.2)


async def test_switching_unit_converts_setpoints(hass: HomeAssistant) -> None:
    entry, _ = await _setup(hass)
    await hass.services.async_call(
        DOMAIN, "sync_state",
        {"entity_id": CLIMATE, "power": True, "hvac_mode": "heat", "heat_temperature": 22},
        blocking=True,
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**DEFAULT_OPTIONS, **entry.options, OPT_PRESS_DELAY: 0.2, OPT_TEMP_UNIT: "°F"}
    )
    assert result["data"]["min_temp"] == 61.0
    assert result["data"]["max_temp"] == 86.0
    await hass.async_block_till_done()
    state = hass.states.get(CLIMATE)
    # 22 °C -> 71.6 °F, snapped to the remote's 1 °F step; shown in HA's °C.
    assert entry.runtime_data.target.setpoints["heat"] == 72.0
    assert state.attributes["temperature"] == pytest.approx(22.2, abs=0.1)


# ------------------------------------------------------- setpoint display
async def test_temp_wake_press_can_be_turned_off(hass: HomeAssistant) -> None:
    _, calls = await _setup(hass, **{OPT_TEMP_WAKE: False})
    await hass.services.async_call(
        DOMAIN, "sync_state",
        {"entity_id": CLIMATE, "power": True, "hvac_mode": "heat", "heat_temperature": 22},
        blocking=True,
    )
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 24}, blocking=True
    )
    assert [c.data["entity_id"] for c in calls] == [_btn("temp")] * 2


async def test_external_temp_press_opens_display_first(hass: HomeAssistant) -> None:
    await _setup(hass)
    await hass.services.async_call(
        DOMAIN, "sync_state",
        {"entity_id": CLIMATE, "power": True, "hvac_mode": "heat", "heat_temperature": 22},
        blocking=True,
    )
    hass.states.async_set(_btn("temp"), "unknown")  # never pressed yet
    await hass.async_block_till_done()
    for minute in range(3):  # three outside presses of the raw temp-up button
        hass.states.async_set(_btn("temp"), f"2026-01-01T00:0{minute}:00+00:00")
        await hass.async_block_till_done()
    # The first only opened the display.
    assert hass.states.get(CLIMATE).attributes["temperature"] == 24
