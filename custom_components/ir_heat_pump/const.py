"""Constants for the IR Heat Pump (one-way remote) integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "ir_heat_pump"
STORAGE_VERSION: Final = 1

# --- Config entry data keys (entities) -------------------------------------
CONF_NAME: Final = "name"
CONF_BTN_POWER: Final = "button_power"
CONF_BTN_MODE: Final = "button_mode"
CONF_BTN_SPEED: Final = "button_speed"
CONF_BTN_TEMP_UP: Final = "button_temp_up"
CONF_BTN_TEMP_DOWN: Final = "button_temp_down"
CONF_BTN_SWING: Final = "button_swing"
CONF_BTN_SLEEP: Final = "button_sleep"
CONF_BTN_TIMER: Final = "button_timer"
CONF_POWER_SENSOR: Final = "power_sensor"
CONF_ENERGY_SENSOR: Final = "energy_sensor"
CONF_TEMP_SENSOR: Final = "temperature_sensor"
CONF_HUMIDITY_SENSOR: Final = "humidity_sensor"
CONF_OUTDOOR_SENSOR: Final = "outdoor_temperature_sensor"
CONF_TANK_SENSOR: Final = "tank_full_sensor"
CONF_DOOR_SENSORS: Final = "door_sensors"

# Logical button names used by the planner / simulator
BTN_POWER: Final = "power"
BTN_MODE: Final = "mode"
BTN_SPEED: Final = "speed"
BTN_TEMP_UP: Final = "temp_up"
BTN_TEMP_DOWN: Final = "temp_down"
BTN_SWING: Final = "swing"
BTN_SLEEP: Final = "sleep"
BTN_TIMER: Final = "timer"

BUTTON_CONF_MAP: Final = {
    BTN_POWER: CONF_BTN_POWER,
    BTN_MODE: CONF_BTN_MODE,
    BTN_SPEED: CONF_BTN_SPEED,
    BTN_TEMP_UP: CONF_BTN_TEMP_UP,
    BTN_TEMP_DOWN: CONF_BTN_TEMP_DOWN,
    BTN_SWING: CONF_BTN_SWING,
    BTN_SLEEP: CONF_BTN_SLEEP,
    BTN_TIMER: CONF_BTN_TIMER,
}

# --- Options keys ------------------------------------------------------------
OPT_MODE_ORDER: Final = "mode_order"
OPT_FAN_ORDER: Final = "fan_order"
OPT_SETPOINT_MODES: Final = "setpoint_modes"
OPT_NO_FAN_MODES: Final = "no_fan_control_modes"
OPT_PER_MODE_SETPOINT: Final = "per_mode_setpoint"
OPT_MIN_TEMP: Final = "min_temp"
OPT_MAX_TEMP: Final = "max_temp"
OPT_TEMP_STEP: Final = "temp_step"
OPT_PRESS_DELAY: Final = "press_delay"
OPT_POWER_ON_DELAY: Final = "power_on_delay"
OPT_ON_THRESHOLD: Final = "on_power_threshold"
OPT_COMPRESSOR_THRESHOLD: Final = "compressor_power_threshold"
OPT_VERIFY_DELAY: Final = "verify_delay"
OPT_VERIFY_RETRIES: Final = "verify_retries"
OPT_AUTO_CORRECT: Final = "auto_correct_power"
OPT_MISMATCH_DURATION: Final = "mismatch_duration"
OPT_SLEEP_RESET_ON_OFF: Final = "sleep_resets_on_power_off"
OPT_BUTTONS_WORK_WHEN_OFF: Final = "buttons_work_when_off"
# Unit the heat pump itself shows and steps its setpoint in ("°C" or "°F").
OPT_TEMP_UNIT: Final = "temperature_unit"
# The first temp up/down press only opens the setpoint display.
OPT_TEMP_WAKE: Final = "temp_first_press_opens_menu"
OPT_TEMP_WAKE_DELAY: Final = "temp_menu_open_delay"
OPT_TEMP_MENU_TIMEOUT: Final = "temp_menu_timeout"

CELSIUS: Final = "°C"
FAHRENHEIT: Final = "°F"
# Setpoint range / step defaults per display unit.
UNIT_DEFAULTS: Final = {
    CELSIUS: {"min_temp": 16.0, "max_temp": 30.0, "temp_step": 1.0},
    FAHRENHEIT: {"min_temp": 61.0, "max_temp": 86.0, "temp_step": 1.0},
}

DEFAULT_NAME: Final = "Kitchen heat pump"

DEFAULT_OPTIONS: Final = {
    # Order the MODE button cycles through (HA hvac mode names).
    OPT_MODE_ORDER: "cool, dry, fan_only, heat",
    # Order the SPEED button cycles through.
    OPT_FAN_ORDER: "low, medium, high",
    OPT_SETPOINT_MODES: ["cool", "heat"],
    OPT_NO_FAN_MODES: ["dry"],
    OPT_PER_MODE_SETPOINT: True,
    OPT_MIN_TEMP: 16.0,
    OPT_MAX_TEMP: 30.0,
    OPT_TEMP_STEP: 1.0,
    OPT_PRESS_DELAY: 0.8,
    OPT_POWER_ON_DELAY: 3.0,
    OPT_ON_THRESHOLD: 15.0,
    OPT_COMPRESSOR_THRESHOLD: 250.0,
    OPT_VERIFY_DELAY: 90,
    OPT_VERIFY_RETRIES: 1,
    OPT_AUTO_CORRECT: True,
    OPT_MISMATCH_DURATION: 300,
    OPT_SLEEP_RESET_ON_OFF: True,
    OPT_BUTTONS_WORK_WHEN_OFF: False,
    OPT_TEMP_UNIT: CELSIUS,
    OPT_TEMP_WAKE: True,
    OPT_TEMP_WAKE_DELAY: 1.5,
    OPT_TEMP_MENU_TIMEOUT: 4.0,
}

SUPPORTED_HVAC_MODES: Final = ["cool", "heat", "dry", "fan_only", "auto"]

# Defaults matching the kitchen setup this was written for.
DEFAULT_ENTITIES: Final = {
    CONF_BTN_POWER: "button.ha_kitchen_infrared_heat_pump_power",
    CONF_BTN_MODE: "button.ha_kitchen_infrared_heat_pump_mode",
    CONF_BTN_SPEED: "button.ha_kitchen_infrared_heat_pump_speed",
    CONF_BTN_TEMP_UP: "button.ha_kitchen_infrared_heat_pump_temp",
    CONF_BTN_TEMP_DOWN: "button.ha_kitchen_infrared_heat_pump_temp_2",
    CONF_BTN_SWING: "button.ha_kitchen_infrared_heat_pump_swing",
    CONF_BTN_SLEEP: "button.ha_kitchen_infrared_heat_pump_sleep",
    CONF_BTN_TIMER: "button.ha_kitchen_infrared_heat_pump_timer",
    CONF_POWER_SENSOR: "sensor.0xec1bbdfffe3dc9be_power",
    CONF_ENERGY_SENSOR: "sensor.0xec1bbdfffe3dc9be_energy",
    CONF_TEMP_SENSOR: "sensor.0xa4c138a68e54ba18_temperature",
    CONF_HUMIDITY_SENSOR: "sensor.0xa4c138a68e54ba18_humidity",
    CONF_TANK_SENSOR: "binary_sensor.0xa4c138ef8f3b2a03_water_leak",
    CONF_DOOR_SENSORS: [
        "binary_sensor.0xa4c1388e81effea1_contact",
        "binary_sensor.0x000d6f000ba72695_contact",
    ],
}

# Learning
TICK_SECONDS: Final = 60
LABEL_HEAT: Final = "heat"
LABEL_COOL: Final = "cool"
LABEL_OFF: Final = "off"

SIGNAL_UPDATE: Final = f"{DOMAIN}_update_{{}}"

SERVICE_SYNC_STATE: Final = "sync_state"
SERVICE_ESTIMATE: Final = "estimate_time_to_temperature"
SERVICE_RESET_LEARNING: Final = "reset_learning"
SERVICE_MARK_IN_SYNC: Final = "mark_in_sync"
