"""Linux powercap RAPL adapter for architecture v2."""
from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic
from typing import Callable

from ..capability import CapabilityDescriptor
from ..domain import EnergyReading
from ..ports import EnergySource
from .errors import EnergySourceUnavailable


class LinuxRAPLEnergySource(EnergySource):
    """Wrap the repository RAPLBackend as a cumulative package counter.

    The legacy backend's read_cumulative_energy_j() returns J and handles
    powercap counter wraps. The adapter does not infer a raw uJ value from the
    aggregate J result. Identity is built from the backend's discovered zone
    diagnostics and is required before readings are accepted.
    """

    method = "rapl"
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
        """Declare what this provider measures (zones discovered by backend)."""
        return CapabilityDescriptor(
            method=self.method,
            domain=self.domain,
            available=self.available,
            unit="uJ",
            provenance=f"rapl-powercap/2; counter_id={self.counter_id}",
            limits=(
                "cumulative counter in microjoules; wrap only if documented",
                "package/zone-level, not per-process",
                "~1 ms update rate; no per-read timestamp",
            ),
            reason=None if self.available else ("; ".join(getattr(self._backend, "notes", [])[-3:]) or "backend unavailable"),
        )

    @property
    def counter_id(self) -> str:
        diagnose = getattr(self._backend, "diagnose", None)
        if not callable(diagnose):
            return "rapl:identity-unavailable"
        try:
            diagnostic = diagnose()
            zones = diagnostic.get("zones")
            root = diagnostic.get("path")
            if not zones or not root:
                return "rapl:identity-unavailable"
            zone_keys = sorted(
                f"{zone.get('name')}@{zone.get('path')}#max={zone.get('max_energy_uj')}"
                for zone in zones
            )
            return "rapl-powercap-v2|" + str(root) + "|" + "|".join(zone_keys)
        except (AttributeError, TypeError, ValueError):
            return "rapl:identity-unavailable"

    def read(self) -> EnergyReading:
        if not self.available:
            reason = "; ".join(getattr(self._backend, "notes", [])[-3:]) or "backend unavailable"
            raise EnergySourceUnavailable(f"Linux RAPL source unavailable: {reason}")
        identity = self.counter_id
        if identity == "rapl:identity-unavailable":
            raise EnergySourceUnavailable(
                "Linux RAPL identity unavailable; cannot safely qualify counter continuity"
            )
        cumulative_j = self._backend.read_cumulative_energy_j()
        if cumulative_j is None:
            reason = "; ".join(getattr(self._backend, "notes", [])[-3:]) or "counter read failed"
            raise EnergySourceUnavailable(f"Linux RAPL counter read failed: {reason}")
        return EnergyReading(
            value_j=cumulative_j,
            monotonic_s=self._clock(),
            method=self.method,
            domain=self.domain,
            counter_id=identity,
            uncertainty_j=None,
            raw_value=None,
            raw_unit=None,
            backend_version="rapl-powercap/2",
            wall_time_utc=self._wall_clock(),
        )

    def close(self) -> None:
        close = getattr(self._backend, "close", None)
        if callable(close):
            close()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
