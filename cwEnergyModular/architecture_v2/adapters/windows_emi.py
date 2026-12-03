"""Windows EMI package-counter adapter for CasualWatt architecture v2.

No driver is imported or instantiated at module import time. Inject a configured
EMICounterBackend (or a test double).
"""
from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic
from typing import Callable

from ..capability import CapabilityDescriptor
from ..domain import EnergyReading
from ..ports import EnergySource
from .errors import EnergySourceUnavailable


class WindowsEMIEnergySource(EnergySource):
    """Adapt the EMI backend into the v2 cumulative-counter port.

    One read_domains() call keeps the cumulative J value and raw pWh count
    atomic. Python monotonic time records acquisition; the driver's 100-ns
    timestamp is not mapped because clock-epoch equivalence is unproven.
    """

    method = "emi-counter"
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
        """Declare what this provider measures (never assumed by OS name)."""
        channel = getattr(self._backend, "pkg_channel", None)
        unit = getattr(channel, "unit", None) if channel is not None else None
        return CapabilityDescriptor(
            method=self.method,
            domain=self.domain,
            available=self.available,
            unit=str(unit) if unit is not None else "pWh",
            provenance=f"emi-reader/2; counter_id={self.counter_id}",
            limits=(
                "cumulative counter; delta between two reads",
                "driver timestamp is 100-ns units (not mapped to wall clock)",
                "package-level, not per-process",
            ),
            reason=None if self.available else (getattr(self._backend, "last_error", None) or "backend unavailable"),
        )

    @property
    def counter_id(self) -> str:
        channel = getattr(self._backend, "pkg_channel", None)
        metadata = getattr(self._backend, "metadata", None)
        device = getattr(self._backend, "device_path", None)
        if channel is None or metadata is None or not device:
            return "emi:identity-unavailable"
        return "|".join((
            "emi-v2", str(device), str(metadata.hardware_oem),
            str(metadata.hardware_model), str(channel.name), str(channel.unit),
        ))

    def read(self) -> EnergyReading:
        if not self.available:
            reason = getattr(self._backend, "last_error", None) or "backend unavailable"
            raise EnergySourceUnavailable(f"Windows EMI source unavailable: {reason}")

        domains = self._backend.read_domains()
        if domains is None or "pkg" not in domains:
            reason = getattr(self._backend, "last_error", None) or "PKG domain absent"
            raise EnergySourceUnavailable(f"Windows EMI PKG read failed: {reason}")

        cumulative_j, _driver_timestamp_100ns, raw_pwh = domains["pkg"]
        timestamp = self._clock()
        return EnergyReading(
            value_j=cumulative_j, monotonic_s=timestamp,
            method=self.method, domain=self.domain, counter_id=self.counter_id,
            uncertainty_j=None, raw_value=raw_pwh, raw_unit="pWh",
            backend_version="emi-reader/2", wall_time_utc=self._wall_clock(),
        )

    def close(self) -> None:
        close = getattr(self._backend, "close", None)
        if callable(close):
            close()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
