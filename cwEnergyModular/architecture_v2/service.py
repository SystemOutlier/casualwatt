"""Framework-independent use case for measuring one bounded workload."""
from dataclasses import dataclass
from math import hypot
from typing import Callable
from uuid import uuid4
from .baseline_session import BaselineSessionWorkflow
from .domain import (
    Attribution, BaselineAnalysisEvidence, BaselineSample, BaselineSessionEvidence,
    BaselineWindowEvidence, EnergyKind, EnergyQuantity, MeasurementResult,
    MeasurementStatus, TimeInterval,
)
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

    def execute(
        self,
        request: MeasurementRequest,
        workload: Callable[[], object],
        *,
        baseline_session: BaselineSessionWorkflow | None = None,
    ) -> MeasurementResult:
        if baseline_session is not None and (
            baseline_session.session_id != request.session_id
            or baseline_session.method != request.method
            or baseline_session.domain != request.domain
        ):
            raise ValueError("baseline session does not match measurement session/method/domain")
        if baseline_session is not None:
            baseline_session.begin()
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
        baseline_session_result = baseline_session.finish() if baseline_session is not None else None
        result_id, reasons = request.result_id or str(uuid4()), []
        metadata = dict(request.metadata or {})
        baseline_evidence = (
            self._baseline_session_evidence(baseline_session_result)
            if baseline_session_result is not None else None
        )
        identity_ok = start.counter_id == end.counter_id and start.method == end.method and start.domain == end.domain
        monotonic_ok = end.value_j >= start.value_j and end.monotonic_s > start.monotonic_s
        if not identity_ok or not monotonic_ok:
            if not identity_ok: reasons.append("counter_identity_changed")
            if not monotonic_ok: reasons.append("counter_reset_or_nonmonotonic")
            return MeasurementResult(result_id, None, MeasurementStatus.INVALID, None, None, None,
                None, None, start, end, usage, tuple(reasons), workload_error, metadata,
                baseline_session=baseline_evidence)
        interval = TimeInterval(start.monotonic_s, end.monotonic_s)
        gross_u = hypot(start.uncertainty_j, end.uncertainty_j) if start.uncertainty_j is not None and end.uncertainty_j is not None else None
        gross = EnergyQuantity(end.value_j-start.value_j, EnergyKind.MEASURED, start.method, start.domain,
                               gross_u, ("counter_start", "counter_end"))
        baseline = (
            baseline_session_result.analysis.snapshot
            if baseline_session_result is not None and baseline_session_result.analysis is not None
            else None
            if baseline_session_result is not None
            else self._baselines.current(session_id=request.session_id, method=start.method, domain=start.domain)
        )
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
            attribution, baseline, start, end, usage, tuple(reasons), workload_error, metadata,
            baseline_session=baseline_evidence)

    @staticmethod
    def _baseline_session_evidence(result):
        analysis = result.analysis
        def window_evidence(acquisition):
            window = acquisition.window
            return BaselineWindowEvidence(
                window_id=window.window_id if window is not None else acquisition.window_id,
                start_monotonic_s=acquisition.start_monotonic_s,
                end_monotonic_s=acquisition.end_monotonic_s,
                acquisition_status=acquisition.acquisition_status,
                tail_cv_percent=acquisition.tail_cv_percent,
                samples=tuple(BaselineSample(x.monotonic_s, x.power_w) for x in acquisition.observations),
                reasons=tuple(acquisition.reasons) + ((acquisition.failure,) if acquisition.failure else ()),
            )
        analysis = result.analysis
        return BaselineSessionEvidence(
            session_id=result.session_id,
            profile_id=result.profile_id,
            pre_window=window_evidence(result.pre_acquisition),
            post_window=window_evidence(result.post_acquisition),
            analysis=BaselineAnalysisEvidence(
                pre_median_w=analysis.pre_median_w,
                post_median_w=analysis.post_median_w,
                pre_cv_percent=analysis.pre_cv_percent,
                post_cv_percent=analysis.post_cv_percent,
                pre_post_drift_percent=analysis.pre_post_drift_percent,
                estimator_standard_error_w=analysis.estimator_standard_error_w,
                reasons=tuple(analysis.reasons),
            ) if analysis is not None else None,
        )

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
