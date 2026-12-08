"""Runtime controller: assumed state, IR sending, verification and learning."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

try:  # HA 2025.x+: temperature differences have their own converter.
    from homeassistant.util.unit_conversion import TemperatureDeltaConverter

    _convert_delta = TemperatureDeltaConverter.convert
except ImportError:  # older Home Assistant
    _convert_delta = TemperatureConverter.convert_interval

from .const import (
    BTN_POWER,
    BTN_SLEEP,
    BTN_SPEED,
    BTN_SWING,
    BTN_TEMP_DOWN,
    BTN_TEMP_UP,
    BUTTON_CONF_MAP,
    CELSIUS,
    CONF_DOOR_SENSORS,
    CONF_ENERGY_SENSOR,
    CONF_HUMIDITY_SENSOR,
    CONF_NAME,
    CONF_OUTDOOR_SENSOR,
    CONF_POWER_SENSOR,
    CONF_TANK_SENSOR,
    CONF_TEMP_SENSOR,
    DEFAULT_OPTIONS,
    DOMAIN,
    LABEL_COOL,
    LABEL_HEAT,
    LABEL_OFF,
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
    OPT_TEMP_MENU_TIMEOUT,
    OPT_TEMP_UNIT,
    OPT_TEMP_WAKE,
    OPT_TEMP_WAKE_DELAY,
    OPT_VERIFY_DELAY,
    OPT_VERIFY_RETRIES,
    STORAGE_VERSION,
    TICK_SECONDS,
)
from .learning import RateEstimate, ThermalLearner
from .planner import RemoteModel, UnitState, normalise, parse_list, plan, simulate

_LOGGER = logging.getLogger(__name__)

_BAD = (STATE_UNAVAILABLE, STATE_UNKNOWN, None, "")


class HeatPumpController:
    """Owns everything about one IR-controlled unit."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.conf: dict[str, Any] = dict(entry.data)
        self.opts: dict[str, Any] = {**DEFAULT_OPTIONS, **entry.options}
        self.name: str = self.conf.get(CONF_NAME) or entry.title
        # Unit the heat pump shows; setpoints are kept in it. Learning is in °C.
        self.unit: str = self.opts.get(OPT_TEMP_UNIT) or CELSIUS

        self.model = RemoteModel(
            mode_order=parse_list(self.opts[OPT_MODE_ORDER]),
            fan_order=parse_list(self.opts[OPT_FAN_ORDER]),
            setpoint_modes=parse_list(self.opts[OPT_SETPOINT_MODES]),
            no_fan_modes=parse_list(self.opts[OPT_NO_FAN_MODES]),
            per_mode_setpoint=bool(self.opts[OPT_PER_MODE_SETPOINT]),
            min_temp=float(self.opts[OPT_MIN_TEMP]),
            max_temp=float(self.opts[OPT_MAX_TEMP]),
            step=float(self.opts[OPT_TEMP_STEP]),
            sleep_resets_on_off=bool(self.opts[OPT_SLEEP_RESET_ON_OFF]),
            buttons_work_when_off=bool(self.opts[OPT_BUTTONS_WORK_WHEN_OFF]),
        )

        # What we believe the unit is doing / what the user wants.
        self.assumed = normalise(UnitState(), self.model)
        self.target = self.assumed.copy()

        self.learner = ThermalLearner()
        self.uncertain: bool = False
        self.uncertain_reason: str | None = None
        self.mismatch_count: int = 0
        self.last_session: dict[str, Any] | None = None
        self.last_command: datetime | None = None

        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._lock = asyncio.Lock()
        self._own_contexts: dict[str, float] = {}
        self._verify_unsub: CALLBACK_TYPE | None = None
        self._verify_retries_left = 0
        self._mismatch_since: float | None = None
        # Until when (monotonic) the unit's setpoint display is open.
        self._temp_menu_until: float = 0.0
        self._button_entities: dict[str, str] = {
            conf: btn
            for btn, key in BUTTON_CONF_MAP.items()
            if (conf := self.conf.get(key))
        }

    # ------------------------------------------------------------- lifecycle
    async def async_setup(self) -> None:
        data = await self._store.async_load() or {}
        stored_unit = data.get("unit", CELSIUS)
        if data.get("assumed"):
            self.assumed = self._restore_state(data["assumed"], stored_unit)
        if data.get("target"):
            self.target = self._restore_state(data["target"], stored_unit)
        else:
            self.target = self.assumed.copy()
        self.learner = ThermalLearner(data.get("learning"))
        self.uncertain = bool(data.get("uncertain", False))
        self.uncertain_reason = data.get("uncertain_reason")
        self.mismatch_count = int(data.get("mismatch_count", 0))
        if self.learner.sessions:
            self.last_session = self.learner.sessions[-1]

        watched = [
            e
            for e in (
                self.conf.get(CONF_POWER_SENSOR),
                self.conf.get(CONF_TEMP_SENSOR),
                self.conf.get(CONF_HUMIDITY_SENSOR),
                self.conf.get(CONF_TANK_SENSOR),
                self.conf.get(CONF_OUTDOOR_SENSOR),
                *(self.conf.get(CONF_DOOR_SENSORS) or []),
            )
            if e
        ]
        if watched:
            self._unsubs.append(
                async_track_state_change_event(self.hass, watched, self._on_sensor_change)
            )
        if self._button_entities:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, list(self._button_entities), self._on_button_pressed
                )
            )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._async_tick, timedelta(seconds=TICK_SECONDS)
            )
        )

    def _restore_state(self, data: dict[str, Any], stored_unit: str) -> UnitState:
        state = UnitState.from_dict(data)
        if stored_unit != self.unit:
            # The display unit was switched between °C and °F.
            state.setpoints = {
                k: TemperatureConverter.convert(v, stored_unit, self.unit)
                for k, v in state.setpoints.items()
            }
        return normalise(state, self.model)

    async def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._verify_unsub:
            self._verify_unsub()
        await self._store.async_save(self._data_to_save())

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "assumed": self.assumed.as_dict(),
            "target": self.target.as_dict(),
            "learning": self.learner.as_dict(),
            "uncertain": self.uncertain,
            "uncertain_reason": self.uncertain_reason,
            "mismatch_count": self.mismatch_count,
        }

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(self._data_to_save, 15)

    @callback
    def add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(update)

        def remove() -> None:
            self._listeners.remove(update)

        return remove

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    # -------------------------------------------------------------- readings
    def _float(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in _BAD:
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    def _temp_c(self, entity_id: str | None) -> float | None:
        """A temperature sensor reading in °C, whatever unit the sensor uses."""
        value = self._float(entity_id)
        if value is None:
            return None
        state = self.hass.states.get(entity_id)
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
        if unit not in TemperatureConverter.VALID_UNITS:
            unit = self.hass.config.units.temperature_unit
        return TemperatureConverter.convert(value, unit, CELSIUS)

    # --- unit helpers
    @property
    def display_unit(self) -> str:
        """The temperature unit Home Assistant is set to."""
        return self.hass.config.units.temperature_unit

    def to_c(self, value: float | None, unit: str | None = None) -> float | None:
        if value is None:
            return None
        return TemperatureConverter.convert(value, unit or self.display_unit, CELSIUS)

    def from_c(self, value: float | None, unit: str | None = None) -> float | None:
        if value is None:
            return None
        return TemperatureConverter.convert(value, CELSIUS, unit or self.display_unit)

    def rate_from_c(self, rate: float | None) -> float | None:
        """Convert a °C/h rate (a temperature difference) to the display unit."""
        if rate is None:
            return None
        return _convert_delta(rate, CELSIUS, self.display_unit)

    @property
    def room_temperature_c(self) -> float | None:
        return self._temp_c(self.conf.get(CONF_TEMP_SENSOR))

    @property
    def room_temperature(self) -> float | None:
        """Room temperature in the heat pump's unit (used by the climate entity)."""
        temp = self.room_temperature_c
        return None if temp is None else round(self.from_c(temp, self.unit), 2)

    @property
    def room_humidity(self) -> float | None:
        return self._float(self.conf.get(CONF_HUMIDITY_SENSOR))

    @property
    def outdoor_temperature_c(self) -> float | None:
        return self._temp_c(self.conf.get(CONF_OUTDOOR_SENSOR))

    @property
    def power_w(self) -> float | None:
        return self._float(self.conf.get(CONF_POWER_SENSOR))

    @property
    def energy_kwh(self) -> float | None:
        return self._float(self.conf.get(CONF_ENERGY_SENSOR))

    @property
    def tank_full(self) -> bool:
        entity = self.conf.get(CONF_TANK_SENSOR)
        state = self.hass.states.get(entity) if entity else None
        return state is not None and state.state == STATE_ON

    @property
    def open_doors(self) -> list[str]:
        out = []
        for entity in self.conf.get(CONF_DOOR_SENSORS) or []:
            state = self.hass.states.get(entity)
            if state is not None and state.state == STATE_ON:
                out.append(state.name or entity)
        return out

    @property
    def doors_open(self) -> bool:
        return bool(self.open_doors)

    @property
    def measured_on(self) -> bool | None:
        """True/False from the power meter, None if unknown."""
        power = self.power_w
        if power is None:
            return None
        return power >= float(self.opts[OPT_ON_THRESHOLD])

    @property
    def compressor_running(self) -> bool | None:
        power = self.power_w
        if power is None:
            return None
        return power >= float(self.opts[OPT_COMPRESSOR_THRESHOLD])

    # ------------------------------------------------------- public commands
    def has_button(self, button: str) -> bool:
        return bool(self.conf.get(BUTTON_CONF_MAP[button]))

    def _effective_mode(self, mode: str) -> str:
        return mode if mode in self.model.mode_order else self.model.mode_order[0]

    async def async_set_hvac_mode(self, hvac_mode: str) -> None:
        if hvac_mode == "off":
            self.target.power = False
        else:
            self.target.power = True
            self.target.mode = self._effective_mode(hvac_mode)
        await self._request_apply()

    async def async_turn_on(self) -> None:
        self.target.power = True
        await self._request_apply()

    async def async_turn_off(self) -> None:
        self.target.power = False
        await self._request_apply()

    async def async_set_temperature(self, temperature: float, mode: str | None = None) -> None:
        mode = self._effective_mode(mode or self.target.mode)
        if not self.model.has_setpoint(mode):
            _LOGGER.warning("%s: mode %s has no setpoint", self.name, mode)
            return
        self.target.setpoints[self.model.setpoint_key(mode)] = self.model.snap(temperature)
        await self._request_apply()

    async def async_set_fan(self, fan: str) -> None:
        if fan in self.model.fan_order and self.has_button(BTN_SPEED):
            self.target.fan = fan
            await self._request_apply()

    async def async_set_swing(self, on: bool) -> None:
        if not self.has_button(BTN_SWING):
            return
        self.target.swing = on
        await self._request_apply()

    async def async_set_sleep(self, on: bool) -> None:
        if not self.has_button(BTN_SLEEP):
            return
        self.target.sleep = on
        await self._request_apply()

    async def _request_apply(self) -> None:
        self.last_command = dt_util.utcnow()
        self._check_session_trigger()
        self._notify()
        self._save()
        await self._async_apply()

    # ------------------------------------------------------- sync (no IR)
    @callback
    def sync(
        self,
        *,
        power: bool | None = None,
        mode: str | None = None,
        fan: str | None = None,
        swing: bool | None = None,
        sleep: bool | None = None,
        setpoint: float | None = None,
        setpoint_mode: str | None = None,
    ) -> None:
        """Tell the integration what the unit is *actually* doing.

        Updates both the assumed and the wanted state so nothing is sent.
        """
        for state in (self.assumed, self.target):
            if power is not None:
                state.power = power
            if mode is not None:
                state.mode = self._effective_mode(mode)
            if fan is not None and fan in self.model.fan_order:
                state.fan = fan
            if swing is not None:
                state.swing = swing
            if sleep is not None:
                state.sleep = sleep
            if setpoint is not None:
                sp_mode = self._effective_mode(setpoint_mode or state.mode)
                if self.model.has_setpoint(sp_mode):
                    state.setpoints[self.model.setpoint_key(sp_mode)] = self.model.snap(
                        setpoint
                    )
        self._mismatch_since = None
        self._check_session_trigger()
        self._notify()
        self._save()

    @callback
    def mark_in_sync(self) -> None:
        self.uncertain = False
        self.uncertain_reason = None
        self._mismatch_since = None
        self._notify()
        self._save()

    @callback
    def _flag_uncertain(self, reason: str) -> None:
        _LOGGER.warning("%s: state may be out of sync: %s", self.name, reason)
        self.uncertain = True
        self.uncertain_reason = reason
        self.mismatch_count += 1
        self._notify()
        self._save()

    # --------------------------------------------------------- sending IR
    async def _press(self, button: str) -> None:
        entity_id = self.conf.get(BUTTON_CONF_MAP[button])
        if not entity_id:
            raise ValueError(f"No IR button configured for {button}")
        context = Context()
        now = time.monotonic()
        self._own_contexts[context.id] = now
        # Forget old contexts.
        for cid, ts in list(self._own_contexts.items()):
            if now - ts > 120:
                del self._own_contexts[cid]
        await self.hass.services.async_call(
            "button", "press", {"entity_id": entity_id}, blocking=True, context=context
        )

    # ------------------------------------------------- setpoint display
    @staticmethod
    def _is_temp(button: str) -> bool:
        return button in (BTN_TEMP_UP, BTN_TEMP_DOWN)

    def _temp_menu_open(self) -> bool:
        return time.monotonic() < self._temp_menu_until

    @callback
    def _note_press(self, button: str) -> None:
        """Track whether the setpoint display is open after a press."""
        if self._is_temp(button):
            self._temp_menu_until = time.monotonic() + float(
                self.opts[OPT_TEMP_MENU_TIMEOUT]
            )
        else:
            # Any other button is assumed to close the setpoint display.
            self._temp_menu_until = 0.0

    def _temp_press_is_wake(self, button: str) -> bool:
        """True if this temp press only opens the setpoint display."""
        return (
            self._is_temp(button)
            and bool(self.opts[OPT_TEMP_WAKE])
            and self.assumed.power
            and not self._temp_menu_open()
        )

    async def _async_apply(self) -> None:
        async with self._lock:
            presses = plan(self.assumed, self.target, self.model)
            if not presses:
                return
            _LOGGER.debug("%s: sending %s", self.name, presses)
            power_pressed = False
            for index, button in enumerate(presses):
                try:
                    if self._temp_press_is_wake(button):
                        # First press opens the setpoint display without
                        # changing it; wait for the unit before stepping.
                        await self._press(button)
                        self._note_press(button)
                        await asyncio.sleep(float(self.opts[OPT_TEMP_WAKE_DELAY]))
                    await self._press(button)
                    self._note_press(button)
                except Exception as err:  # noqa: BLE001
                    self._flag_uncertain(f"sending {button} failed: {err}")
                    break
                was_on = self.assumed.power
                self.assumed = simulate(self.assumed, button, self.model)
                if button == BTN_POWER:
                    power_pressed = True
                if index < len(presses) - 1:
                    delay = float(self.opts[OPT_PRESS_DELAY])
                    if button == BTN_POWER and not was_on:
                        delay = max(delay, float(self.opts[OPT_POWER_ON_DELAY]))
                    await asyncio.sleep(delay)
            self._notify()
            self._save()
            if power_pressed:
                self._verify_retries_left = int(self.opts[OPT_VERIFY_RETRIES])
                self._schedule_verify()

    # ------------------------------------------------- power verification
    @callback
    def _schedule_verify(self) -> None:
        if self._verify_unsub:
            self._verify_unsub()
        self._mismatch_since = None
        self._verify_unsub = async_call_later(
            self.hass, float(self.opts[OPT_VERIFY_DELAY]), self._async_verify
        )

    async def _async_verify(self, _now: datetime) -> None:
        self._verify_unsub = None
        measured = self.measured_on
        if measured is None or measured == self.assumed.power:
            return
        if self.tank_full and not measured:
            # A full tank stops the unit: we cannot tell if the IR worked.
            return
        _LOGGER.info(
            "%s: power meter says unit is %s but %s was expected",
            self.name,
            "on" if measured else "off",
            "on" if self.assumed.power else "off",
        )
        # Trust the meter for power, then try again to reach the target.
        self.assumed.power = measured
        if self._verify_retries_left > 0 and self.opts[OPT_AUTO_CORRECT]:
            self._verify_retries_left -= 1
            retries = self._verify_retries_left
            await self._async_apply()
            self._verify_retries_left = retries
            return
        self.target.power = measured
        self._check_session_trigger()
        self._flag_uncertain(
            "IR power command did not take effect "
            f"(unit is {'on' if measured else 'off'})"
        )

    @callback
    def _check_power_mismatch(self) -> None:
        """Detect the unit changing power on its own (remote, timer, IR miss)."""
        if not self.opts[OPT_AUTO_CORRECT] or self._verify_unsub or self._lock.locked():
            self._mismatch_since = None
            return
        measured = self.measured_on
        if measured is None or measured == self.assumed.power or (
            self.tank_full and not measured
        ):
            self._mismatch_since = None
            return
        now = time.monotonic()
        if self._mismatch_since is None:
            self._mismatch_since = now
            return
        if now - self._mismatch_since < float(self.opts[OPT_MISMATCH_DURATION]):
            return
        self._mismatch_since = None
        self.assumed.power = measured
        self.target.power = measured
        if not measured and self.model.sleep_resets_on_off:
            self.assumed.sleep = self.target.sleep = False
        self._check_session_trigger()
        self._flag_uncertain(
            f"unit turned {'on' if measured else 'off'} without a command from "
            "Home Assistant (timer, physical remote or missed IR) - please check "
            "mode and setpoint"
        )

    # ------------------------------------------------------ event handlers
    @callback
    def _on_button_pressed(self, event: Event[EventStateChangedData]) -> None:
        """A raw IR button entity was pressed by something other than us."""
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or new.state in _BAD or old.state == new.state:
            return
        if new.context and new.context.id in self._own_contexts:
            return
        button = self._button_entities.get(event.data["entity_id"])
        if button is None:
            return
        if self._temp_press_is_wake(button):
            _LOGGER.debug("%s: external %s opened the setpoint display", self.name, button)
            self._note_press(button)
            return
        self._note_press(button)
        _LOGGER.debug("%s: external press of %s, tracking it", self.name, button)
        self.assumed = simulate(self.assumed, button, self.model)
        self.target = simulate(self.target, button, self.model)
        self._check_session_trigger()
        self._notify()
        self._save()

    @callback
    def _on_sensor_change(self, event: Event[EventStateChangedData]) -> None:
        self._check_power_mismatch()
        self._check_session_progress()
        self._notify()

    async def _async_tick(self, _now: datetime) -> None:
        ts = time.time()
        label, reason = self._learning_label()
        self.learner.observe(
            ts,
            self.room_temperature_c,
            label,
            self.doors_open,
            outdoor=self.outdoor_temperature_c,
            power=self.power_w,
            reason=reason,
        )
        self.learner.update_session(ts, self.doors_open, self.tank_full)
        if self.learner.session_timed_out(ts):
            self._end_session("timed out")
        self._check_power_mismatch()
        self._check_session_progress()
        self._notify()
        self._save()

    # ------------------------------------------------------------ learning
    def _learning_label(self) -> tuple[str | None, str | None]:
        if self.tank_full:
            return None, "water tank full"
        if self._lock.locked():
            return None, "sending IR commands"
        measured = self.measured_on
        if measured is None:
            return None, "power sensor unavailable"
        if not measured:
            return (LABEL_OFF, None) if not self.assumed.power else (None, "unit should be on")
        if not self.assumed.power:
            return None, "unit running but believed off"
        if not self.compressor_running:
            return None, "compressor idle (fan only)"
        mode = self.assumed.mode
        if mode == "heat":
            return LABEL_HEAT, None
        if mode == "cool":
            return LABEL_COOL, None
        return None, f"mode {mode} is not learned"

    @property
    def active_label(self) -> str | None:
        """Heat/cool direction we are working towards, if any."""
        if not self.target.power:
            return None
        mode = self.target.mode
        if mode in (LABEL_HEAT, LABEL_COOL):
            return mode
        if mode == "auto":
            temp, setpoint = self.room_temperature_c, self.target_setpoint_c
            if temp is not None and setpoint is not None:
                return LABEL_HEAT if temp < setpoint else LABEL_COOL
        return None

    @property
    def target_setpoint(self) -> float | None:
        """Setpoint in the heat pump's own unit."""
        return self.target.setpoint(self.model)

    @property
    def target_setpoint_c(self) -> float | None:
        setpoint = self.target_setpoint
        return None if setpoint is None else round(self.to_c(setpoint, self.unit), 3)

    def estimate_rate(self, label: str, doors_open: bool | None = None) -> RateEstimate:
        """Learned rate in °C/h."""
        return self.learner.estimate(
            time.time(),
            label,
            self.doors_open if doors_open is None else doors_open,
            self.room_temperature_c,
            self.outdoor_temperature_c,
        )

    def estimate_minutes(
        self,
        label: str,
        target: float,
        current: float | None = None,
        doors_open: bool | None = None,
    ) -> tuple[float | None, RateEstimate]:
        """Minutes to get from current to target; both in °C."""
        current = self.room_temperature_c if current is None else current
        if current is None:
            return None, RateEstimate(0.0, 0, "none")
        return self.learner.minutes_to(
            time.time(),
            label,
            current,
            target,
            self.doors_open if doors_open is None else doors_open,
            self.outdoor_temperature_c,
        )

    @property
    def minutes_to_target(self) -> float | None:
        label = self.active_label
        setpoint = self.target_setpoint_c
        if label is None or setpoint is None:
            return None
        minutes, _ = self.estimate_minutes(label, setpoint)
        return minutes

    @callback
    def _check_session_trigger(self) -> None:
        """Start/restart/stop a warm-up or cool-down session after changes."""
        label = self.active_label
        setpoint = self.target_setpoint_c
        temp = self.room_temperature_c
        session = self.learner.session
        if session is not None:
            if label != session["mode"] or setpoint != session["target"]:
                self._end_session("changed")
                session = None
        if session is None and label is not None and setpoint is not None and temp is not None:
            gap = setpoint - temp if label == LABEL_HEAT else temp - setpoint
            if gap >= 0.5:
                predicted, _ = self.estimate_minutes(label, setpoint, temp)
                self.learner.start_session(
                    time.time(), label, temp, setpoint, self.energy_kwh, predicted
                )

    @callback
    def _check_session_progress(self) -> None:
        if self.learner.session is None:
            return
        if self.learner.session_reached(self.room_temperature_c):
            self._end_session("reached")

    @callback
    def _end_session(self, outcome: str) -> None:
        record = self.learner.end_session(
            time.time(), self.room_temperature_c, self.energy_kwh, outcome
        )
        if record is not None:
            self.last_session = record
            _LOGGER.info("%s: session finished: %s", self.name, record)
        self._save()

    @callback
    def reset_learning(self) -> None:
        self.learner.reset()
        self.last_session = None
        self._notify()
        self._save()

    # ------------------------------------------------------- derived info
    @property
    def hvac_action(self) -> str:
        if not self.assumed.power:
            return "off"
        if self.tank_full:
            return "idle"
        mode = self.assumed.mode
        compressor = self.compressor_running
        if compressor is None:
            return {"heat": "heating", "cool": "cooling", "dry": "drying"}.get(mode, "fan")
        if compressor:
            if mode == "auto":
                return "heating" if self.active_label == LABEL_HEAT else "cooling"
            return {"heat": "heating", "cool": "cooling", "dry": "drying"}.get(mode, "fan")
        if self.measured_on:
            return "fan" if mode == "fan_only" else "idle"
        return "idle"
