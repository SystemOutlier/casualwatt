"""Bounded, adaptive acquisition of one baseline power window.

The collector is intentionally hardware-agnostic: inject a sampler returning
watts, a monotonic clock, and a sleeper. Pairing pre/post and deciding whether
the session baseline is stable remain the analyzer's responsibility.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from statistics import stdev
from time import monotonic, sleep
from typing import Callable, Protocol

from .baseline import BaselineWindow, PowerObservation
from .domain import EnergyReading


class PowerSampler(Protocol):
    def __call__(self) -> float: ...


class CumulativeCounterPowerSampler:
    """Derive average W from a cumulative energy counter, never from one sample.

    The first reading is primed before the measurement window. Each output is
    delta-J / actual monotonic delta-seconds. Identity changes, counter resets,
    and non-positive intervals are errors, not clamped values.
    """

    def __init__(
        self, source, *, minimum_interval_s: float = 0.25,
        sleeper: Callable[[float], None] = sleep,
    ):
        value = float(minimum_interval_s)
        if not isfinite(value) or value <= 0:
            raise ValueError("minimum_interval_s must be finite and positive")
        self._source = source
        self._minimum_interval_s = value
        self._sleep = sleeper
        self._previous: EnergyReading | None = None
        self.last_interval: tuple[EnergyReading, EnergyReading] | None = None

    def prepare(self) -> None:
        self._previous = self._source.read()

    def __call__(self) -> float:
        if self._previous is None:
            raise RuntimeError("counter sampler must be prepared before collection")
        previous = self._previous
        current = self._source.read()
        self._validate_pair(previous, current, allow_equal_timestamp=True)
        elapsed = current.monotonic_s - previous.monotonic_s
        if elapsed < self._minimum_interval_s:
            self._sleep(self._minimum_interval_s - elapsed)
            current = self._source.read()
            self._validate_pair(previous, current)
            elapsed = current.monotonic_s - previous.monotonic_s
        if elapsed <= 0:
            raise ValueError("counter sampling interval must be positive")
        delta_j = current.value_j - previous.value_j
        if delta_j < 0:
            raise ValueError("cumulative energy counter decreased (reset/wrap)")
        self._previous = current
        self.last_interval = (previous, current)
        return delta_j / elapsed

    @staticmethod
    def _validate_pair(
        previous: EnergyReading, current: EnergyReading,
        *, allow_equal_timestamp: bool = False,
    ) -> None:
        if (previous.counter_id, previous.method, previous.domain) != (
            current.counter_id, current.method, current.domain
        ):
            raise ValueError("counter identity/method/domain changed between samples")
        if (current.monotonic_s < previous.monotonic_s
                or (current.monotonic_s == previous.monotonic_s
                    and not allow_equal_timestamp)):
            raise ValueError("counter timestamps are not strictly increasing")
        if current.value_j < previous.value_j:
            raise ValueError("cumulative energy counter decreased (reset/wrap)")


@dataclass(frozen=True, slots=True)
class AdaptiveWindowConfig:
    min_duration_s: float
    max_duration_s: float
    sample_interval_s: float
    min_samples: int
    stability_tail_samples: int
    max_tail_cv_percent: float

    def __post_init__(self):
        for name in ("min_duration_s", "max_duration_s",
                     "sample_interval_s", "max_tail_cv_percent"):
            value = float(getattr(self, name))
            if not isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.min_duration_s <= 0 or self.max_duration_s < self.min_duration_s:
            raise ValueError("require 0 < min_duration <= max_duration")
        if self.sample_interval_s <= 0:
            raise ValueError("sample_interval_s must be positive")
        if self.min_samples < 2 or self.stability_tail_samples < 2:
            raise ValueError("sample counts must be at least 2")
        if self.stability_tail_samples > self.min_samples:
            raise ValueError("stability tail cannot exceed min_samples")


@dataclass(frozen=True, slots=True)
class WindowAcquisition:
    window_id: str
    window: BaselineWindow | None
    acquisition_status: str
    tail_cv_percent: float | None
    samples: int
    reasons: tuple[str, ...]
    start_monotonic_s: float
    end_monotonic_s: float
    observations: tuple[PowerObservation, ...]
    failure: str | None = None


class AdaptiveBaselineWindowCollector:
    """Collect until local tail stability or the configured hard time limit.

    sample_interval_s is a target period between sample timestamps. Time spent
    inside the sampler is included; the collector sleeps only the remaining
    period, avoiding systematic period inflation from IO latency.
    """

    def __init__(
        self,
        sampler: PowerSampler,
        config: AdaptiveWindowConfig,
        *,
        clock: Callable[[], float] = monotonic,
        sleeper: Callable[[float], None] = sleep,
    ):
        self._sampler = sampler
        self._config = config
        self._clock = clock
        self._sleep = sleeper

    @property
    def config(self) -> AdaptiveWindowConfig:
        return self._config

    def collect(self, *, window_id: str) -> WindowAcquisition:
        cfg = self._config
        started = self._clock()
        observations: list[PowerObservation] = []
        tail_cv: float | None = None
        stable_tail = False
        status = "max_duration_reached"
        try:
            prepare = getattr(self._sampler, "prepare", None)
            if callable(prepare):
                prepare()

            while True:
                sample_started_at = self._clock()
                power = float(self._sampler())
                sampled_at = self._clock()
                if not isfinite(power) or power < 0:
                    raise ValueError("sampler must return finite non-negative watts")
                if observations and sampled_at <= observations[-1].monotonic_s:
                    raise ValueError("monotonic clock did not advance between samples")
                counter_interval = getattr(self._sampler, "last_interval", None)
                if counter_interval is None:
                    observations.append(PowerObservation(sampled_at, power))
                else:
                    observations.append(PowerObservation(
                        sampled_at, power, counter_interval[0], counter_interval[1]))
                elapsed = sampled_at - started

                if len(observations) >= cfg.stability_tail_samples:
                    tail = [x.power_w for x in observations[-cfg.stability_tail_samples:]]
                    mean = sum(tail) / len(tail)
                    tail_cv = stdev(tail) / mean * 100.0 if mean > 0 else None
                    stable_tail = tail_cv is not None and tail_cv <= cfg.max_tail_cv_percent

                if (elapsed >= cfg.min_duration_s
                        and len(observations) >= cfg.min_samples and stable_tail):
                    status = "locally_stable"
                    break
                if elapsed >= cfg.max_duration_s:
                    break

                remaining = cfg.max_duration_s - elapsed
                period_remaining = cfg.sample_interval_s - (self._clock() - sample_started_at)
                delay = min(max(0.0, period_remaining), remaining)
                if delay > 0:
                    self._sleep(delay)
        except Exception as exc:
            ended = max(
                self._clock(),
                observations[-1].monotonic_s if observations else started,
            )
            return WindowAcquisition(
                window_id=window_id, window=None, acquisition_status="failed", tail_cv_percent=tail_cv,
                samples=len(observations), reasons=("acquisition_failed",),
                start_monotonic_s=started, end_monotonic_s=ended,
                observations=tuple(observations),
                failure=f"{type(exc).__name__}: {exc}",
            )

        ended = observations[-1].monotonic_s
        if ended <= started:
            ended = self._clock()
        if ended <= started:
            raise ValueError("collector requires a monotonic clock with positive elapsed time")

        window = BaselineWindow(
            window_id=window_id,
            start_monotonic_s=started,
            end_monotonic_s=ended,
            observations=tuple(observations),
        )
        reasons: list[str] = []
        if len(observations) < cfg.min_samples:
            reasons.append("minimum_sample_count_not_reached")
        if window.duration_s < cfg.min_duration_s:
            reasons.append("minimum_duration_not_reached")
        if not stable_tail:
            reasons.append("tail_cv_not_stable_or_undefined")
        if status == "max_duration_reached":
            reasons.append("hard_maximum_duration_reached")
        return WindowAcquisition(
            window_id, window, status, tail_cv, len(observations), tuple(reasons),
            started, ended, tuple(observations),
        )
