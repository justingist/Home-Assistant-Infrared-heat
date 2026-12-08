"""Button: confirm that the unit matches what Home Assistant shows."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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
    async_add_entities([MarkInSyncButton(c)])


class MarkInSyncButton(HeatPumpEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:check-decagram"

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "mark_in_sync", "Confirm state is in sync")

    async def async_press(self) -> None:
        self.controller.mark_in_sync()
