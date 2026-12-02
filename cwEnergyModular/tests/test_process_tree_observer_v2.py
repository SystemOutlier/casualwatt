"""Deterministic tests for CPU-time process observer contracts."""
import unittest

from cwEnergyModular.architecture_v2 import (
    ProcessTreeSnapshot,
    ProcessTreeUsageObserver,
    WorkloadUsageStatus,
)


def snapshot(identity="process:42:created:1", workload=10.0, busy=100.0,
             alive=True, provenance="fake-process-tree-v1"):
    return ProcessTreeSnapshot(identity, workload, busy, alive, provenance)


class ProcessTreeUsageObserverTests(unittest.TestCase):
    def observe(self, before, after):
        samples = iter((before, after))
        observer = ProcessTreeUsageObserver(lambda workload_id: next(samples))
        token = observer.begin("workload-1")
        return observer.finish(token)

    def test_derives_cpu_time_deltas_for_same_identity(self):
        usage = self.observe(snapshot(workload=10, busy=100), snapshot(workload=12, busy=107))
        self.assertEqual(usage.workload_cpu_s, 2)
        self.assertEqual(usage.system_busy_cpu_s, 7)
        self.assertEqual(usage.process_identity, "process:42:created:1")
        self.assertEqual(usage.status, WorkloadUsageStatus.OBSERVED)

    def test_process_termination_retains_final_cpu_deltas(self):
        usage = self.observe(snapshot(workload=3, busy=20), snapshot(workload=4, busy=23, alive=False))
        self.assertEqual(usage.status, WorkloadUsageStatus.PROCESS_TERMINATED)
        self.assertEqual(usage.workload_cpu_s, 1)
        self.assertEqual(usage.system_busy_cpu_s, 3)

    def test_identity_missing_at_either_edge_is_explicit_not_zero(self):
        for before, after in (
            (snapshot(identity=None), snapshot()),
            (snapshot(), snapshot(identity=None)),
        ):
            with self.subTest(before=before.identity, after=after.identity):
                usage = self.observe(before, after)
                self.assertEqual(usage.status, WorkloadUsageStatus.IDENTITY_UNAVAILABLE)
                self.assertIsNone(usage.workload_cpu_s)
                self.assertIsNone(usage.system_busy_cpu_s)
                self.assertIn("process_identity_unavailable", usage.reasons[0])

    def test_identity_change_invalidates_cpu_deltas(self):
        usage = self.observe(snapshot(), snapshot(identity="process:99:created:2"))
        self.assertEqual(usage.status, WorkloadUsageStatus.IDENTITY_CHANGED)
        self.assertIsNone(usage.workload_cpu_s)
        self.assertIsNone(usage.system_busy_cpu_s)

    def test_provenance_change_invalidates_cpu_deltas(self):
        usage = self.observe(snapshot(), snapshot(provenance="other-reader-v2"))
        self.assertEqual(usage.status, WorkloadUsageStatus.PROVENANCE_CHANGED)
        self.assertIsNone(usage.workload_cpu_s)

    def test_missing_cpu_time_preserves_other_delta_but_marks_unavailable(self):
        usage = self.observe(
            snapshot(workload=10, busy=None), snapshot(workload=12, busy=105))
        self.assertEqual(usage.status, WorkloadUsageStatus.CPU_TIME_UNAVAILABLE)
        self.assertEqual(usage.workload_cpu_s, 2)
        self.assertIsNone(usage.system_busy_cpu_s)
        self.assertEqual(usage.reasons, ("system_busy_cpu_time_unavailable",))

    def test_nonmonotonic_cpu_time_is_not_clamped(self):
        usage = self.observe(snapshot(workload=10, busy=100), snapshot(workload=9, busy=105))
        self.assertEqual(usage.status, WorkloadUsageStatus.CPU_TIME_NONMONOTONIC)
        self.assertIsNone(usage.workload_cpu_s)
        self.assertEqual(usage.system_busy_cpu_s, 5)

    def test_unavailable_process_state_is_separate_from_cpu_deltas(self):
        usage = self.observe(snapshot(), snapshot(workload=12, busy=103, alive=None))
        self.assertEqual(usage.status, WorkloadUsageStatus.PROCESS_STATE_UNAVAILABLE)
        self.assertEqual(usage.workload_cpu_s, 2)
        self.assertEqual(usage.reasons, ("process_state_unavailable_at_finish",))

    def test_disappeared_process_invalidates_tree_attribution(self):
        before = ProcessTreeSnapshot(
            "root:42", 10, 100, True, "tree-v2", ("42:1.0", "43:2.0"),
        )
        after = ProcessTreeSnapshot(
            "root:42", 12, 105, True, "tree-v2", ("42:1.0",),
        )
        usage = self.observe(before, after)
        self.assertEqual(usage.status, WorkloadUsageStatus.PROCESS_TREE_INCOMPLETE)
        self.assertIsNone(usage.workload_cpu_s)
        self.assertIn("processes_disappeared_between_snapshots", usage.reasons)


if __name__ == "__main__":
    unittest.main()
