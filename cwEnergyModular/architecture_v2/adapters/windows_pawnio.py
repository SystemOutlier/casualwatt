"""Windows PawnIO MSR package-counter adapter for architecture v2.

Wraps the legacy ``PawnIOMSRBackend`` as a cumulative package counter. PawnIO is
a **declared fallback** of EMI (same MSR register ``0x611``), never a second
channel to sum with EMI, and never a validation of EMI. Requires an elevated
process (UAC-filtered tokens yield ``access_denied``).
"""
from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic
from typing import Callable

from ..capability import CapabilityDescriptor
from ..domain import EnergyReading
from ..ports import EnergySource
from .errors import EnergySourceUnavailable


class WindowsPawnIOEnergySource(EnergySource):
    """Adapt the PawnIO MSR backend into the v2 cumulative-counter port.

    The legacy backend's ``read_cumulative_energy_j()`` returns J and handles
    unit derivation from the MSR energy-unit register. No MSR writes are used.
    """

    method = "pawnio-counter"
    domain = "cpu_package"

    def __init__(self, backend: object, *, clock: Callable[[], float] = monotonic,
                 wall_clock: Callable[[], str] | None = None):
        self._backend = backend
        self._clock = clock
        self._wall_clock = wall_clock or _utc_now

    @property
    def available(self) -> bool:
        return bool(getattr(self._backend, "available", False))

    def capabilities(self) -> CapabilityDescriptor:
        """Declare this is a fallback channel, not an independent sensor."""
        return CapabilityDescriptor(
            method=self.method,
            domain=self.domain,
            available=self.available,
            unit="J",
            provenance=f"pawnio-msr/2; counter_id={self.counter_id}",
            limits=(
                "declared fallback of EMI (same MSR 0x611), not a second channel",
                "requires an elevated process; access_denied otherwise",
                "package-level, not per-process",
            ),
            reason=None if self.available else (getattr(self._backend, "last_error", None) or "backend unavailable"),
        )

    @property
    def counter_id(self) -> str:
        cpu = getattr(self._backend, "cpu_family", None) or getattr(self._backend, "vendor", None)
        base = getattr(self._backend, "device_path", None) or getattr(self._backend, "driver_path", None)
        if base is None:
            return "pawnio:identity-unavailable"
        return "|".join(("pawnio-v2", str(base), str(cpu or "unknown"), "MSR_PKG_ENERGY_STATUS"))

    def read(self) -> EnergyReading:
        if not self.available:
            reason = getattr(self._backend, "last_error", None) or "backend unavailable"
            raise EnergySourceUnavailable(f"Windows PawnIO source unavailable: {reason}")
        cumulative_j = self._backend.read_cumulative_energy_j()
        if cumulative_j is None:
            reason = getattr(self._backend, "last_error", None) or "counter read failed"
            raise EnergySourceUnavailable(f"Windows PawnIO counter read failed: {reason}")
        return EnergyReading(
            value_j=cumulative_j,
            monotonic_s=self._clock(),
            method=self.method,
            domain=self.domain,
            counter_id=self.counter_id,
            uncertainty_j=None,
            raw_value=None,
            raw_unit=None,
            backend_version="pawnio-msr/2",
            wall_time_utc=self._wall_clock(),
        )

    def close(self) -> None:
        close = getattr(self._backend, "close", None)
        if callable(close):
            close()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")