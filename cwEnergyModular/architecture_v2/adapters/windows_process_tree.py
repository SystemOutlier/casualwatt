"""Windows process-tree CPU observer using CasualWatt's tested tree rules.

The caller supplies the PID associated with a workload ID. The adapter only
observes it and never creates, terminates, or signals workload processes.
"""
from __future__ import annotations

from typing import Callable

from ...energy.process_tree import (
    ProcInfo,
    WorkerProc,
    build_process_tree,
    read_process_table,
    read_worker_cpu_times,
)
from ..observation import ProcessTreeSnapshot, ProcessTreeUsageObserver


def _read_system_busy_cpu_s() -> float | None:
    """Return cumulative busy CPU seconds across logical processors on Windows."""
    try:
        import psutil

        counters = psutil.cpu_times(percpu=True)
    except (ImportError, OSError):
        return None
    if not counters:
        return None
    total = 0.0
    for counter in counters:
        values = counter._asdict() if hasattr(counter, "_asdict") else vars(counter)
        fields = [values[name] for name in ("user", "system", "interrupt", "dpc")
                  if name in values]
        if not fields:
            return None
        total += sum(float(value) for value in fields)
    return total


class WindowsProcessTreeUsageObserver(ProcessTreeUsageObserver):
    """Observe root + descendants, keyed by ``(pid, create_time)``.

    ``root_pid`` must resolve the root process for a workload at each edge.
    Processes born during the interval and still present at the final snapshot
    contribute their cumulative CPU time. A process that disappears between
    the two edge snapshots makes the tree incomplete and blocks attribution.
    A process born and terminated wholly between snapshots cannot be observed;
    the observer declares this edge-sampling limitation.
    """

    provenance = "psutil-process-tree-v2"

    def __init__(
        self,
        *,
        root_pid: Callable[[str], int | None],
        process_table: Callable[[], list[ProcInfo]] = read_process_table,
        process_times: Callable[[list[WorkerProc]], dict[WorkerProc, float]] = read_worker_cpu_times,
        system_busy_cpu_s: Callable[[], float | None] = _read_system_busy_cpu_s,
    ):
        self._root_pid = root_pid
        self._process_table = process_table
        self._process_times = process_times
        self._system_busy = system_busy_cpu_s
        super().__init__(self._snapshot)

    def _snapshot(self, workload_id: str) -> ProcessTreeSnapshot:
        root_pid = self._root_pid(workload_id)
        busy_s = self._system_busy()
        if root_pid is None:
            return ProcessTreeSnapshot(
                None, None, busy_s, None, self.provenance,
            )

        rows = self._process_table()
        root_row = next((row for row in rows if row.pid == root_pid), None)
        if root_row is None:
            return ProcessTreeSnapshot(
                None, None, busy_s, False, self.provenance,
            )

        root = WorkerProc(root_row.pid, root_row.create_time, root_row.name)
        tree = build_process_tree(rows, root)
        times = self._process_times(tree)
        total_cpu_s = sum(times.values()) if len(times) == len(tree) else None
        identities = tuple(
            f"{item.pid}:{item.create_time:.6f}" for item in tree
        )
        return ProcessTreeSnapshot(
            identity=f"{root.pid}:{root.create_time:.6f}",
            workload_cpu_s=total_cpu_s,
            system_busy_cpu_s=busy_s,
            process_alive=True,
            provenance=self.provenance,
            process_identities=identities,
        )
