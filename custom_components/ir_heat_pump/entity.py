"""Base entity for the IR Heat Pump integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .controller import HeatPumpController


class HeatPumpEntity(Entity):
    """Entity bound to a controller; refreshes whenever the controller does."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, controller: HeatPumpController, key: str, name: str | None) -> None:
        self.controller = controller
        self._attr_unique_id = f"{controller.entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, controller.entry.entry_id)},
            name=controller.name,
            manufacturer="Generic",
            model="Portable heat pump (IR, one-way)",
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.controller.add_listener(self.async_write_ha_state))
