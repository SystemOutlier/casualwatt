"""Framework-independent use case for measuring one bounded workload."""
from dataclasses import dataclass
from math import hypot
from typing import Callable
from uuid import uuid4
from .domain import Attribution, EnergyKind, EnergyQuantity, MeasurementResult, MeasurementStatus, TimeInterval
from .ports import BaselineProvider, EnergySource, WorkloadObserver

@dataclass(frozen=True, slots=True)
class MeasurementRequest:
    workload_id: str
    method: str
    domain: str
    session_id: str
    result_id: str | None = None
    metadata: dict[str, object] | None = None
    def __post_init__(self):
        if not all(v.strip() for v in (self.workload_id, self.method, self.domain, self.session_id)):
            raise ValueError("workload_id, method, domain and session_id are required")

class MeasurementService:
    """Capture gross energy, derive baseline-adjusted energy and qualify allocation.

    The caller owns workload lifecycle. The observer brackets execution to capture
    process-tree CPU-time deltas even when the workload exits before the final read.
    """
    def __init__(self, source: EnergySource, baselines: BaselineProvider, observer: WorkloadObserver):
        self._source, self._baselines, self._observer = source, baselines, observer

    def execute(self, request: MeasurementRequest, workload: Callable[[], object]) -> MeasurementResult:
        observation = self._observer.begin(request.workload_id)
        start = self._source.read()
        if (start.method, start.domain) != (request.method, request.domain):
            raise ValueError("energy source does not match requested method/domain")
        workload_error = None
        try:
            workload()
        except Exception as exc:
            workload_error = f"{type(exc).__name__}: {exc}"
        end = self._source.read()
        usage = self._observer.finish(observation)
        result_id, reasons = request.result_id or str(uuid4()), []
        identity_ok = start.counter_id == end.counter_id and start.method == end.method and start.domain == end.domain
        monotonic_ok = end.value_j >= start.value_j and end.monotonic_s > start.monotonic_s
        if not identity_ok or not monotonic_ok:
            if not identity_ok: reasons.append("counter_identity_changed")
            if not monotonic_ok: reasons.append("counter_reset_or_nonmonotonic")
            return MeasurementResult(result_id, None, MeasurementStatus.INVALID, None, None, None,
                None, None, start, end, usage, tuple(reasons), workload_error, request.metadata or {})
        interval = TimeInterval(start.monotonic_s, end.monotonic_s)
        gross_u = hypot(start.uncertainty_j, end.uncertainty_j) if start.uncertainty_j is not None and end.uncertainty_j is not None else None
        gross = EnergyQuantity(end.value_j-start.value_j, EnergyKind.MEASURED, start.method, start.domain,
                               gross_u, ("counter_start", "counter_end"))
        baseline = self._baselines.current(session_id=request.session_id, method=start.method, domain=start.domain)
        if baseline is not None and (
            baseline.method != start.method or baseline.domain != start.domain or baseline.session_id != request.session_id
        ):
            reasons.append("baseline_method_domain_or_session_mismatch")
            baseline = None
        if baseline is not None and baseline.stability != "stable":
            reasons.append("baseline_not_stable")
            baseline = None
        baseline_energy = incremental = None
        if baseline is None:
            reasons.append("baseline_unavailable_incremental_not_computed")
        else:
            baseline_j = baseline.power_w * interval.duration_s
            baseline_u = baseline.uncertainty_w * interval.duration_s if baseline.uncertainty_w is not None else None
            baseline_energy = EnergyQuantity(baseline_j, EnergyKind.DERIVED,
                "session_baseline_power_times_counter_interval", baseline.domain, baseline_u,
                ("baseline.power_w", "counter_interval.duration_s"),
                (f"session_id={baseline.session_id}", f"profile_id={baseline.profile_id}",
                 f"protocol_version={baseline.protocol_version}"))
            incremental_u = hypot(gross_u, baseline_u) if gross_u is not None and baseline_u is not None else None
            incremental = EnergyQuantity(gross.joules-baseline_j, EnergyKind.DERIVED,
                "gross_minus_session_baseline", start.domain, incremental_u,
                ("gross_energy", "baseline_energy"),
                ("signed value retained; uncertainty assumes independent inputs",))
        attribution = self._attribute(incremental, usage, reasons)
        status = MeasurementStatus.WORKLOAD_FAILED if workload_error else (
            MeasurementStatus.COMPLETE if baseline is not None else MeasurementStatus.INCOMPLETE)
        return MeasurementResult(result_id, interval, status, gross, baseline_energy, incremental,
            attribution, baseline, start, end, usage, tuple(reasons), workload_error, request.metadata or {})

    @staticmethod
    def _attribute(incremental, usage, reasons):
        if incremental is None:
            reasons.append("attribution_requires_incremental_energy")
            return None
        w, busy = usage.workload_cpu_s, usage.system_busy_cpu_s
        if w is None or busy is None or busy <= 0:
            reasons.append("cpu_time_share_unavailable_or_zero_denominator")
            return None
        if w > busy:
            reasons.append("workload_cpu_time_exceeds_system_busy_cpu_time")
            return None
        share = w / busy
        allocated = EnergyQuantity(incremental.joules*share, EnergyKind.ATTRIBUTED,
            "cpu_busy_time_proportional_allocation", incremental.domain, None,
            ("incremental_energy", "workload_cpu_s", "system_busy_cpu_s"),
            ("allocation proxy, not direct process-level energy measurement", "model uncertainty not quantified"))
        return Attribution(allocated, share, "workload_cpu_s/system_busy_cpu_s",
            "Assumes energy share is proportional to CPU busy-time share.")
