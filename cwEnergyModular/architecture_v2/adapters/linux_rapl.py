"""Linux powercap RAPL adapter for architecture v2."""
from __future__ import annotations

from time import monotonic
from typing import Callable

from ..domain import EnergyReading
from ..ports import EnergySource
from .windows_emi import EnergySourceUnavailable


class LinuxRAPLEnergySource(EnergySource):
    """Wrap the repository RAPLBackend as a cumulative package counter.

    The legacy backend's read_cumulative_energy_j() returns J and handles
    powercap counter wraps. The adapter does not infer a raw uJ value from the
    aggregate J result. Identity is built from the backend's discovered zone
    diagnostics and is required before readings are accepted.
    """

    method = "rapl"
    domain = "cpu_package"

    def __init__(self, backend: object, *, clock: Callable[[], float] = monotonic):
        self._backend = backend
        self._clock = clock

    @property
    def available(self) -> bool:
        return bool(getattr(self._backend, "available", False))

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
        )

    def close(self) -> None:
        close = getattr(self._backend, "close", None)
        if callable(close):
            close()
