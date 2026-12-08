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

from custom_components.ir_heat_pump.const import (
    DEFAULT_ENTITIES,
    DEFAULT_OPTIONS,
    DOMAIN,
    OPT_POWER_ON_DELAY,
    OPT_PRESS_DELAY,
)

CLIMATE = "climate.kitchen_heat_pump"
POWER = DEFAULT_ENTITIES["power_sensor"]
TEMP = DEFAULT_ENTITIES["temperature_sensor"]


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    yield


def _btn(name: str) -> str:
    return f"button.ha_kitchen_infrared_heat_pump_{name}"


async def _setup(hass: HomeAssistant):
    hass.states.async_set(TEMP, "18.0", {"unit_of_measurement": "°C"})
    hass.states.async_set(POWER, "1.0", {"unit_of_measurement": "W"})
    for door in DEFAULT_ENTITIES["door_sensors"]:
        hass.states.async_set(door, "off")
    hass.states.async_set(DEFAULT_ENTITIES["tank_full_sensor"], "off")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kitchen heat pump",
        data={"name": "Kitchen heat pump", **DEFAULT_ENTITIES},
        options={**DEFAULT_OPTIONS, OPT_PRESS_DELAY: 0.0, OPT_POWER_ON_DELAY: 0.0},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    calls = async_mock_service(hass, "button", "press")
    return entry, calls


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
    _, calls = await _setup(hass)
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
        _btn("temp"), _btn("temp"),
    ]
    state = hass.states.get(CLIMATE)
    assert state.state == "heat"
    assert state.attributes["temperature"] == 24
    assert state.attributes["pending_ir"] is False

    # Lowering the setpoint presses temp down.
    calls.clear()
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": CLIMATE, "temperature": 23}, blocking=True
    )
    await _flush(hass)
    assert [c.data["entity_id"] for c in calls] == [_btn("temp_2")]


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
    assert [c.data["entity_id"] for c in calls] == [_btn("temp")]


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
    assert result["rate_c_per_hour"]["confidence"] == "none"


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
