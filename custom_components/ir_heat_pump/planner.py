"""Pure (Home Assistant free) model of a one-way IR remote.

The unit only understands relative button presses (toggle power, next mode,
temperature +/-, next fan speed...). We therefore keep an *assumed* state of
the unit, simulate what each button press does to it, and plan the shortest
sequence of presses that moves the assumed state to the wanted state.

Kept free of Home Assistant imports so it can be unit tested on its own.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any

POWER = "power"
MODE = "mode"
SPEED = "speed"
TEMP_UP = "temp_up"
TEMP_DOWN = "temp_down"
SWING = "swing"
SLEEP = "sleep"

SHARED_KEY = "shared"


@dataclass
class RemoteModel:
    """Static description of how the unit reacts to the remote."""

    mode_order: list[str]
    fan_order: list[str]
    setpoint_modes: list[str] = field(default_factory=lambda: ["cool", "heat"])
    no_fan_modes: list[str] = field(default_factory=lambda: ["dry"])
    per_mode_setpoint: bool = True
    min_temp: float = 16.0
    max_temp: float = 30.0
    step: float = 1.0
    sleep_resets_on_off: bool = True
    buttons_work_when_off: bool = False

    def setpoint_key(self, mode: str) -> str:
        return mode if self.per_mode_setpoint else SHARED_KEY

    def has_setpoint(self, mode: str) -> bool:
        return mode in self.setpoint_modes

    def has_fan(self, mode: str) -> bool:
        return mode not in self.no_fan_modes

    def clamp(self, temp: float) -> float:
        return max(self.min_temp, min(self.max_temp, temp))

    def snap(self, temp: float) -> float:
        """Clamp and round a temperature onto the unit's step grid."""
        temp = self.clamp(temp)
        steps = round((temp - self.min_temp) / self.step)
        return round(self.min_temp + steps * self.step, 2)


@dataclass
class UnitState:
    """State of the unit. `mode` is remembered while the unit is off."""

    power: bool = False
    mode: str = "cool"
    fan: str = "low"
    swing: bool = False
    sleep: bool = False
    setpoints: dict[str, float] = field(default_factory=dict)

    def copy(self) -> UnitState:
        return replace(self, setpoints=dict(self.setpoints))

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> UnitState:
        if not data:
            return cls()
        return cls(
            power=bool(data.get("power", False)),
            mode=str(data.get("mode", "cool")),
            fan=str(data.get("fan", "low")),
            swing=bool(data.get("swing", False)),
            sleep=bool(data.get("sleep", False)),
            setpoints={k: float(v) for k, v in (data.get("setpoints") or {}).items()},
        )

    def setpoint(self, model: RemoteModel, mode: str | None = None) -> float | None:
        mode = mode or self.mode
        if not model.has_setpoint(mode):
            return None
        key = model.setpoint_key(mode)
        if key not in self.setpoints:
            # Sensible defaults when nothing is known yet.
            default = 22.0 if mode == "heat" else 24.0
            if model.max_temp > 45:  # Fahrenheit unit
                default = 72.0 if mode == "heat" else 75.0
            self.setpoints[key] = model.snap(default)
        return self.setpoints[key]


def normalise(state: UnitState, model: RemoteModel) -> UnitState:
    """Make a state consistent with the model (valid mode/fan, snapped temps)."""
    state = state.copy()
    if state.mode not in model.mode_order:
        state.mode = model.mode_order[0]
    if state.fan not in model.fan_order:
        state.fan = model.fan_order[0]
    for mode in model.setpoint_modes:
        state.setpoint(model, mode)
    state.setpoints = {k: model.snap(v) for k, v in state.setpoints.items()}
    return state


def _next(items: list[str], current: str) -> str:
    if current not in items:
        return items[0]
    return items[(items.index(current) + 1) % len(items)]


def simulate(state: UnitState, button: str, model: RemoteModel) -> UnitState:
    """Return the state after pressing `button` once."""
    new = state.copy()
    if button == POWER:
        new.power = not new.power
        if not new.power and model.sleep_resets_on_off:
            new.sleep = False
        return new
    if not new.power and not model.buttons_work_when_off:
        return new
    if button == MODE:
        new.mode = _next(model.mode_order, new.mode)
    elif button == SPEED:
        if model.has_fan(new.mode):
            new.fan = _next(model.fan_order, new.fan)
    elif button in (TEMP_UP, TEMP_DOWN):
        current = new.setpoint(model)
        if current is not None:
            delta = model.step if button == TEMP_UP else -model.step
            new.setpoints[model.setpoint_key(new.mode)] = model.snap(current + delta)
    elif button == SWING:
        new.swing = not new.swing
    elif button == SLEEP:
        new.sleep = not new.sleep
    return new


def plan(current: UnitState, wanted: UnitState, model: RemoteModel) -> list[str]:
    """Shortest sequence of presses moving `current` towards `wanted`.

    Only what can be reached is planned: while the wanted power is off, other
    fields stay pending (they are applied on the next power on).
    """
    state = normalise(current, model)
    wanted = normalise(wanted, model)
    presses: list[str] = []

    def press(button: str) -> None:
        nonlocal state
        presses.append(button)
        state = simulate(state, button, model)

    if not wanted.power:
        if state.power:
            press(POWER)
        return presses

    if not state.power:
        press(POWER)

    # Mode: cycle forward.
    for _ in range(len(model.mode_order)):
        if state.mode == wanted.mode:
            break
        press(MODE)

    # Setpoint of the (now active) mode.
    if model.has_setpoint(state.mode):
        target = model.snap(wanted.setpoint(model, state.mode))
        guard = int((model.max_temp - model.min_temp) / model.step) + 2
        while guard > 0:
            guard -= 1
            cur = state.setpoint(model)
            if abs(cur - target) < model.step / 2:
                break
            press(TEMP_UP if target > cur else TEMP_DOWN)

    # Fan speed.
    if model.has_fan(state.mode):
        for _ in range(len(model.fan_order)):
            if state.fan == wanted.fan:
                break
            press(SPEED)

    if state.swing != wanted.swing:
        press(SWING)
    if state.sleep != wanted.sleep:
        press(SLEEP)

    return presses


def reached(state: UnitState, wanted: UnitState, model: RemoteModel) -> UnitState:
    """Simulate a plan and return the resulting state (for bookkeeping)."""
    result = normalise(state, model)
    for button in plan(state, wanted, model):
        result = simulate(result, button, model)
    return result


def parse_list(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        items = value
    else:
        items = value.replace(";", ",").split(",")
    return [i.strip().lower() for i in items if i and i.strip()]
