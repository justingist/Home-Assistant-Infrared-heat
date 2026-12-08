"""Binary sensors: sync problems and compressor activity."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controller import HeatPumpController
from .entity import HeatPumpEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: HeatPumpController = entry.runtime_data
    async_add_entities([OutOfSyncSensor(c), CompressorSensor(c)])


class OutOfSyncSensor(HeatPumpEntity, BinarySensorEntity):
    """On when the IR state may not match the unit - please re-sync."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:sync-alert"

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "out_of_sync", "State may be out of sync")

    @property
    def is_on(self) -> bool:
        return self.controller.uncertain

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.controller
        return {
            "reason": c.uncertain_reason,
            "mismatch_count": c.mismatch_count,
            "assumed_state": c.assumed.as_dict(),
        }


class CompressorSensor(HeatPumpEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:heat-pump-outline"

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "compressor", "Compressor")

    @property
    def available(self) -> bool:
        return self.controller.compressor_running is not None

    @property
    def is_on(self) -> bool:
        return bool(self.controller.compressor_running)
