"""Process-level attribution (Fase D), extracted from the measurement service.

Allocates incremental energy to a workload by CPU busy-time share. This is an
**allocation model**, never a direct process energy measurement. The function is
pure: no hardware, no OS, no session singleton.
"""
from __future__ import annotations

from .domain import (
    Attribution,
    EnergyKind,
    EnergyQuantity,
    WorkloadUsage,
    WorkloadUsageStatus,
)

__all__ = ["allocate_by_cpu_busy_time"]

# Workload-usage states that block attribution (identity/provenance/CPU issues).
_BLOCKING_STATES = frozenset({
    WorkloadUsageStatus.IDENTITY_UNAVAILABLE,
    WorkloadUsageStatus.IDENTITY_CHANGED,
    WorkloadUsageStatus.PROVENANCE_CHANGED,
    WorkloadUsageStatus.PROCESS_TREE_INCOMPLETE,
    WorkloadUsageStatus.CPU_TIME_UNAVAILABLE,
    WorkloadUsageStatus.CPU_TIME_NONMONOTONIC,
})


def allocate_by_cpu_busy_time(
    incremental: EnergyQuantity | None,
    usage: WorkloadUsage | None,
    reasons: list[str] | None = None,
) -> Attribution | None:
    """Allocate incremental energy by ``workload_cpu_s / system_busy_cpu_s``.

    Args:
        incremental: Derived incremental energy (``E_gross - E_baseline``).
        usage: Process-tree observation (workload + system busy CPU seconds).
        reasons: Optional mutable list to append the reason when ``None``.

    Returns:
        An ``Attribution`` (kind=attributed, method
        ``cpu_busy_time_proportional_allocation``) when the allocation is valid;
        otherwise ``None`` and the reason is appended to ``reasons``.

    Notes:
        The allocation is an explicit proxy, not a direct measurement. It is not
        computed when incremental energy is missing, when the observation is in a
        blocking state, or when the denominator is missing/zero/overshot.
    """
    reasons = reasons if reasons is not None else []
    if incremental is None:
        reasons.append("attribution_requires_incremental_energy")
        return None
    if usage is None:
        reasons.append("workload_usage_unavailable")
        return None
    if usage.status in _BLOCKING_STATES:
        reasons.append(f"workload_usage_{usage.status.value}")
        return None
    w, busy = usage.workload_cpu_s, usage.system_busy_cpu_s
    if w is None or busy is None or busy <= 0:
        reasons.append("cpu_time_share_unavailable_or_zero_denominator")
        return None
    if w > busy:
        reasons.append("workload_cpu_time_exceeds_system_busy_cpu_time")
        return None
    share = w / busy
    allocated = EnergyQuantity(
        incremental.joules * share,
        EnergyKind.ATTRIBUTED,
        "cpu_busy_time_proportional_allocation",
        incremental.domain,
        None,
        ("incremental_energy", "workload_cpu_s", "system_busy_cpu_s"),
        ("allocation proxy, not direct process-level energy measurement",
         "model uncertainty not quantified"),
    )
    return Attribution(
        allocated, share, "workload_cpu_s/system_busy_cpu_s",
        "Assumes energy share is proportional to CPU busy-time share.",
    )