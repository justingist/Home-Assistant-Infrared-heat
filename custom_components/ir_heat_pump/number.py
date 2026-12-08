"""Sync numbers: tell HA the setpoint the unit really has (no IR sent)."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controller import HeatPumpController
from .entity import HeatPumpEntity
from .planner import SHARED_KEY


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: HeatPumpController = entry.runtime_data
    model = c.model
    if model.per_mode_setpoint:
        modes = [m for m in model.mode_order if model.has_setpoint(m)]
        async_add_entities(SyncSetpoint(c, m) for m in modes)
    else:
        async_add_entities([SyncSetpoint(c, None)])


class SyncSetpoint(HeatPumpEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:thermometer-check"
    _attr_device_class = NumberDeviceClass.TEMPERATURE

    def __init__(self, c: HeatPumpController, mode: str | None) -> None:
        label = mode.replace("_", " ") if mode else ""
        name = f"Sync {label} setpoint".replace("  ", " ")
        super().__init__(c, f"sync_setpoint_{mode or SHARED_KEY}", name)
        self._mode = mode
        self._attr_native_min_value = c.model.min_temp
        self._attr_native_max_value = c.model.max_temp
        self._attr_native_step = c.model.step
        # Setpoints are in the heat pump's unit; HA converts for display.
        self._attr_native_unit_of_measurement = c.unit

    def _sp_mode(self) -> str:
        if self._mode:
            return self._mode
        model = self.controller.model
        return next((m for m in model.mode_order if model.has_setpoint(m)), "cool")

    @property
    def native_value(self) -> float | None:
        return self.controller.assumed.setpoint(self.controller.model, self._sp_mode())

    async def async_set_native_value(self, value: float) -> None:
        self.controller.sync(setpoint=value, setpoint_mode=self._sp_mode())
