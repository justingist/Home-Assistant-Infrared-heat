<img src="custom_components/ir_heat_pump/brand/icon@2x.png" alt="IR Heat Pump icon" width="128" align="right">

# IR Heat Pump (one-way remote) for Home Assistant

A custom integration that turns a set of learned IR buttons (power, mode, speed,
temp +/-, swing, sleep, timer) into a proper `climate` entity for a portable
air-conditioner / heat pump that **cannot report its state back**.

It keeps an *assumed* state of the unit, works out which buttons to press (and how
many times) to get to what you asked for, checks power on/off against the smart
plug, and learns how quickly the kitchen warms up and cools down so it can tell you
**how long it will take to reach the setpoint**.

## Install

1. Copy `custom_components/ir_heat_pump` to `/config/custom_components/ir_heat_pump`
   (or add this folder as a custom repository in HACS).
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → IR Heat Pump**. The form is
   pre-filled with example entity IDs; pick your own entities for each field:

| Field | Entity |
|---|---|
| Power / Mode / Speed / Swing / Sleep / Timer | `button.ha_kitchen_infrared_heat_pump_*` |
| Temperature **up** | `button.ha_kitchen_infrared_heat_pump_temp` |
| Temperature **down** | `button.ha_kitchen_infrared_heat_pump_temp_2` |
| Power / energy | `sensor.heat_pump_plug_power` / `_energy` |
| Room temperature / humidity | `sensor.kitchen_temperature` / `_humidity` |
| Water tank full | `binary_sensor.heat_pump_tank_full` |
| Doors | `binary_sensor.hallway_door_contact`, `binary_sensor.balcony_door_contact` |
| Outdoor temperature | *optional* – any outdoor sensor or weather-derived sensor; it makes predictions much better |

> I guessed `temp` = up and `temp_2` = down. If the first test goes the wrong way,
> use **Reconfigure** on the integration and swap them.

4. Open **Configure** (options) and check how *your* unit behaves:
   * **Temperature unit shown on the heat pump** – °C or °F, whatever the unit's own
     display uses (each temp press moves 1 of these). It starts as Home Assistant's
     unit. The setpoint range and step are in this unit: 16–30 °C or 61–86 °F by
     default. If you switch the unit and leave the range alone, the range is
     converted for you.
   * **Mode button order** – the order the MODE button steps through. Watch the
     unit's display while pressing the mode button and write it down, e.g.
     `cool, dry, fan_only, heat`. This is the most important setting.
   * **Fan speed order** – e.g. `low, medium, high` (or `auto, low, high`).
   * **Unit remembers a separate setpoint per mode** – most portable units keep e.g.
     22 °C for heat and 24 °C for cool. Turn off if there is one shared setpoint.
   * **First temp up/down press only opens the setpoint display** – on by default.
     Before changing the setpoint the integration sends one extra temp press to
     open the display, waits (**Wait after opening the setpoint display**, 1.5 s),
     then sends the real presses. If more temp changes follow before the display
     closes (**Setpoint display closes this long after the last temp press**, 4 s),
     no extra press is sent. If your setpoint changes by one step too many or too
     few, adjust these two times or turn this off.
   * **Buttons work while off** – usually off: only POWER does anything on standby.
   * **Power thresholds** – default 15 W = "on" (fan running), 250 W = "compressor
     running". Look at the power sensor history in fan-only and in heat to tune.

5. **Sync once**: put the unit in a known state, then set the *Sync* entities on the
   device page (see below) to match it.

## What you get

