"""Session-matched pre/post block analysis for architecture v2.

This module analyzes already-acquired windows. It does not sample hardware,
extend windows, or select a platform backend.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import median, stdev

from .domain import BaselineSnapshot, EnergyReading


@dataclass(frozen=True, slots=True)
class PowerObservation:
    monotonic_s: float
    power_w: float
    counter_start: EnergyReading | None = None
    counter_end: EnergyReading | None = None

    def __post_init__(self):
        if not isfinite(float(self.monotonic_s)):
            raise ValueError("monotonic_s must be finite")
        if not isfinite(float(self.power_w)) or self.power_w < 0:
            raise ValueError("power_w must be finite and non-negative")
        if (self.counter_start is None) != (self.counter_end is None):
            raise ValueError("counter interval readings must both be present or absent")
        if self.counter_start is not None:
            if (self.counter_start.counter_id, self.counter_start.method, self.counter_start.domain) != (
                self.counter_end.counter_id, self.counter_end.method, self.counter_end.domain
            ):
                raise ValueError("counter interval identity changed")
            if self.counter_end.monotonic_s <= self.counter_start.monotonic_s:
                raise ValueError("counter interval timestamps must increase")
            if self.counter_end.value_j < self.counter_start.value_j:
                raise ValueError("counter interval energy must not decrease")


@dataclass(frozen=True, slots=True)
class BaselineWindow:
    window_id: str
    start_monotonic_s: float
    end_monotonic_s: float
    observations: tuple[PowerObservation, ...]

    def __post_init__(self):
        if not self.window_id.strip():
            raise ValueError("window_id is required")
        start, end = float(self.start_monotonic_s), float(self.end_monotonic_s)
        if not isfinite(start) or not isfinite(end) or end <= start:
            raise ValueError("window bounds must be finite and ordered")
        if not self.observations:
            raise ValueError("window must contain observations")
        times = [o.monotonic_s for o in self.observations]
        if any(t < start or t > end for t in times):
            raise ValueError("observation lies outside window bounds")
        if any(b <= a for a, b in zip(times, times[1:])):
            raise ValueError("observation timestamps must be strictly increasing")

    @property
    def duration_s(self) -> float:
        return self.end_monotonic_s - self.start_monotonic_s

    @property
    def powers_w(self) -> tuple[float, ...]:
        return tuple(o.power_w for o in self.observations)


@dataclass(frozen=True, slots=True)
class BaselineProtocolConfig:
    protocol_version: str
    min_samples_per_window: int
    min_window_duration_s: float
    max_cv_percent: float
    max_pre_post_drift_percent: float
    relative_drift_floor_w: float

    def __post_init__(self):
        if not self.protocol_version.strip():
            raise ValueError("protocol_version is required")
        if self.min_samples_per_window < 2:
            raise ValueError("min_samples_per_window must be at least 2")
        for name in ("min_window_duration_s", "max_cv_percent",
                     "max_pre_post_drift_percent", "relative_drift_floor_w"):
            value = float(getattr(self, name))
            if not isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.min_window_duration_s <= 0 or self.relative_drift_floor_w <= 0:
            raise ValueError("duration and relative drift floor must be positive")


@dataclass(frozen=True, slots=True)
class BaselineAnalysis:
    snapshot: BaselineSnapshot
    pre_median_w: float | None
    post_median_w: float | None
    pre_cv_percent: float | None
    post_cv_percent: float | None
    pre_post_drift_percent: float | None
    estimator_standard_error_w: float | None
    reasons: tuple[str, ...]


class SessionBaselineAnalyzer:
    """Analyze a matched pre/post pair using explicitly frozen thresholds.

    The returned uncertainty is the robust statistical standard error of the
    two-window estimator, not a complete sensor/metrological uncertainty budget.
    """

    def __init__(self, config: BaselineProtocolConfig):
        self.config = config

    @staticmethod
    def _statistics(window: BaselineWindow):
        values = window.powers_w
        mean_w = sum(values) / len(values)
        cv = (stdev(values) / mean_w * 100.0) if mean_w > 0 else None
        center = median(values)
        mad = median(tuple(abs(v - center) for v in values))
        robust_se = 1.4826 * mad / sqrt(len(values))
        return center, cv, robust_se

    def analyze(
        self, *, pre: BaselineWindow, post: BaselineWindow,
        method: str, domain: str, session_id: str, profile_id: str,
    ) -> BaselineAnalysis:
        if pre.window_id == post.window_id:
            raise ValueError("pre and post windows must have distinct IDs")
        if not all(v.strip() for v in (method, domain, session_id, profile_id)):
            raise ValueError("method, domain, session_id and profile_id are required")

        cfg = self.config
        reasons: list[str] = []
        enough = True
        for label, window in (("pre", pre), ("post", post)):
            if len(window.observations) < cfg.min_samples_per_window:
                enough = False
                reasons.append(f"{label}_insufficient_samples")
            if window.duration_s < cfg.min_window_duration_s:
                enough = False
                reasons.append(f"{label}_insufficient_duration")

        pre_median, pre_cv, pre_se = self._statistics(pre)
        post_median, post_cv, post_se = self._statistics(post)
        drift_denominator = max(
            abs((pre_median + post_median) / 2.0),
            cfg.relative_drift_floor_w,
        )
        drift = abs(post_median - pre_median) / drift_denominator * 100.0

        cv_ok = (
            pre_cv is not None and post_cv is not None
            and pre_cv <= cfg.max_cv_percent
            and post_cv <= cfg.max_cv_percent
        )
        drift_ok = drift <= cfg.max_pre_post_drift_percent
        if not cv_ok:
            reasons.append("within_window_variability_exceeds_limit_or_undefined")
        if not drift_ok:
            reasons.append("pre_post_drift_exceeds_limit")

        if not enough:
            stability = "insufficient_data"
        elif cv_ok and drift_ok:
            stability = "stable"
        else:
            stability = "unstable"

        estimate_w = (pre_median + post_median) / 2.0
        standard_error = sqrt(pre_se ** 2 + post_se ** 2) / 2.0
        snapshot = BaselineSnapshot(
            power_w=estimate_w, method=method, domain=domain,
            session_id=session_id, profile_id=profile_id,
            uncertainty_w=standard_error, stability=stability,
            protocol_version=cfg.protocol_version,
        )
        return BaselineAnalysis(
            snapshot=snapshot, pre_median_w=pre_median, post_median_w=post_median,
            pre_cv_percent=pre_cv, post_cv_percent=post_cv,
            pre_post_drift_percent=drift,
            estimator_standard_error_w=standard_error,
            reasons=tuple(reasons),
        )

    def analyze_blocks(
        self, *, pre: tuple[BaselineWindow, ...], post: tuple[BaselineWindow, ...],
        method: str, domain: str, session_id: str, profile_id: str,
    ) -> BaselineAnalysis:
        """Analyze repeated, non-overlapping windows without discarding blocks.

        Each phase estimate is the median of its block medians. The CV used by
        this gate is calculated across block medians, while every block must
        independently satisfy the configured sample and duration minima. The
        configured thresholds still require pilot validation.
        """
        if not pre or not post:
            raise ValueError("both baseline phases require at least one block")
        if not all(v.strip() for v in (method, domain, session_id, profile_id)):
            raise ValueError("method, domain, session_id and profile_id are required")
        blocks = tuple(pre) + tuple(post)
        if len({window.window_id for window in blocks}) != len(blocks):
            raise ValueError("all baseline blocks must have distinct IDs")
        for phase in (pre, post):
            if any(right.start_monotonic_s < left.end_monotonic_s
                   for left, right in zip(phase, phase[1:])):
                raise ValueError("baseline blocks within a phase must not overlap")
        if post[0].start_monotonic_s < pre[-1].end_monotonic_s:
            raise ValueError("post-workload baseline blocks overlap pre-workload blocks")

        cfg = self.config
        reasons: list[str] = []

        def summarize_phase(label, windows):
            centers, standard_errors, within_cvs = [], [], []
            sufficient = True
            within_stable = True
            for index, window in enumerate(windows):
                if len(window.observations) < cfg.min_samples_per_window:
                    sufficient = False
                    reasons.append(f"{label}_block_{index}_insufficient_samples")
                if window.duration_s < cfg.min_window_duration_s:
                    sufficient = False
                    reasons.append(f"{label}_block_{index}_insufficient_duration")
                center, within_cv, robust_se = self._statistics(window)
                centers.append(center)
                standard_errors.append(robust_se)
                within_cvs.append(within_cv)
                if within_cv is None or within_cv > cfg.max_cv_percent:
                    within_stable = False
                    reasons.append(f"{label}_block_{index}_within_window_variability_exceeds_limit_or_undefined")
            phase_center = median(centers)
            if len(centers) == 1:
                phase_cv = within_cvs[0]
                phase_se = standard_errors[0]
            else:
                phase_cv = (stdev(centers) / (sum(centers) / len(centers)) * 100.0
                            if sum(centers) > 0 else None)
                between_se = (1.4826 * median(tuple(abs(x - phase_center) for x in centers))
                              / sqrt(len(centers)))
                within_se = sqrt(sum(x * x for x in standard_errors)) / len(standard_errors)
                phase_se = sqrt(between_se * between_se + within_se * within_se)
            if phase_cv is None or phase_cv > cfg.max_cv_percent:
                reasons.append(f"{label}_between_block_variability_exceeds_limit_or_undefined")
            return (phase_center, phase_cv, phase_se, sufficient,
                    within_stable and phase_cv is not None and phase_cv <= cfg.max_cv_percent)

        pre_center, pre_cv, pre_se, pre_enough, pre_stable = summarize_phase("pre", pre)
        post_center, post_cv, post_se, post_enough, post_stable = summarize_phase("post", post)
        drift_denominator = max(abs((pre_center + post_center) / 2.0), cfg.relative_drift_floor_w)
        drift = abs(post_center - pre_center) / drift_denominator * 100.0
        drift_ok = drift <= cfg.max_pre_post_drift_percent
        if not drift_ok:
            reasons.append("pre_post_drift_exceeds_limit")
        enough = pre_enough and post_enough
        stable = pre_stable and post_stable and drift_ok
        stability = "insufficient_data" if not enough else "stable" if stable else "unstable"
        estimate = (pre_center + post_center) / 2.0
        standard_error = sqrt(pre_se ** 2 + post_se ** 2) / 2.0
        snapshot = BaselineSnapshot(
            power_w=estimate, method=method, domain=domain, session_id=session_id,
            profile_id=profile_id, uncertainty_w=standard_error, stability=stability,
            protocol_version=cfg.protocol_version,
        )
        return BaselineAnalysis(
            snapshot=snapshot, pre_median_w=pre_center, post_median_w=post_center,
            pre_cv_percent=pre_cv, post_cv_percent=post_cv,
            pre_post_drift_percent=drift, estimator_standard_error_w=standard_error,
            reasons=tuple(reasons),
        )

    def phase_is_stable(self, windows: tuple[BaselineWindow, ...]) -> bool:
        """Return the configured within-phase gate used for bounded extension."""
        if not windows:
            return False
        cfg = self.config
        if any(len(window.observations) < cfg.min_samples_per_window
               or window.duration_s < cfg.min_window_duration_s
               or self._statistics(window)[1] is None
               or self._statistics(window)[1] > cfg.max_cv_percent for window in windows):
            return False
        centers = [self._statistics(window)[0] for window in windows]
        if len(centers) == 1:
            cv = self._statistics(windows[0])[1]
        else:
            mean = sum(centers) / len(centers)
            cv = stdev(centers) / mean * 100.0 if mean > 0 else None
        return cv is not None and cv <= cfg.max_cv_percent
