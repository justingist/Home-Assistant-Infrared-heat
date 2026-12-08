"""Sync selects: tell HA the mode / fan speed the unit really has (no IR)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controller import HeatPumpController
from .entity import HeatPumpEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: HeatPumpController = entry.runtime_data
    async_add_entities([SyncMode(c), SyncFan(c)])


class SyncMode(HeatPumpEntity, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:sync"

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "sync_mode", "Sync mode")
        self._attr_options = list(c.model.mode_order)

    @property
    def current_option(self) -> str:
        return self.controller.assumed.mode

    async def async_select_option(self, option: str) -> None:
        self.controller.sync(mode=option)


class SyncFan(HeatPumpEntity, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:fan-alert"

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "sync_fan", "Sync fan speed")
        self._attr_options = list(c.model.fan_order)

    @property
    def current_option(self) -> str:
        return self.controller.assumed.fan

    async def async_select_option(self, option: str) -> None:
        self.controller.sync(fan=option)
