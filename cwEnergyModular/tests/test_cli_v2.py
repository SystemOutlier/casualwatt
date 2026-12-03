"""Deterministic tests for the architecture-v2 CLI vertical slice.

Exercises ``architecture_v2.cli.main`` with injected fakes: no hardware, no
network. Verifies the slice gate: record produced, CSV exported, source closed,
unavailable source -> exit 2, inference failure -> exit 1.
"""
import tempfile
import unittest
from pathlib import Path

from cwEnergyModular.architecture_v2 import (
    BaselineSnapshot, EnergyReading, MeasurementStatus, WorkloadUsage,
    WorkloadUsageStatus, cli_main,
)
from cwEnergyModular.architecture_v2.adapters import UnsupportedEnergyPlatform
from cwEnergyModular.architecture_v2.storage import CanonicalRunStore
from cwEnergyModular.architecture_v2.baseline_session import BaselineSessionResult, BaselineSessionState
from cwEnergyModular.architecture_v2.domain import MeasurementResult


class _FakeSource:
    method = "emi-counter"
    domain = "cpu_package"

    def __init__(self):
        self._readings = iter((
            EnergyReading(100.0, 1.0, "emi-counter", "cpu_package", "pkg0", 0.1, 1000, "pWh", "fake-emi/1"),
            EnergyReading(160.0, 4.0, "emi-counter", "cpu_package", "pkg0", 0.1, 1600, "pWh", "fake-emi/1"),
        ))
        self.closed = False

    def read(self):
        return next(self._readings)

    def close(self):
        self.closed = True


class _FakeObserver:
    def begin(self, workload_id):
        return workload_id

    def finish(self, observation):
        return WorkloadUsage(2.0, 4.0)


class _FakeInference:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.calls = 0

    def run(self, *, model, prompt, temperature, num_predict):
        self.calls += 1
        if self.fail:
            raise RuntimeError("ollama unreachable")
        return {
            "text": "ok", "prompt_tokens": 10, "completion_tokens": 20,
            "latency_s": 0.5, "raw": {"response": "ok"},
        }


def _argv(tmp: str, *, model="qwen2.5:0.5b", prompt="ciao") -> list[str]:
    return [
        "--model", model, "--prompt", prompt,
        "--run-id", "run-cli-test", "--session-id", "session-cli-test",
        "--workload-id", "workload-cli-test", "--output-dir", tmp,
        "--platform", "windows",
        "--no-baseline",
    ]


class CliVerticalSliceTests(unittest.TestCase):
    def test_records_one_result_and_exports_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _FakeSource()
            inference = _FakeInference()
            store = CanonicalRunStore(tmp)
            code = cli_main(
                _argv(tmp),
                source_factory=lambda: source,
                observer=_FakeObserver(),
                inference=inference,
                store=store,
            )
            self.assertEqual(code, 0)
            self.assertTrue(source.closed)
            self.assertEqual(inference.calls, 1)
            csv_path = Path(tmp) / "run-cli-test" / "result.csv"
            self.assertTrue(csv_path.is_file())
            header = csv_path.read_text(encoding="utf-8").splitlines()[0]
            self.assertIn("result_id", header)
            self.assertIn("gross_energy_json", header)
            records = store.replay("run-cli-test")
            results = [r for r in records if r.get("record_type") == "measurement_result"]
            self.assertEqual(len(results), 1)
            # No baseline session is wired in the slice: status is INCOMPLETE
            # (explicit), incremental energy is not computed.
            self.assertEqual(results[0]["result"]["status"], MeasurementStatus.INCOMPLETE.value)
            self.assertIsNone(results[0]["result"]["incremental_energy"])
            self.assertEqual(results[0]["result"]["gross_energy"]["joules"], 60.0)

    def test_unsupported_platform_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            def _factory():
                raise UnsupportedEnergyPlatform("no adapter for OS 'plan9'")

            code = cli_main(
                _argv(tmp), source_factory=_factory,
                observer=_FakeObserver(), inference=_FakeInference(),
                store=CanonicalRunStore(tmp),
            )
            self.assertEqual(code, 2)

    def test_inference_failure_is_recorded_as_workload_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _FakeSource()
            store = CanonicalRunStore(tmp)
            code = cli_main(
                _argv(tmp),
                source_factory=lambda: source,
                observer=_FakeObserver(),
                inference=_FakeInference(fail=True),
                store=store,
            )
            # The workload failure is recorded (WORKLOAD_FAILED), not raised: the
            # energy measurement still produced a record with the error explicit.
            self.assertEqual(code, 0)
            records = store.replay("run-cli-test")
            result = next(r["result"] for r in records
                          if r.get("record_type") == "measurement_result")
            self.assertEqual(result["status"], MeasurementStatus.WORKLOAD_FAILED.value)
            self.assertIn("ollama", result["workload_error"].lower())

    def test_noop_observer_leaves_attribution_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _FakeSource()
            store = CanonicalRunStore(tmp)
            code = cli_main(
                _argv(tmp),
                source_factory=lambda: source,
                observer=None,
                inference=_FakeInference(),
                store=store,
            )
            self.assertEqual(code, 0)
            records = store.replay("run-cli-test")
            result = next(r["result"] for r in records
                          if r.get("record_type") == "measurement_result")
            self.assertIsNone(result["attribution"])
            self.assertEqual(
                result["workload_usage"]["status"],
                WorkloadUsageStatus.PROCESS_STATE_UNAVAILABLE.value,
            )


if __name__ == "__main__":
    unittest.main()