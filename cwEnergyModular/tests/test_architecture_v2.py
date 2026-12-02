"""Deterministic tests for the v2 domain/application slice; no hardware required."""
import unittest
from types import SimpleNamespace
from cwEnergyModular.architecture_v2 import (
    BaselineSnapshot, EnergyKind, EnergyReading, MeasurementRequest,
    MeasurementService, MeasurementStatus, ProcessTreeSnapshot,
    ProcessTreeUsageObserver, WorkloadLifecycleAdapter, WorkloadUsage,
)
class Counter:
    def __init__(self, readings): self.readings = iter(readings)
    def read(self): return next(self.readings)
class Baselines:
    def __init__(self, value): self.value = value
    def current(self, *, session_id, method, domain): return self.value
class FailingBaselines:
    def current(self, *, session_id, method, domain):
        raise OSError("baseline store unavailable")
class CountingBaselines(Baselines):
    def __init__(self, value):
        super().__init__(value)
        self.calls = 0
    def current(self, *, session_id, method, domain):
        self.calls += 1
        return super().current(session_id=session_id, method=method, domain=domain)
class Observer:
    def __init__(self, usage): self.usage = usage
    def begin(self, workload_id): return {"workload_id": workload_id}
    def finish(self, observation): return self.usage
class FailingObserver(Observer):
    def __init__(self, usage, *, fail_at):
        super().__init__(usage)
        self.fail_at = fail_at
        self.finish_called = False
    def begin(self, workload_id):
        if self.fail_at == "begin": raise OSError("observer start failed")
        return super().begin(workload_id)
    def finish(self, observation):
        self.finish_called = True
        if self.fail_at == "finish": raise OSError("observer finish failed")
        return super().finish(observation)
class FailingReadCounter:
    def __init__(self, readings, *, fail_at):
        self.readings = iter(readings)
        self.fail_at = fail_at
        self.calls = 0
    def read(self):
        self.calls += 1
        if self.calls == self.fail_at: raise OSError(f"counter read {self.calls} failed")
        return next(self.readings)
class BaselineWorkflow:
    def __init__(self, snapshot, events):
        self.session_id, self.method, self.domain = snapshot.session_id, "emi-counter", "cpu_package"
        self.snapshot, self.events = snapshot, events
    def begin(self): self.events.append("pre")
    def finish(self):
        self.events.append("post")
        def acquisition(window_id, start, end):
            window = SimpleNamespace(
                window_id=window_id, start_monotonic_s=start, end_monotonic_s=end,
                observations=(SimpleNamespace(monotonic_s=(start + end) / 2, power_w=10.0),),
            )
            return SimpleNamespace(
                window=window, window_id=window_id, acquisition_status="locally_stable",
                tail_cv_percent=0.0, reasons=(), start_monotonic_s=start,
                end_monotonic_s=end, observations=window.observations, failure=None,
            )
        analysis = SimpleNamespace(
            snapshot=self.snapshot, pre_median_w=10.0, post_median_w=10.0,
            pre_cv_percent=0.0, post_cv_percent=0.0, pre_post_drift_percent=0.0,
            estimator_standard_error_w=0.0, reasons=(),
        )
        return SimpleNamespace(
            session_id=self.session_id, profile_id="profile-session",
            pre_acquisition=acquisition("session-1:pre", 0.0, 1.0),
            post_acquisition=acquisition("session-1:post", 1.0, 2.0),
            analysis=analysis,
        )

class FailedBaselineWorkflow(BaselineWorkflow):
    def finish(self):
        self.events.append("post")
        def failed(window_id, observations=()):
            return SimpleNamespace(
                window=None, window_id=window_id, acquisition_status="failed",
                tail_cv_percent=None, reasons=("acquisition_failed",),
                start_monotonic_s=0.0, end_monotonic_s=0.0,
                observations=observations, failure="OSError: counter disconnected",
            )
        return SimpleNamespace(
            session_id=self.session_id, profile_id="profile-session",
            pre_acquisition=failed(
                "session-1:pre", (SimpleNamespace(monotonic_s=0.0, power_w=12.0),)),
            post_acquisition=failed("session-1:post"), analysis=None,
        )
