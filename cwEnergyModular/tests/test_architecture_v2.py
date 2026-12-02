"""Deterministic tests for the v2 domain/application slice; no hardware required."""
import unittest
from cwEnergyModular.architecture_v2 import (
    BaselineSnapshot, EnergyKind, EnergyReading, MeasurementRequest,
    MeasurementService, MeasurementStatus, WorkloadUsage,
)

class Counter:
    def __init__(self, readings): self.readings = iter(readings)
    def read(self): return next(self.readings)
class Baselines:
    def __init__(self, value): self.value = value
    def current(self, *, session_id, method, domain): return self.value
class Observer:
    def __init__(self, usage): self.usage = usage
    def observe(self, workload_id): return self.usage

def reading(value, timestamp, counter="pkg0"):
    return EnergyReading(value, timestamp, "emi-counter", "cpu_package", counter, uncertainty_j=0.1)

class MeasurementServiceTests(unittest.TestCase):
    def make_service(self, readings, baseline=None, usage=None):
        return MeasurementService(Counter(readings), Baselines(baseline), Observer(usage or WorkloadUsage(2.0, 4.0)))
    def request(self):
        return MeasurementRequest("workload-1", "emi-counter", "cpu_package", "session-1", result_id="result-1")

    def test_gross_baseline_incremental_and_allocation_are_distinct(self):
        baseline = BaselineSnapshot(10, "emi-counter", "cpu_package", "session-1", "profile-1",
                                    uncertainty_w=0.2, stability="stable")
        result = self.make_service([reading(100, 1), reading(160, 4)], baseline).execute(self.request(), lambda: None)
        self.assertEqual(result.status, MeasurementStatus.COMPLETE)
        self.assertEqual(result.gross_energy.kind, EnergyKind.MEASURED)
        self.assertEqual(result.gross_energy.joules, 60)
        self.assertEqual(result.baseline_energy.joules, 30)
        self.assertEqual(result.incremental_energy.joules, 30)
        self.assertEqual(result.attribution.energy.kind, EnergyKind.ATTRIBUTED)
        self.assertEqual(result.attribution.share, 0.5)
        self.assertIn("not direct process-level", result.attribution.energy.notes[0])

    def test_negative_incremental_energy_is_not_clamped(self):
        baseline = BaselineSnapshot(30, "emi-counter", "cpu_package", "session-1", "profile-2", stability="stable")
        result = self.make_service([reading(10, 1), reading(20, 2)], baseline).execute(self.request(), lambda: None)
        self.assertEqual(result.incremental_energy.joules, -20)

    def test_missing_baseline_keeps_gross_and_marks_incomplete(self):
        result = self.make_service([reading(1, 1), reading(11, 2)]).execute(self.request(), lambda: None)
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertEqual(result.gross_energy.joules, 10)
        self.assertIsNone(result.incremental_energy)
        self.assertIsNone(result.attribution)

    def test_counter_identity_change_invalidates_window(self):
        result = self.make_service([reading(1, 1, "a"), reading(11, 2, "b")]).execute(self.request(), lambda: None)
        self.assertEqual(result.status, MeasurementStatus.INVALID)
        self.assertIn("counter_identity_changed", result.reasons)
        self.assertIsNone(result.gross_energy)

    def test_nonmonotonic_timestamp_returns_invalid_without_fabricated_interval(self):
        result = self.make_service([reading(1, 2), reading(11, 1)]).execute(self.request(), lambda: None)
        self.assertEqual(result.status, MeasurementStatus.INVALID)
        self.assertIsNone(result.interval)
        self.assertIsNone(result.as_dict()["interval"])

    def test_workload_exception_still_closes_energy_window(self):
        baseline = BaselineSnapshot(0, "emi-counter", "cpu_package", "session-1", "profile-3", stability="stable")
        def fail(): raise RuntimeError("model crashed")
        result = self.make_service([reading(0, 1), reading(7, 2)], baseline).execute(self.request(), fail)
        self.assertEqual(result.status, MeasurementStatus.WORKLOAD_FAILED)
        self.assertEqual(result.gross_energy.joules, 7)
        self.assertIn("RuntimeError", result.workload_error)

    def test_invalid_cpu_share_does_not_create_attribution(self):
        baseline = BaselineSnapshot(0, "emi-counter", "cpu_package", "session-1", "profile-4", stability="stable")
        usage = WorkloadUsage(5, 4)
        result = self.make_service([reading(0, 1), reading(10, 2)], baseline, usage).execute(self.request(), lambda: None)
        self.assertIsNone(result.attribution)
        self.assertIn("workload_cpu_time_exceeds_system_busy_cpu_time", result.reasons)

    def test_baseline_from_different_session_is_rejected(self):
        baseline = BaselineSnapshot(1, "emi-counter", "cpu_package", "other-session", "profile-x", stability="stable")
        result = self.make_service([reading(0, 1), reading(10, 2)], baseline).execute(self.request(), lambda: None)
        self.assertIsNone(result.incremental_energy)
        self.assertIn("baseline_method_domain_or_session_mismatch", result.reasons)

    def test_unstable_baseline_is_not_used(self):
        baseline = BaselineSnapshot(1, "emi-counter", "cpu_package", "session-1", "profile-unstable", stability="unstable")
        result = self.make_service([reading(0, 1), reading(10, 2)], baseline).execute(self.request(), lambda: None)
        self.assertIsNone(result.incremental_energy)
        self.assertIn("baseline_not_stable", result.reasons)

    def test_domain_rejects_nonfinite_and_negative_uncertainty(self):
        with self.assertRaises(ValueError): EnergyReading(float("nan"), 1, "m", "d", "c")
        with self.assertRaises(ValueError): BaselineSnapshot(1, "m", "d", "s", "p", uncertainty_w=-1)

if __name__ == "__main__":
    unittest.main()
