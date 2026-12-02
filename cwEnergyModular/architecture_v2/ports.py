"""Ports implemented by platform, runtime and storage adapters."""
from __future__ import annotations
from typing import Protocol
from .domain import BaselineSnapshot, EnergyReading, WorkloadUsage


class EnergySource(Protocol):
    """Cumulative energy counter for one explicit, non-overlapping domain."""
    def read(self) -> EnergyReading: ...


class BaselineProvider(Protocol):
    """Returns a baseline eligible for this source method and energy domain."""
    def current(self, *, method: str, domain: str) -> BaselineSnapshot | None: ...


class WorkloadObserver(Protocol):
    """Observes workload resources; it does not own or terminate the workload."""
    def observe(self, workload_id: str) -> WorkloadUsage: ...