| Entity | What it does |
|---|---|
| `climate.kitchen_heat_pump` | Main control. Mode, setpoint, fan, swing, sleep (preset). Sends IR. |
| `sensor.…_time_to_target` | Minutes until the room reaches the setpoint (learned). |
| `sensor.…_target_reached_at` | Clock time the setpoint should be reached. |
| `sensor.…_heating_rate` / `_cooling_rate` | Learned °C/h or °F/h (Home Assistant's unit) with doors closed; attributes show the rate with a door open and the difference. |
| `sensor.…_passive_drift_rate` | How fast the room gains/loses heat with the unit off. |
| `sensor.…_last_warm_up_cool_down` | Duration of the last session; attributes: start/end temp, kWh, minutes with a door open, what was predicted, and the last 10 sessions. |
| `binary_sensor.…_compressor` | Compressor running (from the power meter). |
| `binary_sensor.…_state_may_be_out_of_sync` | Problem sensor: an IR command didn't take, or the unit changed on its own. |
| `sensor.…_learning_status` | What the learner is doing right now (e.g. `paused: water tank full`, `learning: heating (door open)`). |

### Manual sync (no IR is sent)

The device page has a **Configuration** section with:

* **Sync power**, **Sync mode**, **Sync fan speed**, **Sync swing**, **Sync sleep**
* **Sync heat setpoint**, **Sync cool setpoint** (one per mode that has a setpoint)
* **Confirm state is in sync** – clears the out-of-sync warning

Changing these only updates what Home Assistant believes – use them when the
IR blaster missed a press. The same is available as a service:

```yaml
action: ir_heat_pump.sync_state
target:
  entity_id: climate.kitchen_heat_pump
data:
  power: true
  hvac_mode: heat
  heat_temperature: 22
  cool_temperature: 24
  fan_mode: low
```

### How it stays correct

* Every command is planned from the assumed state: e.g. off/cool → heat 23 °C is
  `power, mode×3, temp+ (opens the setpoint display), pause, temp+` with
  configurable delays between presses.
* Changes made while the unit is off (e.g. new heat setpoint) are kept and applied
  on the next power-on.
* **Power is verified** with the plug: 90 s after a power press the meter is checked.
  If it disagrees, HA trusts the meter and re-sends (1 retry by default), then flags
  *out of sync* if it still fails.
* If the unit turns on/off **without** a command (physical remote, the unit's own
  timer, a double-received IR code) for 5 minutes, HA follows the meter and flags
  *out of sync* so you can check mode and setpoint.
* If something else presses the raw `button.ha_kitchen_infrared_*` entities (a
  dashboard button, another automation), that press is tracked too.
* **Water tank full**: low power is not treated as "unit switched off", the climate
  shows `idle`, and learning pauses.

### °C and °F

Three units can differ, and each is handled on its own:

* **The heat pump's display** (option above): setpoints, range and step, and how
  many presses a change needs.
* **Home Assistant's unit system**: what you see and type. The thermostat card,
  the Sync entities and the `sync_state` / `estimate_time_to_temperature` actions
  convert to and from it, the same way `climate.set_temperature` does.
* **Each sensor's own unit**: room and outdoor readings are converted using the
  sensor's `unit_of_measurement`.

Learning is stored in °C, so changing any of these keeps what has been learned. The
rate sensors show °C/h or °F/h to match Home Assistant.

### How learning works (the "Nest" part)

Every minute the integration records the room temperature together with the
conditions: heating with the compressor running, cooling with the compressor
running, or unit off, and whether a door is open. After 15–30 minutes of
unchanged conditions it fits a line through the readings and stores the rate
(°C/h). The first 5 minutes after anything changes are skipped, so air mixing
after a door closes doesn't count.

* Door-open periods are stored **separately**, so they never spoil the normal
  estimate, and the rate sensors show how much an open door costs you.
* Water tank full, compressor idle (setpoint reached, fan only), dry/fan modes and
  "IR being sent" are excluded.
* With an outdoor sensor the rate is modelled as `a + b·(indoor − outdoor)`, so on
  a cold day it predicts a slower warm-up. Without one, a recency-weighted median
  (14-day half-life) is used.
* Each "get to X degrees" request is a **session**: it records how long it took,
  kWh used, kWh per degree, minutes with a door open, and what was predicted at the
  start, so you can see whether the predictions are good.

It needs a couple of hours of heating (and of cooling) before estimates show up;
confidence becomes `medium` after 3 samples and `high` after 10.

### Ask "how long to 22 °C?"

```yaml
action: ir_heat_pump.estimate_time_to_temperature
target:
  entity_id: climate.kitchen_heat_pump
data:
  temperature: 22
response_variable: eta
```

Returns `minutes`, `reachable`, the rate used (`rate_per_hour`), confidence and the
passive drift. Temperatures you pass and get back are in Home Assistant's unit.

**Pre-heat so the kitchen is warm at 07:00:**

```yaml
automation:
  - alias: Kitchen warm by 7
    triggers:
      - trigger: time_pattern
        minutes: "/5"
    conditions:
      - condition: time
        after: "04:00:00"
        before: "07:00:00"
      - condition: state
        entity_id: climate.kitchen_heat_pump
        state: "off"
    actions:
      - action: ir_heat_pump.estimate_time_to_temperature
        target:
          entity_id: climate.kitchen_heat_pump
        data:
          temperature: 21
          hvac_mode: heat
          doors_open: false
        response_variable: eta
      - variables:
          minutes: "{{ eta['climate.kitchen_heat_pump'].minutes | default(60, true) }}"
      - condition: template
        value_template: >
          {{ now() + timedelta(minutes=minutes + 10) >= today_at('07:00') }}
      - action: climate.set_hvac_mode
        target:
          entity_id: climate.kitchen_heat_pump
        data:
          hvac_mode: heat
      - action: climate.set_temperature
        target:
          entity_id: climate.kitchen_heat_pump
        data:
          temperature: 21
```

**Nudge when a door is left open while heating:**

```yaml
automation:
  - alias: Kitchen door open while heat pump runs
    triggers:
      - trigger: state
        entity_id:
          - binary_sensor.hallway_door_contact
          - binary_sensor.balcony_door_contact
        to: "on"
        for: "00:03:00"
    conditions:
      - condition: template
        value_template: "{{ state_attr('climate.kitchen_heat_pump','hvac_action') in ['heating','cooling'] }}"
    actions:
      - action: notify.notify
        data:
          message: >
            Kitchen door open while the heat pump is running
            ({{ state_attr('sensor.kitchen_heat_pump_heating_rate','door_open_effect') }}
            {{ state_attr('sensor.kitchen_heat_pump_heating_rate','unit_of_measurement') }} slower).
```

### Dashboard example

```yaml
type: vertical-stack
cards:
  - type: thermostat
    entity: climate.kitchen_heat_pump
    features:
      - type: climate-hvac-modes
      - type: climate-fan-modes
      - type: climate-preset-modes
  - type: entities
    entities:
      - entity: sensor.kitchen_heat_pump_time_to_target
      - entity: sensor.kitchen_heat_pump_target_reached_at
      - entity: binary_sensor.kitchen_heat_pump_compressor
      - entity: binary_sensor.kitchen_heat_pump_state_may_be_out_of_sync
      - entity: sensor.kitchen_heat_pump_heating_rate
      - entity: sensor.kitchen_heat_pump_cooling_rate
      - entity: sensor.kitchen_heat_pump_passive_drift_rate
      - entity: sensor.kitchen_heat_pump_last_warm_up_cool_down
  - type: entities
    title: Sync (no IR sent)
    state_color: true
    entities:
      - switch.kitchen_heat_pump_sync_power
      - select.kitchen_heat_pump_sync_mode
      - number.kitchen_heat_pump_sync_heat_setpoint
      - number.kitchen_heat_pump_sync_cool_setpoint
      - select.kitchen_heat_pump_sync_fan_speed
      - switch.kitchen_heat_pump_sync_swing
      - switch.kitchen_heat_pump_sync_sleep
      - button.kitchen_heat_pump_confirm_state_is_in_sync
```

(Entity IDs depend on the name you give the device; check the device page.)

## Limitations

* **Timer** isn't modelled (each press adds time and the unit gives no feedback);
  use HA automations for timing instead. If someone uses the timer, the power-meter
  check notices the unit switching itself off/on.
* **Sleep mode** on many units shifts the setpoint by 1–2 °C over the night by itself;
  the integration shows the setpoint you set.
* If your unit **stops its fan** when it reaches the setpoint in heat mode, power can
  drop below the "on" threshold and look like "off". Lower the threshold, raise the
  mismatch duration, or turn off "Follow the power meter" in the options.
* Mode and setpoint can't be verified from the power meter, only power on/off and
  compressor activity. A missed mode/temp press shows up as the room not doing what
  you expect; fix it with the Sync entities.

## Tests

`tests/test_logic.py` covers the button planner and the learning model and needs only
pytest. `tests/ha/` loads the integration in a real Home Assistant test instance
(config flow, options validation, which IR buttons get pressed, Sync entities send
nothing, power verification and retry, hvac_action from the power meter, tank full).

```
pip install pytest-homeassistant-custom-component   # needs Python 3.14
python -m pytest
```

Home Assistant only supports Linux/macOS. On Windows the HA tests also need small
stand-ins for the Unix-only `fcntl` and `resource` modules on `PYTHONPATH`.
