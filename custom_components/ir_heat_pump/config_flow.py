"""Config flow for the IR Heat Pump integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_BTN_MODE,
    CONF_BTN_POWER,
    CONF_BTN_SLEEP,
    CONF_BTN_SPEED,
    CONF_BTN_SWING,
    CONF_BTN_TEMP_DOWN,
    CONF_BTN_TEMP_UP,
    CONF_BTN_TIMER,
    CONF_DOOR_SENSORS,
    CONF_ENERGY_SENSOR,
    CONF_HUMIDITY_SENSOR,
    CONF_NAME,
    CONF_OUTDOOR_SENSOR,
    CONF_POWER_SENSOR,
    CONF_TANK_SENSOR,
    CONF_TEMP_SENSOR,
    DEFAULT_ENTITIES,
    DEFAULT_NAME,
    DEFAULT_OPTIONS,
    DOMAIN,
    OPT_AUTO_CORRECT,
    OPT_BUTTONS_WORK_WHEN_OFF,
    OPT_COMPRESSOR_THRESHOLD,
    OPT_FAN_ORDER,
    OPT_MAX_TEMP,
    OPT_MIN_TEMP,
    OPT_MISMATCH_DURATION,
    OPT_MODE_ORDER,
    OPT_NO_FAN_MODES,
    OPT_ON_THRESHOLD,
    OPT_PER_MODE_SETPOINT,
    OPT_POWER_ON_DELAY,
    OPT_PRESS_DELAY,
    OPT_SETPOINT_MODES,
    OPT_SLEEP_RESET_ON_OFF,
    OPT_TEMP_STEP,
    OPT_VERIFY_DELAY,
    OPT_TEMP_MENU_TIMEOUT,
    OPT_TEMP_UNIT,
    OPT_TEMP_WAKE,
    OPT_TEMP_WAKE_DELAY,
    OPT_VERIFY_RETRIES,
    SUPPORTED_HVAC_MODES,
    UNIT_DEFAULTS,
)
from .planner import parse_list

_BUTTON = selector.EntitySelector(selector.EntitySelectorConfig(domain="button"))
_POWER = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", device_class="power")
)
_ENERGY = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", device_class="energy")
)
_TEMP = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
)
_HUM = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", device_class="humidity")
)
_BINARY = selector.EntitySelector(selector.EntitySelectorConfig(domain="binary_sensor"))
_DOORS = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
)



def _entities_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME): str,
            vol.Required(CONF_BTN_POWER): _BUTTON,
            vol.Required(CONF_BTN_MODE): _BUTTON,
            vol.Required(CONF_BTN_TEMP_UP): _BUTTON,
            vol.Required(CONF_BTN_TEMP_DOWN): _BUTTON,
            vol.Optional(CONF_BTN_SPEED): _BUTTON,
            vol.Optional(CONF_BTN_SWING): _BUTTON,
            vol.Optional(CONF_BTN_SLEEP): _BUTTON,
            vol.Optional(CONF_BTN_TIMER): _BUTTON,
            vol.Optional(CONF_POWER_SENSOR): _POWER,
            vol.Optional(CONF_ENERGY_SENSOR): _ENERGY,
            vol.Required(CONF_TEMP_SENSOR): _TEMP,
            vol.Optional(CONF_HUMIDITY_SENSOR): _HUM,
            vol.Optional(CONF_OUTDOOR_SENSOR): _TEMP,
            vol.Optional(CONF_TANK_SENSOR): _BINARY,
            vol.Optional(CONF_DOOR_SENSORS): _DOORS,
        }
    )


def default_options(system_unit: str) -> dict[str, Any]:
    """Default options, with the setpoint range in the unit HA is set to."""
    unit = system_unit if system_unit in UNIT_DEFAULTS else next(iter(UNIT_DEFAULTS))
    return {**DEFAULT_OPTIONS, OPT_TEMP_UNIT: unit, **UNIT_DEFAULTS[unit]}


def _convert_range(user_input: dict[str, Any], old: dict[str, Any]) -> None:
    """Switching °C/°F with an untouched range converts the range too."""
    old_unit = old.get(OPT_TEMP_UNIT, DEFAULT_OPTIONS[OPT_TEMP_UNIT])
    new_unit = user_input.get(OPT_TEMP_UNIT, old_unit)
    if new_unit == old_unit or new_unit not in UNIT_DEFAULTS:
        return
    for key in (OPT_MIN_TEMP, OPT_MAX_TEMP, OPT_TEMP_STEP):
        if float(user_input[key]) == float(old.get(key, DEFAULT_OPTIONS[key])):
            user_input[key] = UNIT_DEFAULTS[new_unit][key]


def _validate_entities(user_input: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    if user_input.get(CONF_BTN_TEMP_UP) == user_input.get(CONF_BTN_TEMP_DOWN):
        errors[CONF_BTN_TEMP_DOWN] = "same_temp_buttons"
    return errors


class HeatPumpConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_entities(user_input)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_BTN_POWER])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input[CONF_NAME], data=user_input,
                    options=default_options(self.hass.config.units.temperature_unit),
                )
        suggested = user_input or {CONF_NAME: DEFAULT_NAME, **DEFAULT_ENTITIES}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_entities_schema(), suggested),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_entities(user_input)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data=user_input, title=user_input[CONF_NAME]
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _entities_schema(), user_input or dict(entry.data)
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HeatPumpOptionsFlow()


def _options_schema() -> vol.Schema:
    modes = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=SUPPORTED_HVAC_MODES,
            multiple=True,
            mode=selector.SelectSelectorMode.LIST,
        )
    )

    def num(lo: float, hi: float, step: float, unit: str | None = None):
        return selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=lo,
                max=hi,
                step=step,
                mode=selector.NumberSelectorMode.BOX,
                **({"unit_of_measurement": unit} if unit else {}),
            )
        )

    return vol.Schema(
        {
            vol.Required(OPT_MODE_ORDER): str,
            vol.Required(OPT_FAN_ORDER): str,
            vol.Required(OPT_SETPOINT_MODES): modes,
            vol.Optional(OPT_NO_FAN_MODES): modes,
            vol.Required(OPT_PER_MODE_SETPOINT): bool,
            vol.Required(OPT_TEMP_UNIT): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(UNIT_DEFAULTS), mode=selector.SelectSelectorMode.LIST
                )
            ),
            vol.Required(OPT_MIN_TEMP): num(5, 95, 0.5),
            vol.Required(OPT_MAX_TEMP): num(10, 104, 0.5),
            vol.Required(OPT_TEMP_STEP): num(0.5, 2, 0.5),
            vol.Required(OPT_TEMP_WAKE): bool,
            vol.Required(OPT_TEMP_WAKE_DELAY): num(0, 10, 0.1, "s"),
            vol.Required(OPT_TEMP_MENU_TIMEOUT): num(1, 30, 0.5, "s"),
            vol.Required(OPT_PRESS_DELAY): num(0.2, 5, 0.1, "s"),
            vol.Required(OPT_POWER_ON_DELAY): num(0, 15, 0.5, "s"),
            vol.Required(OPT_ON_THRESHOLD): num(1, 200, 1, "W"),
            vol.Required(OPT_COMPRESSOR_THRESHOLD): num(20, 3000, 5, "W"),
            vol.Required(OPT_VERIFY_DELAY): num(15, 600, 5, "s"),
            vol.Required(OPT_VERIFY_RETRIES): num(0, 3, 1),
            vol.Required(OPT_AUTO_CORRECT): bool,
            vol.Required(OPT_MISMATCH_DURATION): num(30, 3600, 10, "s"),
            vol.Required(OPT_SLEEP_RESET_ON_OFF): bool,
            vol.Required(OPT_BUTTONS_WORK_WHEN_OFF): bool,
        }
    )


class HeatPumpOptionsFlow(OptionsFlow):
    """Behaviour of the unit (mode order, delays, thresholds...)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        old = {**DEFAULT_OPTIONS, **self.config_entry.options}
        if user_input is not None:
            _convert_range(user_input, old)
            modes = parse_list(user_input[OPT_MODE_ORDER])
            fans = parse_list(user_input[OPT_FAN_ORDER])
            if not modes or len(set(modes)) != len(modes) or any(
                m not in SUPPORTED_HVAC_MODES for m in modes
            ):
                errors[OPT_MODE_ORDER] = "invalid_mode_order"
            if not fans or len(set(fans)) != len(fans):
                errors[OPT_FAN_ORDER] = "invalid_fan_order"
            if float(user_input[OPT_MIN_TEMP]) >= float(user_input[OPT_MAX_TEMP]):
                errors[OPT_MAX_TEMP] = "invalid_range"
            if not errors:
                user_input[OPT_MODE_ORDER] = ", ".join(modes)
                user_input[OPT_FAN_ORDER] = ", ".join(fans)
                user_input[OPT_VERIFY_RETRIES] = int(user_input[OPT_VERIFY_RETRIES])
                user_input.setdefault(OPT_NO_FAN_MODES, [])
                return self.async_create_entry(data=user_input)

        current = {**old, **(user_input or {})}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(_options_schema(), current),
            errors=errors,
        )
