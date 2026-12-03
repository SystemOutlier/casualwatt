"""Secondary GPU/system energy adapters (Fase E.2, ADR-016).

Three duck-typed adapters for secondary providers:

- ``AmdgpuHwmonEnergySource``: AMDGPU hwmon exposes **instantaneous power** in
  microwatts (``power1_input``), not a cumulative counter. The adapter integrates
  sampled power over time (trapezoidal) and declares ``amdgpu-power-integral``
  — an integral is never presented as a hardware counter (AGENTS.md).
- ``AmdAdlEnergySource``: AMD Display Library (ADL/ADLX) on Windows, board-level.
- ``NvidiaDcgmEnergySource``: NVIDIA DCGM for clusters, board-level (mJ like NVML).

Board-level, never per-process; domains stay distinct (no double counting).
"""
from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic
from typing import Callable

from ..capability import CapabilityDescriptor
from ..domain import EnergyReading
from ..ports import EnergySource
from .errors import EnergySourceUnavailable


class AmdgpuHwmonEnergySource(EnergySource):
    """Integrate AMDGPU hwmon sampled power (µW) into cumulative energy (J).

    hwmon has no cumulative counter: the adapter accumulates the trapezoidal
    integral of sampled power between successive reads. Declared as an integral,
    not a counter. On an APU the SoC power may include CPU+GPU: the boundary is
    declared, never summed with the CPU package.
    """

    method = "amdgpu-power-integral"
    domain = "gpu_board"

    def __init__(self, backend: object, *, clock: Callable[[], float] = monotonic,
                 wall_clock: Callable[[], str] | None = None):
        self._backend = backend
        self._clock = clock
        self._wall_clock = wall_clock or _utc_now
        self._energy_j = 0.0
        self._last_power_w: float | None = None
        self._last_t: float | None = None

    @property
    def available(self) -> bool:
        return bool(getattr(self._backend, "available", False))

    def capabilities(self) -> CapabilityDescriptor:
        return CapabilityDescriptor(
            method=self.method, domain=self.domain, available=self.available,
            unit="uW",
            provenance=f"{self.method}; counter_id={self.counter_id}",
            limits=(
                "power integral (not a hardware counter)",
                "board/SoC-level; on APU SoC power may include CPU+GPU",
                "requires sampling; gaps reduce coverage",
            ),
            reason=None if self.available else (getattr(self._backend, "error", None) or "hwmon unavailable"),
        )

    @property
    def counter_id(self) -> str:
        index = getattr(self._backend, "index", None)
        path = getattr(self._backend, "hwmon_path", None) or getattr(self._backend, "path", None)
        return "|".join((self.method, f"index={index}", str(path or "unknown")))

    def _read_power_w(self) -> float | None:
        raw = getattr(self._backend, "read_power_uw", None)
        if callable(raw):
            value = raw()
            return None if value is None else float(value) / 1e6
        # Fallback: a backend exposing ``read()`` returning (power_w, _).
        read = getattr(self._backend, "read", None)
        if callable(read):
            value, _ = read()
            return None if value is None else float(value)
        return None

    def read(self) -> EnergyReading:
        if not self.available:
            raise EnergySourceUnavailable(
                f"{self.method} unavailable: {getattr(self._backend, 'error', None) or 'no hwmon'}")
        power_w = self._read_power_w()
        now = self._clock()
        if power_w is None:
            raise EnergySourceUnavailable(f"{self.method}: power sample unavailable")
        if self._last_t is not None and self._last_power_w is not None:
            dt = now - self._last_t
            if dt > 0:
                self._energy_j += (self._last_power_w + power_w) / 2.0 * dt
        self._last_power_w, self._last_t = power_w, now
        return EnergyReading(
            value_j=self._energy_j, monotonic_s=now, method=self.method,
            domain=self.domain, counter_id=self.counter_id, uncertainty_j=None,
            raw_value=power_w * 1e6, raw_unit="uW",
            backend_version=f"{self.method}/2", wall_time_utc=self._wall_clock(),
        )


