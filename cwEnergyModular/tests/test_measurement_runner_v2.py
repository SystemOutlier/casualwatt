"""Deterministic composition tests for the architecture-v2 application entry point."""
import unittest

from cwEnergyModular.architecture_v2 import (
    BaselineSnapshot, EnergyReading, MeasurementRequest, MeasurementRunner,
    MeasurementStatus, WorkloadUsage,
)


class Source:
    def __init__(self):
        self.readings = iter((
            EnergyReading(100, 1, "emi-counter", "cpu_package", "pkg0"),
            EnergyReading(160, 4, "emi-counter", "cpu_package", "pkg0"),
        ))
        self.closed = False

    def read(self):
        return next(self.readings)

    def close(self):
        self.closed = True


class BaselineProvider:
    def current(self, *, session_id, method, domain):
        return BaselineSnapshot(
            10, method, domain, session_id, "profile-runner", stability="stable",
        )


class Observer:
    def begin(self, workload_id):
        return workload_id

    def finish(self, observation):
        return WorkloadUsage(2, 4)


class MeasurementRunnerTests(unittest.TestCase):
    def request(self):
        return MeasurementRequest(
            "workload-runner", "emi-counter", "cpu_package", "session-runner",
            result_id="result-runner", metadata={"model": "fixture"},
        )

    def test_composes_one_record_and_closes_source_after_workload(self):
        source = Source()
        events = []
        runner = MeasurementRunner(
            observer=Observer(), baseline_provider=BaselineProvider(),
            source_factory=lambda: source,
        )
        result = runner.run(
            self.request(), prepare=lambda: events.append("prepare"),
            start=lambda: events.append("start"),
            completion=lambda: events.append("completion"),
            cleanup=lambda: events.append("cleanup"),
        )
        record = result.as_dict()
        self.assertEqual(events, ["prepare", "start", "completion", "cleanup"])
        self.assertTrue(source.closed)
        self.assertEqual(result.status, MeasurementStatus.COMPLETE)
        self.assertEqual(record["result_id"], "result-runner")
        self.assertEqual(record["session_id"], "session-runner")
        self.assertEqual(record["gross_energy"]["joules"], 60)
        self.assertEqual(record["baseline_energy"]["joules"], 30)
        self.assertEqual(record["attribution"]["energy"]["joules"], 15)
        self.assertEqual(record["metadata"]["model"], "fixture")

    def test_source_close_failure_is_preserved_in_result_errors(self):
        source = Source()
        source.close = lambda: (_ for _ in ()).throw(OSError("driver close failed"))
        runner = MeasurementRunner(
            observer=Observer(), baseline_provider=BaselineProvider(),
            source_factory=lambda: source,
        )
        result = runner.run(
            self.request(), prepare=lambda: None, start=lambda: None,
            completion=lambda: None, cleanup=lambda: None,
        )
        self.assertEqual(result.gross_energy.joules, 60)
        self.assertEqual(result.errors["source_close"], "OSError: driver close failed")


if __name__ == "__main__":
    unittest.main()
