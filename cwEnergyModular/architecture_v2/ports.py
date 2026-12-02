"""Ports implemented by platform, runtime and storage adapters."""
from typing import Protocol
from .domain import BaselineSnapshot, EnergyReading, WorkloadUsage

class Clock(Protocol):
    """Monotonic time and waiting supplied to time-bounded acquisition code."""
    def monotonic(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...

class EnergySource(Protocol):
    """Cumulative energy counter for one explicit, non-overlapping domain."""
    def read(self) -> EnergyReading: ...

class BaselineProvider(Protocol):
    """Only return the session-specific baseline candidate requested."""
    def current(self, *, session_id: str, method: str, domain: str) -> BaselineSnapshot | None: ...

class WorkloadObserver(Protocol):
    """Captures before/after process-tree state; it never owns or kills processes."""
    def begin(self, workload_id: str) -> object: ...
    def finish(self, observation: object) -> WorkloadUsage: ...
