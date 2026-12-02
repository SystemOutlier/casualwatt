"""Deterministic composition tests for the architecture-v2 application entry point."""
import unittest

from cwEnergyModular.architecture_v2 import (
    BaselineSnapshot, EnergyReading, MeasurementRequest, MeasurementRunner,
    MeasurementStatus, WorkloadUsage,
)


class Source:
    def __init__(self):
        self.readings = iter((
            EnergyReading(100, 1, "emi-counter", "cpu_package", "pkg0", 0.1, 1000, "pWh", "fake-emi/1"),
            EnergyReading(160, 4, "emi-counter", "cpu_package", "pkg0", 0.1, 1600, "pWh", "fake-emi/1"),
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
            run_id="run-runner", protocol_version="protocol-v2-test",
            configuration={"model": "fixture", "temperature": 0},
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
        self.assertEqual(record["run_id"], "run-runner")
        self.assertEqual(record["protocol_version"], "protocol-v2-test")
        self.assertEqual(record["configuration"]["temperature"], 0)
        self.assertEqual(record["gross_energy"]["joules"], 60)
        self.assertEqual(record["baseline_energy"]["joules"], 30)
        self.assertEqual(record["attribution"]["energy"]["joules"], 15)
        self.assertEqual(record["metadata"]["model"], "fixture")
        self.assertEqual(record["start_reading"]["backend_version"], "fake-emi/1")
        self.assertEqual(record["start_reading"]["raw_unit"], "pWh")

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
