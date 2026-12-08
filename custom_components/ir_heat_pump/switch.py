"""Sync switches: tell HA power / swing / sleep as the unit really is (no IR)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controller import HeatPumpController
from .entity import HeatPumpEntity

FIELDS = {
    "power": ("Sync power", "mdi:power-sleep"),
    "swing": ("Sync swing", "mdi:arrow-oscillating"),
    "sleep": ("Sync sleep", "mdi:sleep"),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: HeatPumpController = entry.runtime_data
    async_add_entities(SyncSwitch(c, field) for field in FIELDS)


class SyncSwitch(HeatPumpEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, c: HeatPumpController, field: str) -> None:
        name, icon = FIELDS[field]
        super().__init__(c, f"sync_{field}", name)
        self._field = field
        self._attr_icon = icon

    @property
    def is_on(self) -> bool:
        return bool(getattr(self.controller.assumed, self._field))

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.controller.sync(**{self._field: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.controller.sync(**{self._field: False})
