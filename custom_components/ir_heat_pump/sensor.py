"""Sensors: time-to-temperature estimates and what has been learned."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import LABEL_COOL, LABEL_HEAT, LABEL_OFF
from .controller import HeatPumpController
from .entity import HeatPumpEntity

RATE_UNIT = "°C/h"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: HeatPumpController = entry.runtime_data
    async_add_entities(
        [
            TimeToTargetSensor(c),
            TargetEtaSensor(c),
            RateSensor(c, LABEL_HEAT, "Heating rate", "mdi:thermometer-chevron-up"),
            RateSensor(c, LABEL_COOL, "Cooling rate", "mdi:thermometer-chevron-down"),
            RateSensor(c, LABEL_OFF, "Passive drift rate", "mdi:home-thermometer-outline"),
            LastSessionSensor(c),
            LearningStatusSensor(c),
        ]
    )


class TimeToTargetSensor(HeatPumpEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:timer-sand"

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "time_to_target", "Time to target")

    @property
    def native_value(self) -> int | None:
        minutes = self.controller.minutes_to_target
        return None if minutes is None else round(minutes)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.controller
        label = c.active_label
        attrs: dict[str, Any] = {
            "direction": label,
            "target": c.target_setpoint,
            "doors_open": c.open_doors,
        }
        if label and c.target_setpoint is not None:
            _, est = c.estimate_minutes(label, c.target_setpoint)
            attrs.update(est.as_dict())
            if c.target_setpoint is not None and c.room_temperature is not None:
                attrs["reachable"] = self.native_value is not None
        if c.learner.session:
            attrs["session_started"] = dt_util.utc_from_timestamp(
                c.learner.session["start"]
            ).isoformat()
            attrs["session_predicted_min"] = c.learner.session["predicted_min"]
        return attrs


class TargetEtaSensor(HeatPumpEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-end"

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "target_eta", "Target reached at")

    @property
    def native_value(self) -> datetime | None:
        minutes = self.controller.minutes_to_target
        if minutes is None:
            return None
        # Round to the minute so the state does not change on every tick.
        eta = dt_util.utcnow() + timedelta(minutes=minutes)
        return eta.replace(second=0, microsecond=0)


class RateSensor(HeatPumpEntity, SensorEntity):
    _attr_native_unit_of_measurement = RATE_UNIT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, c: HeatPumpController, label: str, name: str, icon: str) -> None:
        super().__init__(c, f"rate_{label}", name)
        self._label = label
        self._attr_icon = icon

    @property
    def native_value(self) -> float | None:
        est = self.controller.estimate_rate(self._label, doors_open=False)
        return None if est.samples == 0 else round(est.rate, 3)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.controller
        closed = c.estimate_rate(self._label, doors_open=False)
        opened = c.estimate_rate(self._label, doors_open=True)
        attrs = {
            "samples": closed.samples,
            "method": closed.method,
            "confidence": closed.confidence,
            "rate_with_door_open": None if opened.samples == 0 else round(opened.rate, 3),
            "samples_with_door_open": opened.samples,
        }
        if closed.samples and opened.samples:
            attrs["door_open_effect"] = round(opened.rate - closed.rate, 3)
        return attrs


class LastSessionSensor(HeatPumpEntity, SensorEntity):
    """Duration of the last warm-up / cool-down, with a short history."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:history"
    _unrecorded_attributes = frozenset({"history"})

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "last_session", "Last warm-up/cool-down")

    @property
    def native_value(self) -> float | None:
        session = self.controller.last_session
        return None if session is None else session["minutes"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        session = self.controller.last_session
        if session is None:
            return {}
        attrs = {
            k: v for k, v in session.items() if k not in ("start", "end")
        }
        attrs["started"] = dt_util.utc_from_timestamp(session["start"]).isoformat()
        attrs["ended"] = dt_util.utc_from_timestamp(session["end"]).isoformat()
        attrs["history"] = [
            {
                "when": dt_util.as_local(dt_util.utc_from_timestamp(s["start"])).strftime(
                    "%Y-%m-%d %H:%M"
                ),
                "mode": s["mode"],
                "from": s["start_temp"],
                "to": s["target"],
                "minutes": s["minutes"],
                "predicted": s["predicted_min"],
                "outcome": s["outcome"],
                "kwh": s["energy_kwh"],
                "door_open_min": s["door_open_min"],
            }
            for s in reversed(self.controller.learner.sessions[-10:])
        ]
        return attrs


class LearningStatusSensor(HeatPumpEntity, SensorEntity):
    _attr_icon = "mdi:brain"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, c: HeatPumpController) -> None:
        super().__init__(c, "learning_status", "Learning status")

    @property
    def native_value(self) -> str:
        return self.controller.learner.status[:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.controller
        return {
            "rate_samples": len(c.learner.samples),
            "sessions": len(c.learner.sessions),
            "ir_mismatches": c.mismatch_count,
        }
