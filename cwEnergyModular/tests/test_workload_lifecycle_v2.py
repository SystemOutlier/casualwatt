"""Lifecycle-order and failure-retention tests for generic workloads."""
import unittest

from cwEnergyModular.architecture_v2 import (
    WorkloadLifecycleAdapter,
    WorkloadLifecycleError,
)


class WorkloadLifecycleAdapterTests(unittest.TestCase):
    def test_runs_hooks_in_order_and_returns_completion_result(self):
        events = []
        adapter = WorkloadLifecycleAdapter(
            prepare=lambda: events.append("prepare"),
            start=lambda: events.append("start"),
            completion=lambda: events.append("completion") or "done",
            cleanup=lambda: events.append("cleanup"),
        )

        self.assertEqual(adapter(), "done")
        self.assertEqual(events, ["prepare", "start", "completion", "cleanup"])

    def test_prepare_failure_skips_execution_but_still_cleans_up(self):
        events = []

        def prepare():
            events.append("prepare")
            raise OSError("partial setup")

        adapter = WorkloadLifecycleAdapter(
            prepare=prepare,
            start=lambda: events.append("start"),
            completion=lambda: events.append("completion"),
            cleanup=lambda: events.append("cleanup"),
        )

        with self.assertRaises(WorkloadLifecycleError) as raised:
            adapter()
        self.assertEqual(events, ["prepare", "cleanup"])
        self.assertEqual(raised.exception.failures[0].stage, "prepare")
        self.assertEqual(raised.exception.failures[0].error_type, "OSError")

    def test_completion_and_cleanup_failures_are_both_retained(self):
        def fail_completion():
            raise TimeoutError("workload timed out")

        def fail_cleanup():
            raise OSError("resource release failed")

        adapter = WorkloadLifecycleAdapter(
            prepare=lambda: None,
            start=lambda: None,
            completion=fail_completion,
            cleanup=fail_cleanup,
        )

        with self.assertRaises(WorkloadLifecycleError) as raised:
            adapter()
        self.assertEqual(
            [(failure.stage, failure.error_type) for failure in raised.exception.failures],
            [("completion", "TimeoutError"), ("cleanup", "OSError")],
        )
        self.assertIn("workload timed out", str(raised.exception))
        self.assertIn("resource release failed", str(raised.exception))

    def test_cleanup_failure_after_success_marks_lifecycle_failed(self):
        adapter = WorkloadLifecycleAdapter(
            prepare=lambda: None,
            start=lambda: None,
            completion=lambda: "completed",
            cleanup=lambda: (_ for _ in ()).throw(OSError("cleanup failed")),
        )
        with self.assertRaises(WorkloadLifecycleError) as raised:
            adapter()
        self.assertEqual(raised.exception.failures[0].stage, "cleanup")


if __name__ == "__main__":
    unittest.main()
