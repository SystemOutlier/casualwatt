# -*- coding: utf-8 -*-
"""Fake GPU monitor implementing GpuMonitorProtocol deterministically."""
from __future__ import annotations

from typing import Optional, List, Tuple, Dict, Any

from core.contracts.gpu_monitor import GpuMonitorProtocol


class FakeGpuMonitor:
    """Fake deterministico per GpuMonitorProtocol, usato nei test DI."""
    
    def __init__(
        self,
        available: bool = True,
        energy_counter: bool = True,
        backend: str = "nvml",
        index: Optional[int] = 0,
        name: Optional[str] = "Fake GPU",
        error: Optional[str] = None,
        gpu_w: Optional[float] = 100.0,
        gpu_u: Optional[float] = 500.0,
        gpu_mj: Optional[float] = 1000.0,
        gpu_ts: Optional[float] = 1234567890.0,
        uuid: Optional[str] = "fake-uuid-0001",
        amd_uuid: Optional[str] = None,
        bdf: Optional[str] = "0000:00:00.0",
    ) -> None:
        self._available = available
        self._energy_counter = energy_counter
        self._backend = backend
        self._index = index
        self._name = name
        self._error = error
        self._gpu_w = gpu_w
        self._gpu_u = gpu_u
        self._gpu_mj = gpu_mj
        self._gpu_ts = gpu_ts
        self._uuid = uuid
        self._amd_uuid = amd_uuid
        self._bdf = bdf
        self.call_log: List[str] = []
        self.shutdown_called = False
    
    @property
    def available(self) -> bool:
        return self._available
    
    @property
    def energy_counter(self) -> bool:
        return self._energy_counter
    
    @property
    def backend(self) -> str:
        return self._backend
    
    @property
    def index(self) -> Optional[int]:
        return self._index
    
    @property
    def device_selection(self) -> Optional[object]:
        return self._index
    
    @property
    def name(self) -> Optional[str]:
        return self._name
    
    @property
    def error(self) -> Optional[str]:
        return self._error
    
    def read(self) -> Tuple[Optional[float], Optional[float]]:
        self.call_log.append("read")
        return (self._gpu_w, self._gpu_u)
    
    def read_energy(self) -> Tuple[Optional[float], Optional[float]]:
        self.call_log.append("read_energy")
        return (self._gpu_mj, self._gpu_ts)
    
    def shutdown(self) -> None:
        self.call_log.append("shutdown")
        self.shutdown_called = True
    
    def get_uuid(self) -> Optional[str]:
        return self._uuid
    
    def get_amd_uuid(self) -> Optional[str]:
        return self._amd_uuid
    
    def get_bdf(self) -> Optional[str]:
        return self._bdf
