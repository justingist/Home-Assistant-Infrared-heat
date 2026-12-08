"""Climate entity: the main control surface (sends IR)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    BTN_SLEEP,
    BTN_SPEED,
    BTN_SWING,
    LABEL_COOL,
    LABEL_HEAT,
    LABEL_OFF,
    SERVICE_ESTIMATE,
    SERVICE_MARK_IN_SYNC,
    SERVICE_RESET_LEARNING,
    SERVICE_SYNC_STATE,
)
from .controller import HeatPumpController
from .entity import HeatPumpEntity

PRESET_NONE = "none"
PRESET_SLEEP = "sleep"
SWING_ON = "on"
SWING_OFF = "off"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    controller: HeatPumpController = entry.runtime_data
    async_add_entities([HeatPumpClimate(controller)])

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SYNC_STATE,
        {
            vol.Optional("power"): cv.boolean,
            vol.Optional("hvac_mode"): cv.string,
            vol.Optional("fan_mode"): cv.string,
            vol.Optional("swing"): cv.boolean,
            vol.Optional("sleep"): cv.boolean,
            vol.Optional("heat_temperature"): vol.Coerce(float),
            vol.Optional("cool_temperature"): vol.Coerce(float),
            vol.Optional("temperature"): vol.Coerce(float),
        },
        "async_sync_state",
    )
    platform.async_register_entity_service(
        SERVICE_ESTIMATE,
        {
            vol.Required("temperature"): vol.Coerce(float),
            vol.Optional("hvac_mode"): vol.In(["heat", "cool"]),
            vol.Optional("from_temperature"): vol.Coerce(float),
            vol.Optional("doors_open"): cv.boolean,
        },
        "async_estimate",
        supports_response=SupportsResponse.ONLY,
    )
    platform.async_register_entity_service(
        SERVICE_RESET_LEARNING, {}, "async_reset_learning"
    )
    platform.async_register_entity_service(SERVICE_MARK_IN_SYNC, {}, "async_mark_in_sync")


class HeatPumpClimate(HeatPumpEntity, ClimateEntity):
    """Optimistic climate entity for a one-way IR unit."""

    _attr_assumed_state = True
    _attr_preset_modes = [PRESET_NONE, PRESET_SLEEP]
    _attr_swing_modes = [SWING_OFF, SWING_ON]

    def __init__(self, controller: HeatPumpController) -> None:
        super().__init__(controller, "climate", None)
        model = controller.model
        self._attr_temperature_unit = controller.hass.config.units.temperature_unit
        self._attr_min_temp = model.min_temp
        self._attr_max_temp = model.max_temp
        self._attr_target_temperature_step = model.step
        self._attr_hvac_modes = [HVACMode.OFF] + [HVACMode(m) for m in model.mode_order]
        self._attr_fan_modes = list(model.fan_order)

    @property
    def supported_features(self) -> ClimateEntityFeature:
        c = self.controller
        features = ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        if c.has_button(BTN_SPEED):
            features |= ClimateEntityFeature.FAN_MODE
        if c.has_button(BTN_SWING):
            features |= ClimateEntityFeature.SWING_MODE
        if c.has_button(BTN_SLEEP):
            features |= ClimateEntityFeature.PRESET_MODE
        if self.controller.model.has_setpoint(self.controller.target.mode):
            features |= ClimateEntityFeature.TARGET_TEMPERATURE
        return features

    # ---------------------------------------------------------------- state
    @property
    def hvac_mode(self) -> HVACMode:
        target = self.controller.target
        return HVACMode(target.mode) if target.power else HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction:
        return HVACAction(self.controller.hvac_action)

    @property
    def current_temperature(self) -> float | None:
        return self.controller.room_temperature

    @property
    def current_humidity(self) -> float | None:
        return self.controller.room_humidity

    @property
    def target_temperature(self) -> float | None:
        return self.controller.target_setpoint

    @property
    def fan_mode(self) -> str | None:
        return self.controller.target.fan

    @property
    def swing_mode(self) -> str:
        return SWING_ON if self.controller.target.swing else SWING_OFF

    @property
    def preset_mode(self) -> str:
        return PRESET_SLEEP if self.controller.target.sleep else PRESET_NONE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.controller
        model = c.model
        setpoints = {
            f"{mode}_setpoint": c.target.setpoint(model, mode)
            for mode in model.setpoint_modes
            if mode in model.mode_order
        }
        minutes = c.minutes_to_target
        return {
            **setpoints,
            "last_mode": c.target.mode,
            "pending_ir": c.target.as_dict() != c.assumed.as_dict(),
            "state_uncertain": c.uncertain,
            "uncertain_reason": c.uncertain_reason,
            "water_tank_full": c.tank_full,
            "doors_open": c.open_doors,
            "power_w": c.power_w,
            "minutes_to_target": None if minutes is None else round(minutes),
            "learning_status": c.learner.status,
        }

    # ------------------------------------------------------------- commands
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self.controller.async_set_hvac_mode(str(hvac_mode))

    async def async_turn_on(self) -> None:
        await self.controller.async_turn_on()

    async def async_turn_off(self) -> None:
        await self.controller.async_turn_off()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        mode = kwargs.get(ATTR_HVAC_MODE)
        if mode is not None and mode != HVACMode.OFF:
            await self.controller.async_set_hvac_mode(str(mode))
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.controller.async_set_temperature(float(temp))
        elif mode == HVACMode.OFF:
            await self.controller.async_turn_off()

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self.controller.async_set_fan(fan_mode)

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        await self.controller.async_set_swing(swing_mode == SWING_ON)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self.controller.async_set_sleep(preset_mode == PRESET_SLEEP)

    # ------------------------------------------------------------- services
    async def async_sync_state(self, **kwargs: Any) -> None:
        c = self.controller
        mode = kwargs.get("hvac_mode")
        power = kwargs.get("power")
        if mode == "off":
            power, mode = False, None
        c.sync(
            power=power,
            mode=mode,
            fan=kwargs.get("fan_mode"),
            swing=kwargs.get("swing"),
            sleep=kwargs.get("sleep"),
        )
        if "temperature" in kwargs:
            c.sync(setpoint=kwargs["temperature"])
        if "heat_temperature" in kwargs:
            c.sync(setpoint=kwargs["heat_temperature"], setpoint_mode="heat")
        if "cool_temperature" in kwargs:
            c.sync(setpoint=kwargs["cool_temperature"], setpoint_mode="cool")
        c.mark_in_sync()

    async def async_estimate(self, **kwargs: Any) -> dict[str, Any]:
        c = self.controller
        target = float(kwargs["temperature"])
        current = kwargs.get("from_temperature", c.room_temperature)
        label = kwargs.get("hvac_mode")
        if label is None and current is not None:
            label = LABEL_HEAT if target > current else LABEL_COOL
        label = label or LABEL_HEAT
        minutes, est = c.estimate_minutes(label, target, current, kwargs.get("doors_open"))
        passive = c.estimate_rate(LABEL_OFF, False)
        return {
            "hvac_mode": label,
            "from_temperature": current,
            "to_temperature": target,
            "minutes": None if minutes is None else round(minutes, 1),
            "reachable": minutes is not None,
            "rate_c_per_hour": est.as_dict(),
            "passive_drift_c_per_hour": passive.as_dict(),
            "outdoor_temperature": c.outdoor_temperature,
        }

    async def async_reset_learning(self) -> None:
        self.controller.reset_learning()

    async def async_mark_in_sync(self) -> None:
        self.controller.mark_in_sync()
