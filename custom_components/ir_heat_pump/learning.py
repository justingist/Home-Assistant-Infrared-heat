"""Thermal learning: how fast does the room warm up / cool down?

Pure python (no Home Assistant imports) so it can be tested in isolation.

Two things are learned:

* Rate samples - every 15-30 minutes of steady conditions (unit heating with
  the compressor running, cooling, or switched off) a linear regression of room
  temperature over time gives a rate in degC/hour. Samples are labelled with
  whether a door was open, so door-open periods never pollute the closed-door
  model (and can be reported separately).
* Sessions - one per "get the room to X degrees" request: start temperature,
  target, how long it took, energy used, minutes with a door open and what the
  model predicted at the start (so you can see how good the prediction is).

With an outdoor temperature sensor the rate is modelled as
    rate = a + b * (room - outdoor)
(the unit's output minus losses that grow with the indoor/outdoor gap);
without one, a recency-weighted median is used.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

HEAT = "heat"
COOL = "cool"
OFF = "off"

SETTLE_SECONDS = 300  # ignore the first 5 min after conditions change
MIN_SEGMENT_SECONDS = 15 * 60
MAX_SEGMENT_SECONDS = 30 * 60
MAX_SAMPLE_AGE = 60 * 24 * 3600
MAX_SAMPLES = 600
MAX_SESSIONS = 50
MIN_MODEL_SAMPLES = 8
MIN_RATE = 0.05  # degC/h - below this the target is considered unreachable
MAX_SESSION_SECONDS = 12 * 3600


@dataclass
class RateEstimate:
    rate: float  # degC per hour, signed
    samples: int
    method: str  # "model" | "median" | "none" (+ "+doors_ignored")

    @property
    def confidence(self) -> str:
        if self.samples == 0:
            return "none"
        if self.samples < 3:
            return "low"
        if self.samples < 10:
            return "medium"
        return "high"

    def as_dict(self) -> dict[str, Any]:
        return {
            "rate": round(self.rate, 3),
            "samples": self.samples,
            "method": self.method,
            "confidence": self.confidence,
        }


def _linreg(
    xs: list[float], ys: list[float], ws: list[float] | None = None
) -> tuple[float, float] | None:
    """Weighted least squares; returns (intercept, slope) or None."""
    if ws is None:
        ws = [1.0] * len(xs)
    sw = sum(ws)
    if sw <= 0 or len(xs) < 2:
        return None
    mx = sum(w * x for w, x in zip(ws, xs)) / sw
    my = sum(w * y for w, y in zip(ws, ys)) / sw
    sxx = sum(w * (x - mx) ** 2 for w, x in zip(ws, xs))
    if sxx <= 1e-9:
        return None
    sxy = sum(w * (x - mx) * (y - my) for w, x, y in zip(ws, xs, ys))
    slope = sxy / sxx
    return my - slope * mx, slope


def _weighted_median(values: list[float], weights: list[float]) -> float:
    pairs = sorted(zip(values, weights))
    total = sum(w for _, w in pairs)
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if acc >= total / 2:
            return value
    return pairs[-1][0]


def _reached(label: str, temp: float, target: float) -> bool:
    # Small tolerance: targets set in °F are converted to °C.
    return temp >= target - 0.02 if label == HEAT else temp <= target + 0.02


def _too_slow(label: str, rate: float) -> bool:
    return rate < MIN_RATE if label == HEAT else rate > -MIN_RATE


class ThermalLearner:
    """Accumulates observations and turns them into rate estimates."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        data = data or {}
        self.samples: list[dict[str, Any]] = list(data.get("samples", []))
        self.sessions: list[dict[str, Any]] = list(data.get("sessions", []))
        self.session: dict[str, Any] | None = data.get("active_session")
        # Live segment (not persisted - after a restart a new one starts).
        self._key: tuple[str | None, bool] | None = None
        self._key_since: float = 0.0
        self._seg_start: float = 0.0
        self._points: list[tuple[float, float]] = []
        self._outdoor: list[float] = []
        self._power: list[float] = []
        self.status: str = "starting"

    # ------------------------------------------------------------------ data
    def as_dict(self) -> dict[str, Any]:
        return {
            "samples": self.samples[-MAX_SAMPLES:],
            "sessions": self.sessions[-MAX_SESSIONS:],
            "active_session": self.session,
        }

    def reset(self) -> None:
        self.samples.clear()
        self.sessions.clear()
        self.session = None
        self._key = None
        self._points = []

    # ------------------------------------------------------- rate learning
    def observe(
        self,
        ts: float,
        temp: float | None,
        label: str | None,
        doors_open: bool,
        outdoor: float | None = None,
        power: float | None = None,
        reason: str | None = None,
    ) -> dict[str, Any] | None:
        """Feed one observation (typically every minute).

        `label` is heat / cool / off, or None when conditions are not usable
        (fan only, compressor idle, tank full, sensor unavailable...).
        Returns a new rate sample when one was completed.
        """
        if temp is None:
            label = None
            reason = reason or "room temperature unavailable"
        key = (label, doors_open)
        new_sample = None

        if key != self._key:
            new_sample = self._finish()
            self._key = key
            self._key_since = ts
            self._start_segment(ts)
        elif ts - self._seg_start >= MAX_SEGMENT_SECONDS:
            new_sample = self._finish()
            # Continue seamlessly: keep the last point as the new first point.
            last = self._points[-1:] if self._points else []
            self._start_segment(ts)
            self._points = list(last)

        if label is None:
            self.status = f"paused: {reason or 'unit not heating or cooling'}"
            return new_sample

        door_txt = " (door open)" if doors_open else ""
        if ts - self._key_since < SETTLE_SECONDS:
            self.status = f"settling: {label}{door_txt}"
        else:
            self._points.append((ts, float(temp)))
            if outdoor is not None:
                self._outdoor.append(float(outdoor))
            if power is not None:
                self._power.append(float(power))
            what = {HEAT: "heating", COOL: "cooling", OFF: "passive drift"}[label]
            self.status = f"learning: {what}{door_txt}"
        return new_sample

    def _start_segment(self, ts: float) -> None:
        self._seg_start = ts
        self._points = []
        self._outdoor = []
        self._power = []

    def _finish(self) -> dict[str, Any] | None:
        if self._key is None or self._key[0] is None or len(self._points) < 3:
            return None
        start, end = self._points[0][0], self._points[-1][0]
        if end - start < MIN_SEGMENT_SECONDS:
            return None
        xs = [(t - start) / 3600 for t, _ in self._points]
        ys = [v for _, v in self._points]
        fit = _linreg(xs, ys)
        if fit is None:
            return None
        rate = fit[1]
        if not math.isfinite(rate) or abs(rate) > 15:  # sensor glitch
            return None
        sample = {
            "t": round(end),
            "label": self._key[0],
            "doors": self._key[1],
            "rate": round(rate, 4),
            "temp": round(sum(ys) / len(ys), 2),
            "out": round(sum(self._outdoor) / len(self._outdoor), 2)
            if self._outdoor
            else None,
            "power": round(sum(self._power) / len(self._power), 1)
            if self._power
            else None,
            "min": round((end - start) / 60, 1),
        }
        self.samples.append(sample)
        if len(self.samples) > MAX_SAMPLES:
            del self.samples[: len(self.samples) - MAX_SAMPLES]
        return sample

    def _relevant(self, now: float, label: str, doors_open: bool) -> list[dict]:
        out = [
            s
            for s in self.samples
            if s["label"] == label
            and bool(s["doors"]) == doors_open
            and now - s["t"] <= MAX_SAMPLE_AGE
        ]
        # Physically implausible signs are measurement artefacts.
        if label == HEAT:
            out = [s for s in out if s["rate"] > -0.2]
        elif label == COOL:
            out = [s for s in out if s["rate"] < 0.2]
        return out[-60:]

    def estimate(
        self,
        now: float,
        label: str,
        doors_open: bool = False,
        room: float | None = None,
        outdoor: float | None = None,
    ) -> RateEstimate:
        """Expected rate of change (degC/h) for the given conditions."""
        samples = self._relevant(now, label, doors_open)
        if not samples:
            return RateEstimate(0.0, 0, "none")
        # Recency weight with a 14 day half-life.
        weights = [0.5 ** (max(0.0, now - s["t"]) / (14 * 86400)) for s in samples]

        if room is not None and outdoor is not None:
            pairs = [(s, w) for s, w in zip(samples, weights) if s["out"] is not None]
            if len(pairs) >= MIN_MODEL_SAMPLES:
                xs = [s["temp"] - s["out"] for s, _ in pairs]
                if max(xs) - min(xs) >= 3:
                    fit = _linreg(xs, [s["rate"] for s, _ in pairs], [w for _, w in pairs])
                    if fit is not None:
                        rate = fit[0] + fit[1] * (room - outdoor)
                        if label == OFF or not _too_slow(label, rate):
                            return RateEstimate(rate, len(pairs), "model")

        rate = _weighted_median([s["rate"] for s in samples], weights)
        return RateEstimate(rate, len(samples), "median")

    def minutes_to(
        self,
        now: float,
        label: str,
        current: float,
        target: float,
        doors_open: bool = False,
        outdoor: float | None = None,
    ) -> tuple[float | None, RateEstimate]:
        """Minutes until `current` reaches `target` while heating/cooling.

        Returns (None, estimate) when there is no data or the learned rate says
        the target will not be reached.
        """
        est = self.estimate(now, label, doors_open, current, outdoor)
        if _reached(label, current, target):
            return 0.0, est
        if doors_open and est.samples == 0:
            closed = self.estimate(now, label, False, current, outdoor)
            est = RateEstimate(closed.rate, closed.samples, closed.method + "+doors_ignored")
            doors_open = False
        if est.samples == 0:
            return None, est

        if est.method.startswith("model") and outdoor is not None:
            # Step forward minute by minute: the rate changes with temperature.
            temp = current
            for minute in range(1, 24 * 60 + 1):
                rate = self.estimate(now, label, doors_open, temp, outdoor).rate
                if _too_slow(label, rate):
                    return None, est
                temp += rate / 60
                if _reached(label, temp, target):
                    return float(minute), est
            return None, est

        if _too_slow(label, est.rate):
            return None, est
        return (target - current) / est.rate * 60, est

    # -------------------------------------------------------------- sessions
    def start_session(
        self,
        ts: float,
        mode: str,
        start_temp: float,
        target: float,
        energy: float | None,
        predicted: float | None,
    ) -> None:
        self.session = {
            "mode": mode,
            "start": round(ts),
            "start_temp": round(start_temp, 2),
            "target": target,
            "energy_start": energy,
            "predicted_min": None if predicted is None else round(predicted, 1),
            "door_open_s": 0.0,
            "tank_full_s": 0.0,
            "last": ts,
        }

    def update_session(self, ts: float, doors_open: bool, tank_full: bool) -> None:
        if self.session is None:
            return
        dt = max(0.0, ts - self.session["last"])
        self.session["last"] = ts
        if doors_open:
            self.session["door_open_s"] += dt
        if tank_full:
            self.session["tank_full_s"] += dt

    def session_reached(self, temp: float | None) -> bool:
        if self.session is None or temp is None:
            return False
        return _reached(self.session["mode"], temp, self.session["target"])

    def session_timed_out(self, ts: float) -> bool:
        return self.session is not None and ts - self.session["start"] > MAX_SESSION_SECONDS

    def end_session(
        self, ts: float, end_temp: float | None, energy: float | None, outcome: str
    ) -> dict[str, Any] | None:
        session, self.session = self.session, None
        if session is None:
            return None
        duration = (ts - session["start"]) / 60
        if outcome != "reached" and duration < 5:
            return None  # changed straight away - nothing to learn
        energy_used = None
        if energy is not None and session.get("energy_start") is not None:
            energy_used = round(max(0.0, energy - session["energy_start"]), 3)
        record: dict[str, Any] = {
            "mode": session["mode"],
            "start": session["start"],
            "end": round(ts),
            "minutes": round(duration, 1),
            "start_temp": session["start_temp"],
            "end_temp": None if end_temp is None else round(end_temp, 2),
            "target": session["target"],
            "outcome": outcome,
            "energy_kwh": energy_used,
            "door_open_min": round(session["door_open_s"] / 60, 1),
            "tank_full_min": round(session["tank_full_s"] / 60, 1),
            "predicted_min": session["predicted_min"],
        }
        if end_temp is not None and energy_used is not None:
            moved = abs(end_temp - session["start_temp"])
            if moved >= 0.3:
                record["kwh_per_degree"] = round(energy_used / moved, 3)
        self.sessions.append(record)
        if len(self.sessions) > MAX_SESSIONS:
            del self.sessions[: len(self.sessions) - MAX_SESSIONS]
        return record