def reading(value, timestamp, counter="pkg0"):
    return EnergyReading(value, timestamp, "emi-counter", "cpu_package", counter, uncertainty_j=0.1)
class MeasurementServiceTests(unittest.TestCase):
    def make_service(self, readings, baseline=None, usage=None):
        return MeasurementService(Counter(readings), Baselines(baseline), Observer(usage or WorkloadUsage(2.0, 4.0)))
    def request(self):
        return MeasurementRequest("workload-1", "emi-counter", "cpu_package", "session-1", result_id="result-1")
    def test_gross_baseline_incremental_and_allocation_are_distinct(self):
        b = BaselineSnapshot(10, "emi-counter", "cpu_package", "session-1", "profile-1", uncertainty_w=0.2, stability="stable")
        r = self.make_service([reading(100, 1), reading(160, 4)], b).execute(self.request(), lambda: None)
        self.assertEqual(r.status, MeasurementStatus.COMPLETE)
        self.assertEqual(r.gross_energy.kind, EnergyKind.MEASURED)
        self.assertEqual(r.gross_energy.joules, 60)
        self.assertEqual(r.baseline_energy.joules, 30)
        self.assertEqual(r.incremental_energy.joules, 30)
        self.assertEqual(r.attribution.energy.kind, EnergyKind.ATTRIBUTED)
        self.assertEqual(r.attribution.share, 0.5)
        self.assertIn("not direct process-level", r.attribution.energy.notes[0])
    def test_negative_incremental_energy_is_not_clamped(self):
        b = BaselineSnapshot(30, "emi-counter", "cpu_package", "session-1", "profile-2", stability="stable")
        r = self.make_service([reading(10, 1), reading(20, 2)], b).execute(self.request(), lambda: None)
        self.assertEqual(r.incremental_energy.joules, -20)
    def test_missing_baseline_keeps_gross_and_marks_incomplete(self):
        r = self.make_service([reading(1, 1), reading(11, 2)]).execute(self.request(), lambda: None)
        self.assertEqual(r.status, MeasurementStatus.INCOMPLETE)
        self.assertEqual(r.gross_energy.joules, 10)
        self.assertIsNone(r.incremental_energy)
        self.assertIsNone(r.attribution)
    def test_counter_identity_change_invalidates_window(self):
        r = self.make_service([reading(1, 1, "a"), reading(11, 2, "b")]).execute(self.request(), lambda: None)
        self.assertEqual(r.status, MeasurementStatus.INVALID)
        self.assertIn("counter_identity_changed", r.reasons)
        self.assertIsNone(r.gross_energy)
    def test_nonmonotonic_timestamp_returns_invalid_without_fabricated_interval(self):
        r = self.make_service([reading(1, 2), reading(11, 1)]).execute(self.request(), lambda: None)
        self.assertEqual(r.status, MeasurementStatus.INVALID)
        self.assertIsNone(r.interval)
        self.assertIsNone(r.as_dict()["interval"])
    def test_workload_exception_still_closes_energy_window(self):
        b = BaselineSnapshot(0, "emi-counter", "cpu_package", "session-1", "profile-3", stability="stable")
        def fail(): raise RuntimeError("model crashed")
        r = self.make_service([reading(0, 1), reading(7, 2)], b).execute(self.request(), fail)
        self.assertEqual(r.status, MeasurementStatus.WORKLOAD_FAILED)
        self.assertEqual(r.gross_energy.joules, 7)
        self.assertIn("RuntimeError", r.workload_error)
    def test_invalid_cpu_share_does_not_create_attribution(self):
        b = BaselineSnapshot(0, "emi-counter", "cpu_package", "session-1", "profile-4", stability="stable")
        r = self.make_service([reading(0, 1), reading(10, 2)], b, WorkloadUsage(5, 4)).execute(self.request(), lambda: None)
        self.assertIsNone(r.attribution)
        self.assertIn("workload_cpu_time_exceeds_system_busy_cpu_time", r.reasons)
    def test_baseline_from_different_session_is_rejected(self):
        b = BaselineSnapshot(1, "emi-counter", "cpu_package", "other-session", "profile-x", stability="stable")
        r = self.make_service([reading(0, 1), reading(10, 2)], b).execute(self.request(), lambda: None)
        self.assertIsNone(r.incremental_energy)
        self.assertIn("baseline_method_domain_or_session_mismatch", r.reasons)
    def test_unstable_baseline_is_not_used(self):
        b = BaselineSnapshot(1, "emi-counter", "cpu_package", "session-1", "profile-unstable", stability="unstable")
        r = self.make_service([reading(0, 1), reading(10, 2)], b).execute(self.request(), lambda: None)
        self.assertIsNone(r.incremental_energy)
        self.assertIn("baseline_not_stable", r.reasons)
    def test_session_workflow_brackets_workload_and_stable_snapshot_is_used(self):
        events = []
        b = BaselineSnapshot(10, "emi-counter", "cpu_package", "session-1", "profile-session", stability="stable")
        service = self.make_service([reading(100, 1), reading(160, 4)])
        result = service.execute(
            self.request(), lambda: events.append("workload"),
            baseline_session=BaselineWorkflow(b, events),
        )
        self.assertEqual(events, ["pre", "workload", "post"])
        self.assertEqual(result.baseline, b)
        self.assertEqual(result.incremental_energy.joules, 30)
        self.assertEqual(result.baseline_session.pre_window.samples[0].power_w, 10.0)
        self.assertNotIn("baseline_session", result.metadata)
        self.assertEqual(
            result.as_dict()["baseline_session"]["pre_window"]["samples"][0]["power_w"],
            10.0,
        )
    def test_session_workflow_unstable_snapshot_is_not_used(self):
        events = []
        b = BaselineSnapshot(10, "emi-counter", "cpu_package", "session-1", "profile-session", stability="unstable")
        result = self.make_service([reading(100, 1), reading(160, 4)]).execute(
            self.request(), lambda: events.append("workload"),
            baseline_session=BaselineWorkflow(b, events),
        )
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertIsNone(result.baseline_energy)
        self.assertIsNone(result.incremental_energy)
        self.assertIn("baseline_not_stable", result.reasons)
        self.assertEqual(result.baseline_session.analysis.reasons, ())
    def test_invalid_counter_still_retains_baseline_session_evidence(self):
        events = []
        b = BaselineSnapshot(10, "emi-counter", "cpu_package", "session-1", "profile-session", stability="stable")
        result = self.make_service([reading(100, 1, "counter-a"), reading(160, 4, "counter-b")]).execute(
            self.request(), lambda: events.append("workload"),
            baseline_session=BaselineWorkflow(b, events),
        )
        self.assertEqual(result.status, MeasurementStatus.INVALID)
        self.assertEqual(result.baseline_session.pre_window.window_id, "session-1:pre")
        self.assertIsNotNone(result.as_dict()["baseline_session"])

    def test_failed_session_baseline_is_retained_and_not_replaced_by_provider(self):
        events = []
        provider_baseline = BaselineSnapshot(
            10, "emi-counter", "cpu_package", "session-1", "profile-session", stability="stable")
        service = self.make_service([reading(100, 1), reading(160, 4)], baseline=provider_baseline)
        result = service.execute(
            self.request(), lambda: events.append("workload"),
            baseline_session=FailedBaselineWorkflow(provider_baseline, events),
        )
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertIsNone(result.baseline)
        self.assertIsNone(result.baseline_session.analysis)
        serialized = result.as_dict()["baseline_session"]
        self.assertEqual(serialized["pre_window"]["acquisition_status"], "failed")
        self.assertEqual(serialized["pre_window"]["reasons"][-1], "OSError: counter disconnected")
        self.assertEqual(serialized["pre_window"]["samples"][0]["power_w"], 12.0)

    def test_counter_start_failure_still_runs_workload_and_retains_end_read(self):
        events = []
        observer = Observer(WorkloadUsage(2.0, 4.0))
        service = MeasurementService(
            FailingReadCounter([reading(160, 4)], fail_at=1),
            Baselines(None), observer,
        )
        result = service.execute(self.request(), lambda: events.append("workload"))
        self.assertEqual(events, ["workload"])
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertIsNone(result.start_reading)
        self.assertEqual(result.end_reading.value_j, 160)
        self.assertEqual(result.errors["counter_start"], "OSError: counter read 1 failed")
        self.assertEqual(result.as_dict()["errors"], dict(result.errors))

    def test_counter_end_failure_retains_start_read_and_finishes_observer(self):
        observer = Observer(WorkloadUsage(2.0, 4.0))
        service = MeasurementService(
            FailingReadCounter([reading(100, 1)], fail_at=2), Baselines(None), observer)
        result = service.execute(self.request(), lambda: None)
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertEqual(result.start_reading.value_j, 100)
        self.assertIsNone(result.end_reading)
        self.assertEqual(result.errors["counter_end"], "OSError: counter read 2 failed")
        self.assertIsNotNone(result.workload_usage)

    def test_observer_failures_do_not_discard_valid_energy_measurement(self):
        baseline = BaselineSnapshot(
            10, "emi-counter", "cpu_package", "session-1", "profile-1", stability="stable")
        for fail_at in ("begin", "finish"):
            with self.subTest(fail_at=fail_at):
                observer = FailingObserver(WorkloadUsage(2.0, 4.0), fail_at=fail_at)
                service = MeasurementService(Counter([reading(100, 1), reading(160, 4)]),
                                             Baselines(baseline), observer)
                result = service.execute(self.request(), lambda: None)
                self.assertEqual(result.status, MeasurementStatus.COMPLETE)
                self.assertIsNotNone(result.gross_energy)
                self.assertIsNone(result.attribution)
                self.assertIn(f"observer_{fail_at}", result.errors)
                self.assertEqual(observer.finish_called, fail_at == "finish")

    def test_workload_failure_is_reported_with_counter_evidence(self):
        baseline = BaselineSnapshot(
            10, "emi-counter", "cpu_package", "session-1", "profile-1", stability="stable")
        def workload():
            raise RuntimeError("model process failed")
        result = self.make_service(
            [reading(100, 1), reading(160, 4)], baseline).execute(self.request(), workload)
        self.assertEqual(result.status, MeasurementStatus.WORKLOAD_FAILED)
        self.assertEqual(result.workload_error, "RuntimeError: model process failed")
        self.assertEqual(result.gross_energy.joules, 60)
        self.assertIsNotNone(result.end_reading)

    def test_lifecycle_adapter_failure_is_reported_by_measurement_service(self):
        baseline = BaselineSnapshot(
            10, "emi-counter", "cpu_package", "session-1", "profile-1", stability="stable")
        events = []

        def completion():
            events.append("completion")
            raise TimeoutError("workload timed out")

        workload = WorkloadLifecycleAdapter(
            prepare=lambda: events.append("prepare"),
            start=lambda: events.append("start"),
            completion=completion,
            cleanup=lambda: events.append("cleanup"),
        )
        result = self.make_service([reading(100, 1), reading(160, 4)], baseline).execute(
            self.request(), workload)
        self.assertEqual(events, ["prepare", "start", "completion", "cleanup"])
        self.assertEqual(result.status, MeasurementStatus.WORKLOAD_FAILED)
        self.assertIn("completion: TimeoutError: workload timed out", result.workload_error)
        self.assertEqual(result.gross_energy.joules, 60)

    def test_process_tree_observer_supplies_session_attribution(self):
        baseline = BaselineSnapshot(
            10, "emi-counter", "cpu_package", "session-1", "profile-1", stability="stable")
        snapshots = iter((
            ProcessTreeSnapshot("pid:42:start:1", 5.0, 20.0, True, "fake-v1"),
            ProcessTreeSnapshot("pid:42:start:1", 7.0, 24.0, True, "fake-v1"),
        ))
        observer = ProcessTreeUsageObserver(lambda workload_id: next(snapshots))
        service = MeasurementService(
            Counter([reading(100, 1), reading(160, 4)]), Baselines(baseline), observer)
        result = service.execute(self.request(), lambda: None)
        self.assertEqual(result.workload_usage.workload_cpu_s, 2.0)
        self.assertEqual(result.workload_usage.system_busy_cpu_s, 4.0)
        self.assertEqual(result.attribution.share, 0.5)
        self.assertEqual(result.as_dict()["workload_usage"]["status"], "observed")

    def test_process_identity_unavailable_keeps_energy_without_allocation(self):
        baseline = BaselineSnapshot(
            10, "emi-counter", "cpu_package", "session-1", "profile-1", stability="stable")
        snapshots = iter((
            ProcessTreeSnapshot(None, 0.0, 20.0, None, "fake-v1"),
            ProcessTreeSnapshot("pid:42:start:1", 7.0, 24.0, True, "fake-v1"),
        ))
        observer = ProcessTreeUsageObserver(lambda workload_id: next(snapshots))
        service = MeasurementService(
            Counter([reading(100, 1), reading(160, 4)]), Baselines(baseline), observer)
        result = service.execute(self.request(), lambda: None)
        self.assertEqual(result.status, MeasurementStatus.COMPLETE)
        self.assertEqual(result.gross_energy.joules, 60)
        self.assertIsNone(result.attribution)
        self.assertEqual(result.workload_usage.workload_cpu_s, None)
        self.assertEqual(result.workload_usage.status.value, "identity_unavailable")
        self.assertIn("workload_usage_identity_unavailable", result.reasons)

    def test_baseline_provider_failure_leaves_gross_energy_unadjusted(self):
        service = MeasurementService(
            Counter([reading(100, 1), reading(160, 4)]),
            FailingBaselines(), Observer(WorkloadUsage(2.0, 4.0)),
        )
        result = service.execute(self.request(), lambda: None)
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertEqual(result.gross_energy.joules, 60)
        self.assertIsNone(result.incremental_energy)
        self.assertEqual(result.errors["baseline_provider"], "OSError: baseline store unavailable")

    def test_explicit_session_failure_does_not_fall_back_to_provider(self):
        provider_baseline = BaselineSnapshot(
            10, "emi-counter", "cpu_package", "session-1", "profile-1", stability="stable")
        provider = CountingBaselines(provider_baseline)
        service = MeasurementService(
            Counter([reading(100, 1), reading(160, 4)]), provider,
            Observer(WorkloadUsage(2.0, 4.0)),
        )

        class BrokenBaselineWorkflow:
            session_id = "session-1"
            method = "emi-counter"
            domain = "cpu_package"
            def begin(self): raise OSError("pre baseline unavailable")
            def finish(self): raise RuntimeError("session never started")

        result = service.execute(
            self.request(), lambda: None, baseline_session=BrokenBaselineWorkflow())
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertIsNone(result.baseline)
        self.assertEqual(provider.calls, 0)
        self.assertEqual(result.errors["baseline_pre"], "OSError: pre baseline unavailable")
        self.assertEqual(result.errors["baseline_post"], "RuntimeError: session never started")
    def test_session_workflow_identity_must_match_request(self):
        events = []
        b = BaselineSnapshot(10, "emi-counter", "cpu_package", "other-session", "profile-session", stability="stable")
        with self.assertRaises(ValueError):
            self.make_service([reading(100, 1), reading(160, 4)]).execute(
                self.request(), lambda: None, baseline_session=BaselineWorkflow(b, events),
            )
        self.assertEqual(events, [])
    def test_baseline_window_evidence_rejects_out_of_window_sample(self):
        from cwEnergyModular.architecture_v2 import BaselineSample, BaselineWindowEvidence
        with self.assertRaises(ValueError):
            BaselineWindowEvidence(
                "pre", 1.0, 3.0, "locally_stable",
                (BaselineSample(3.1, 10.0),),
            )
    def test_domain_rejects_nonfinite_and_negative_uncertainty(self):
        with self.assertRaises(ValueError): EnergyReading(float("nan"), 1, "m", "d", "c")
        with self.assertRaises(ValueError): BaselineSnapshot(1, "m", "d", "s", "p", uncertainty_w=-1)
    def test_wall_time_utc_requires_explicit_zero_offset(self):
        with self.assertRaisesRegex(ValueError, "UTC offset"):
            EnergyReading(1, 1, "m", "d", "c", wall_time_utc="2026-12-02T12:00:00")
        with self.assertRaisesRegex(ValueError, "expressed in UTC"):
            EnergyReading(1, 1, "m", "d", "c", wall_time_utc="2026-12-02T13:00:00+01:00")
if __name__ == "__main__":
    unittest.main()
