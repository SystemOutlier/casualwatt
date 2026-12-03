"""GPU board-level energy adapters (NVML and AMD SMI) for architecture v2.

Wraps the legacy ``_GPUMonitor`` backend (duck-typed) into the v2 cumulative
counter port. Board-level energy, **never per-process**: process-level attribution
is a separate model, not a counter. NVML energy is in microjoules (mJ here means
10^-3 J as returned by ``nvmlDeviceGetTotalEnergyConsumption`` in mJ); AMD SMI
energy is in microjoules (10^-6 J). Conversion is explicit and unit-declared.

No double counting: a GPU board domain is distinct from the CPU package. On an
APU the SoC power may already include CPU+GPU; that case must be declared, not
summed.
"""
from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic
from typing import Callable

from ..capability import CapabilityDescriptor
from ..domain import EnergyReading
from ..ports import EnergySource
from .errors import EnergySourceUnavailable


class _GpuBoardEnergySource(EnergySource):
    """Shared adapter for a legacy GPU monitor exposing ``read_energy()``.

    The wrapped backend returns ``(energy_value, _)`` in the vendor unit. The
    adapter converts to joules using ``_j_per_unit`` and declares ``gpu_board``.
    """

    method = "gpu-energy"
    _j_per_unit = 1.0
    _native_unit = "unknown"

    def __init__(self, backend: object, *, clock: Callable[[], float] = monotonic,
                 wall_clock: Callable[[], str] | None = None):
        self._backend = backend
        self._clock = clock
        self._wall_clock = wall_clock or _utc_now

    @property
    def available(self) -> bool:
        return bool(getattr(self._backend, "available", False)
                    and getattr(self._backend, "energy_counter", False))

    def capabilities(self) -> CapabilityDescriptor:
        return CapabilityDescriptor(
            method=self.method,
            domain=self.domain,
            available=self.available,
            unit=self._native_unit,
            provenance=f"{self.method}; counter_id={self.counter_id}",
            limits=(
                "board-level energy, not per-process",
                "cumulative counter; delta between two reads",
                "sampling coverage may be partial (vendor-dependent)",
            ),
            reason=None if self.available else (
                getattr(self._backend, "energy_counter_reason", None)
                or getattr(self._backend, "error", None)
                or "energy counter unavailable"),
        )

    @property
    def counter_id(self) -> str:
        index = getattr(self._backend, "index", None)
        name = getattr(self._backend, "name", None)
        uuid = getattr(self._backend, "_uuid", None) or getattr(self._backend, "uuid", None)
        if index is None:
            return f"{self.method}:identity-unavailable"
        return "|".join((self.method, f"index={index}", str(name or "unknown"), str(uuid or "no-uuid")))

    def read(self) -> EnergyReading:
        if not self.available:
            reason = (getattr(self._backend, "energy_counter_reason", None)
                      or getattr(self._backend, "error", None)
                      or "energy counter unavailable")
            raise EnergySourceUnavailable(f"{self.method} source unavailable: {reason}")
        value, _ = self._backend.read_energy()
        if value is None:
            raise EnergySourceUnavailable(f"{self.method} counter read returned no value")
        return EnergyReading(
            value_j=float(value) * self._j_per_unit,
            monotonic_s=self._clock(),
            method=self.method,
            domain=self.domain,
            counter_id=self.counter_id,
            uncertainty_j=None,
            raw_value=float(value),
            raw_unit=self._native_unit,
            backend_version=f"{self.method}/2",
            wall_time_utc=self._wall_clock(),
        )

    def close(self) -> None:
        shutdown = getattr(self._backend, "shutdown", None)
        if callable(shutdown):
            shutdown()
            return
        close = getattr(self._backend, "close", None)
        if callable(close):
            close()


class NvidiaNVMLEnergySource(_GpuBoardEnergySource):
    """NVML board energy: ``nvmlDeviceGetTotalEnergyConsumption`` in mJ (1e-3 J)."""
    method = "nvml-energy"
    domain = "gpu_board"
    _j_per_unit = 1e-3
    _native_unit = "mJ"


class AmdSmiEnergySource(_GpuBoardEnergySource):
    """AMD SMI board energy: ``rsmi_dev_energy_count_get`` in microjoules (1e-6 J)."""
    method = "amdsmi-energy"
    domain = "gpu_board"
    _j_per_unit = 1e-6
    _native_unit = "uJ"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")