class AmdAdlEnergySource(EnergySource):
    """AMD ADL/ADLX board energy on Windows (cumulative counter when available)."""

    method = "adl-energy"
    domain = "gpu_board"

    def __init__(self, backend: object, *, clock: Callable[[], float] = monotonic,
                 wall_clock: Callable[[], str] | None = None):
        self._backend = backend
        self._clock = clock
        self._wall_clock = wall_clock or _utc_now

    @property
    def available(self) -> bool:
        return bool(getattr(self._backend, "available", False))

    def capabilities(self) -> CapabilityDescriptor:
        return CapabilityDescriptor(
            method=self.method, domain=self.domain, available=self.available,
            unit="mJ",
            provenance=f"{self.method}; counter_id={self.counter_id}",
            limits=("board-level, not per-process", "cumulative counter when supported"),
            reason=None if self.available else (getattr(self._backend, "error", None) or "ADL unavailable"),
        )

    @property
    def counter_id(self) -> str:
        index = getattr(self._backend, "index", None)
        name = getattr(self._backend, "name", None)
        return "|".join((self.method, f"index={index}", str(name or "unknown")))

    def read(self) -> EnergyReading:
        if not self.available:
            raise EnergySourceUnavailable(
                f"{self.method} unavailable: {getattr(self._backend, 'error', None) or 'no ADL'}")
        value = getattr(self._backend, "read_energy_mj", lambda: None)()
        if value is None:
            raise EnergySourceUnavailable(f"{self.method}: counter read returned no value")
        return EnergyReading(
            value_j=float(value) * 1e-3, monotonic_s=self._clock(), method=self.method,
            domain=self.domain, counter_id=self.counter_id, uncertainty_j=None,
            raw_value=float(value), raw_unit="mJ",
            backend_version=f"{self.method}/2", wall_time_utc=self._wall_clock(),
        )


class NvidiaDcgmEnergySource(EnergySource):
    """NVIDIA DCGM board energy (cumulative counter in mJ, like NVML)."""

    method = "dcgm-energy"
    domain = "gpu_board"

    def __init__(self, backend: object, *, clock: Callable[[], float] = monotonic,
                 wall_clock: Callable[[], str] | None = None):
        self._backend = backend
        self._clock = clock
        self._wall_clock = wall_clock or _utc_now

    @property
    def available(self) -> bool:
        return bool(getattr(self._backend, "available", False))

    def capabilities(self) -> CapabilityDescriptor:
        return CapabilityDescriptor(
            method=self.method, domain=self.domain, available=self.available,
            unit="mJ",
            provenance=f"{self.method}; counter_id={self.counter_id}",
            limits=("board-level, not per-process", "cluster-oriented; DCGM daemon required"),
            reason=None if self.available else (getattr(self._backend, "error", None) or "DCGM unavailable"),
        )

    @property
    def counter_id(self) -> str:
        index = getattr(self._backend, "index", None)
        name = getattr(self._backend, "name", None)
        return "|".join((self.method, f"index={index}", str(name or "unknown")))

    def read(self) -> EnergyReading:
        if not self.available:
            raise EnergySourceUnavailable(
                f"{self.method} unavailable: {getattr(self._backend, 'error', None) or 'no DCGM'}")
        value = getattr(self._backend, "read_energy_mj", lambda: None)()
        if value is None:
            raise EnergySourceUnavailable(f"{self.method}: counter read returned no value")
        return EnergyReading(
            value_j=float(value) * 1e-3, monotonic_s=self._clock(), method=self.method,
            domain=self.domain, counter_id=self.counter_id, uncertainty_j=None,
            raw_value=float(value), raw_unit="mJ",
            backend_version=f"{self.method}/2", wall_time_utc=self._wall_clock(),
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")