"""Deterministic Windows process-tree adapter tests using injected snapshots."""
import unittest
import sys

from cwEnergyModular.architecture_v2.adapters.windows_process_tree import (
    WindowsProcessTreeUsageObserver,
)
from cwEnergyModular.architecture_v2.domain import WorkloadUsageStatus
from cwEnergyModular.energy.process_tree import (
    ProcInfo, WorkerProc, build_process_tree, build_worker_tree,
)
from cwEnergyModular.energy.worker_tree import (
    build_process_tree as legacy_build_process_tree,
    build_worker_tree as legacy_build_worker_tree,
)


def tree(root=True, child=True):
    rows = []
    if root:
        rows.append(ProcInfo(10, 1, "ollama.exe", 100.0))
    if child:
        rows.append(ProcInfo(11, 10, "llama-server.exe", 101.0))
    return rows


class WindowsProcessTreeObserverTests(unittest.TestCase):
    def test_existing_tree_algorithm_is_shared_and_excludes_same_name_roots(self):
        rows = [
            ProcInfo(10, 1, "ollama.exe", 100.0),
            ProcInfo(11, 10, "llama-server.exe", 101.0),
            ProcInfo(20, 1, "ollama.exe", 200.0),
            ProcInfo(21, 20, "llama-server.exe", 201.0),
        ]
        selected = build_process_tree(rows, WorkerProc(10, 100.0, "ollama.exe"))
        self.assertEqual([item.pid for item in selected], [10, 11])
        self.assertIs(legacy_build_process_tree, build_process_tree)
        self.assertIs(legacy_build_worker_tree, build_worker_tree)
        self.assertNotIn("cwEnergyModular.energy.energy_session", sys.modules)

    def observer(self, tables, cpu_readings, busy=(100.0, 109.0)):
        table_iter = iter(tables)
        cpu_iter = iter(cpu_readings)
        busy_iter = iter(busy)

        def process_times(processes):
            expected = {WorkerProc(10, 100.0, "ollama.exe")}
            if any(item.pid == 11 for item in processes):
                expected.add(WorkerProc(11, 101.0, "llama-server.exe"))
            values = next(cpu_iter)
            return {process: values[process.pid] for process in expected if process in processes}

        return WindowsProcessTreeUsageObserver(
            root_pid=lambda workload_id: 10,
            process_table=lambda: next(table_iter),
            process_times=process_times,
            system_busy_cpu_s=lambda: next(busy_iter),
        )

    def test_uses_existing_pid_creation_identity_and_descendant_rules(self):
        observer = self.observer(
            [tree(), tree()],
            [{10: 5.0, 11: 2.0}, {10: 7.0, 11: 5.0}],
        )
        observation = observer.begin("workload-1")
        usage = observer.finish(observation)
        self.assertEqual(usage.status, WorkloadUsageStatus.OBSERVED)
        self.assertEqual(usage.workload_cpu_s, 5.0)
        self.assertEqual(usage.system_busy_cpu_s, 9.0)
        self.assertEqual(usage.process_identity, "10:100.000000")
        self.assertEqual(usage.provenance, "psutil-process-tree-v2")

    def test_disappeared_worker_keeps_partial_delta_but_blocks_attribution(self):
        observer = self.observer(
            [tree(), tree(child=False)],
            [{10: 5.0, 11: 2.0}, {10: 7.0}],
        )
        usage = observer.finish(observer.begin("workload-1"))
        self.assertEqual(usage.status, WorkloadUsageStatus.PROCESS_TREE_INCOMPLETE)
        self.assertIsNone(usage.workload_cpu_s)
        self.assertIn("processes_disappeared_between_snapshots", usage.reasons)

    def test_root_pid_unavailable_is_not_interpreted_as_zero(self):
        observer = WindowsProcessTreeUsageObserver(
            root_pid=lambda workload_id: None,
            process_table=lambda: [], process_times=lambda processes: {},
            system_busy_cpu_s=lambda: 1.0,
        )
        usage = observer.finish(observer.begin("workload-1"))
        self.assertEqual(usage.status, WorkloadUsageStatus.IDENTITY_UNAVAILABLE)
        self.assertIsNone(usage.workload_cpu_s)


if __name__ == "__main__":
    unittest.main()
