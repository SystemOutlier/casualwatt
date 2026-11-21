# -*- coding: utf-8 -*-
"""Fake GPU monitor implementing GpuMonitorProtocol deterministically."""
from __future__ import annotations

from typing import Optional, List, Tuple

from core.contracts.gpu_monitor import GpuMonitorProtocol


class FakeGpuMonitor:
    """Fake deterministico per GpuMonitorProtocol, usato nei test DI.

    Lo stato e' controllato dal test: il fake non accede a NVML/AMD SMI,
    non dipende dall'orologio e non avvia thread. Tutti i metodi registrano
    la chiamata in ``call_log`` per verificare la delega.
    """

    def __init__(
        self,
        available: bool = True,
        energy_counter: bool = True,
        backend: str = "nvml",
        index: Optional[int] = 0,
        device_selection: str = "argomento",
        name: str = "Fake GPU",
        error: Optional[str] = None,
        power_w: float = 50.0,
        util_pct: float = 25.0,
        energy_mj: float = 1000.0,
        energy_ts: Optional[int] = 1_000_000_000,
        uuid: Optional[str] = "GPU-FAKE-UUID",
        amd_uuid: Optional[str] = None,
        bdf: Optional[str] = "0000:01:00.0",
    ) -> None:
        self._available = available
        self._energy_counter = energy_counter
        self._backend = backend
        self._index = index
        self._device_selection = device_selection
        self._name = name
        self._error = error
        self._power_w = power_w
        self._util_pct = util_pct
        self._energy_mj = energy_mj
        self._energy_ts = energy_ts
        self._uuid = uuid
        self._amd_uuid = amd_uuid
        self._bdf = bdf
        self.call_log: List[str] = []
        self.should_raise_on: Optional[str] = None

    def _maybe_raise(self, method_name: str) -> None:
        if self.should_raise_on == method_name:
            self.call_log.append(method_name)
            raise RuntimeError(f"Fake {method_name} raised intentionally")

    @property
    def available(self) -> bool:
        self.call_log.append("available")
        return self._available

    @property
    def energy_counter(self) -> bool:
        self.call_log.append("energy_counter")
        return self._energy_counter

    @property
    def backend(self) -> str:
        self.call_log.append("backend")
        return self._backend

    @property
    def index(self) -> Optional[int]:
        self.call_log.append("index")
        return self._index

    @property
    def device_selection(self) -> Optional[object]:
        self.call_log.append("device_selection")
        return self._device_selection

    @property
    def name(self) -> Optional[str]:
        self.call_log.append("name")
        return self._name

    @property
    def error(self) -> Optional[str]:
        self.call_log.append("error")
        return self._error

    def read(self) -> Tuple[Optional[float], Optional[float]]:
        self._maybe_raise("read")
        self.call_log.append("read")
        if not self._available:
            return (None, None)
        return (self._power_w, self._util_pct)

    def read_energy(self) -> Tuple[Optional[float], Optional[float]]:
        self._maybe_raise("read_energy")
        self.call_log.append("read_energy")
        if not self._available:
            return (None, None)
        return (self._energy_mj, self._energy_ts)

    def shutdown(self) -> None:
        self._maybe_raise("shutdown")
        self.call_log.append("shutdown")

    def get_uuid(self) -> Optional[str]:
        self._maybe_raise("get_uuid")
        self.call_log.append("get_uuid")
        return self._uuid

    def get_amd_uuid(self) -> Optional[str]:
        self._maybe_raise("get_amd_uuid")
        self.call_log.append("get_amd_uuid")
        return self._amd_uuid

    def get_bdf(self) -> Optional[str]:
        self._maybe_raise("get_bdf")
        self.call_log.append("get_bdf")
        return self._bdf