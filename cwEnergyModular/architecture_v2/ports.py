"""Ports implemented by platform, runtime and storage adapters."""
from typing import Protocol
from .domain import BaselineSnapshot, EnergyReading, WorkloadUsage

class EnergySource(Protocol):
    """Cumulative energy counter for one explicit, non-overlapping domain."""
    def read(self) -> EnergyReading: ...

class BaselineProvider(Protocol):
    """Only return the session-specific baseline candidate requested."""
    def current(self, *, session_id: str, method: str, domain: str) -> BaselineSnapshot | None: ...

class WorkloadObserver(Protocol):
    """Observes workload resources; does not own or terminate the workload."""
    def observe(self, workload_id: str) -> WorkloadUsage: ...
