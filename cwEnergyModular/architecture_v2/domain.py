"""Pure, immutable domain types. No platform or runtime dependencies."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import math
from typing import Any, Mapping


class EnergyKind(StrEnum):
    MEASURED = "measured"
    DERIVED = "derived"
    ATTRIBUTED = "attributed"
    MODELLED = "modelled"
    EXTERNAL_REFERENCE = "external_reference"


class MeasurementStatus(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    INVALID = "invalid"
    WORKLOAD_FAILED = "workload_failed"


def finite(value: float, name: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class EnergyQuantity:
    joules: float
    kind: EnergyKind
    method: str
    domain: str
    uncertainty_j: float | None = None
    inputs: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "joules", finite(self.joules, "joules"))
        if self.uncertainty_j is not None:
            u = finite(self.uncertainty_j, "uncertainty_j")
            if u < 0:
                raise ValueError("uncertainty_j must be non-negative")
            object.__setattr__(self, "uncertainty_j", u)
        if not self.method.strip() or not self.domain.strip():
            raise ValueError("method and domain are required")


@dataclass(frozen=True, slots=True)
class EnergyReading:
    value_j: float
    monotonic_s: float
    method: str
    domain: str
    counter_id: str
    uncertainty_j: float | None = None
    raw_value: float | None = None
    raw_unit: str | None = None
    backend_version: str | None = None

    def __post_init__(self) -> None:
        for name in ("value_j", "monotonic_s"):
            object.__setattr__(self, name, finite(getattr(self, name), name))
        if self.uncertainty_j is not None:
            u = finite(self.uncertainty_j, "uncertainty_j")
            if u < 0:
                raise ValueError("uncertainty_j must be non-negative")
            object.__setattr__(self, "uncertainty_j", u)
        if self.raw_value is not None:
            object.__setattr__(self, "raw_value", finite(self.raw_value, "raw_value"))
        if not all(v.strip() for v in (self.method, self.domain, self.counter_id)):
            raise ValueError("method, domain and counter_id are required")


@dataclass(frozen=True, slots=True)
class TimeInterval:
    start_monotonic_s: float
    end_monotonic_s: float

    def __post_init__(self) -> None:
        start = finite(self.start_monotonic_s, "start_monotonic_s")
        end = finite(self.end_monotonic_s, "end_monotonic_s")
        if end <= start:
            raise ValueError("interval duration must be positive")
        object.__setattr__(self, "start_monotonic_s", start)
        object.__setattr__(self, "end_monotonic_s", end)

    @property
    def duration_s(self) -> float:
        return self.end_monotonic_s - self.start_monotonic_s


@dataclass(frozen=True, slots=True)
class BaselineSnapshot:
    power_w: float
    method: str
    domain: str
    profile_id: str
    uncertainty_w: float | None = None
    stability: str = "not_evaluated"
    protocol_version: str = "baseline-v2"

    def __post_init__(self) -> None:
        p = finite(self.power_w, "power_w")
        if p < 0:
            raise ValueError("baseline power must be non-negative")
        object.__setattr__(self, "power_w", p)
        if self.uncertainty_w is not None:
            u = finite(self.uncertainty_w, "uncertainty_w")
            if u < 0:
                raise ValueError("uncertainty_w must be non-negative")
            object.__setattr__(self, "uncertainty_w", u)
        if not all(v.strip() for v in (self.method, self.domain, self.profile_id, self.protocol_version)):
            raise ValueError("baseline identity fields are required")


@dataclass(frozen=True, slots=True)
class WorkloadUsage:
    workload_cpu_s: float | None
    system_busy_cpu_s: float | None
    process_identity: str | None = None
    provenance: str = "process_tree_observation"

    def __post_init__(self) -> None:
        for name in ("workload_cpu_s", "system_busy_cpu_s"):
            value = getattr(self, name)
            if value is not None:
                value = finite(value, name)
                if value < 0:
                    raise ValueError(f"{name} must be non-negative")
                object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class Attribution:
    energy: EnergyQuantity
    share: float
    basis: str
    assumption: str

    def __post_init__(self) -> None:
        share = finite(self.share, "share")
        if not 0 <= share <= 1:
            raise ValueError("share must be within [0, 1]")
        if self.energy.kind is not EnergyKind.ATTRIBUTED:
            raise ValueError("attribution energy must have kind=attributed")
        object.__setattr__(self, "share", share)


@dataclass(frozen=True, slots=True)
class MeasurementResult:
    result_id: str
    interval: TimeInterval | None
    status: MeasurementStatus
    gross_energy: EnergyQuantity | None
    baseline_energy: EnergyQuantity | None
    incremental_energy: EnergyQuantity | None
    attribution: Attribution | None
    baseline: BaselineSnapshot | None
    start_reading: EnergyReading | None
    end_reading: EnergyReading | None
    workload_usage: WorkloadUsage | None
    reasons: tuple[str, ...] = ()
    workload_error: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        def quantity(q: EnergyQuantity | None) -> dict[str, Any] | None:
            if q is None:
                return None
            return {"joules": q.joules, "kind": q.kind.value, "method": q.method,
                    "domain": q.domain, "uncertainty_j": q.uncertainty_j,
                    "inputs": list(q.inputs), "notes": list(q.notes)}
        interval = None if self.interval is None else {
            "start_monotonic_s": self.interval.start_monotonic_s,
            "end_monotonic_s": self.interval.end_monotonic_s,
            "duration_s": self.interval.duration_s,
        }
        return {
            "result_id": self.result_id, "status": self.status.value,
            "interval": interval,
            "gross_energy": quantity(self.gross_energy),
            "baseline_energy": quantity(self.baseline_energy),
            "incremental_energy": quantity(self.incremental_energy),
            "attribution": None if self.attribution is None else {
                "energy": quantity(self.attribution.energy), "share": self.attribution.share,
                "basis": self.attribution.basis, "assumption": self.attribution.assumption},
            "baseline": None if self.baseline is None else {
                "power_w": self.baseline.power_w, "method": self.baseline.method,
                "domain": self.baseline.domain, "profile_id": self.baseline.profile_id,
                "uncertainty_w": self.baseline.uncertainty_w,
                "stability": self.baseline.stability,
                "protocol_version": self.baseline.protocol_version},
            "start_reading": None if self.start_reading is None else {
                "value_j": self.start_reading.value_j, "monotonic_s": self.start_reading.monotonic_s,
                "counter_id": self.start_reading.counter_id},
            "end_reading": None if self.end_reading is None else {
                "value_j": self.end_reading.value_j, "monotonic_s": self.end_reading.monotonic_s,
                "counter_id": self.end_reading.counter_id},
            "workload_usage": None if self.workload_usage is None else {
                "workload_cpu_s": self.workload_usage.workload_cpu_s,
                "system_busy_cpu_s": self.workload_usage.system_busy_cpu_s,
                "process_identity": self.workload_usage.process_identity,
                "provenance": self.workload_usage.provenance},
            "reasons": list(self.reasons), "workload_error": self.workload_error,
            "metadata": dict(self.metadata),
        }
