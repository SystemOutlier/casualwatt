# -*- coding: utf-8 -*-
"""Energy Counter Protocol — minimal interface for CPU package energy counters."""
from __future__ import annotations

from typing import Protocol, Optional, List, Tuple
from dataclasses import dataclass


@dataclass(frozen=True)
class EnergyReading:
    """Singola lettura di energia da un contatore hardware."""
    energy_j: float
    timestamp: float
    raw_value: Optional[float] = None
    unit: str = "J"
    domain: str = "pkg"
    counter_method: str = ""
    is_external: bool = False


@dataclass(frozen=True)
class Baseline:
    """Baseline idle calibrata (P1.3/P1.4)."""
    power_w: float
    energy_j: float
    provenance: str  # "calibrated" | "uncalibrated" | "energy-file"
    backend: str     # "emi-counter" | "pawnio-counter" | "rapl" | "energy-file"
    windows: Tuple[float, ...]  # 3 repliche pre
    median_w: float


class EnergyCounterProtocol(Protocol):
    """Interfaccia minima per contatori energetici package CPU.
    
    Implementazioni: EMI (Windows), PawnIO (Windows MSR), RAPL (Linux), EnergyFile (override).
    """
    
    def read_cumulative_energy_j(self) -> Optional[float]:
        """Energia cumulata del package in Joule."""
        ...
    
    def read_idle_window_j(self, duration_s: float) -> Optional[Tuple[float, float, str]]:
        """Misura energia su finestra idle.
        
        Returns:
            (delta_j, dt_real, mode) oppure None.
        """
        ...
    
    def close(self) -> None:
        """Chiude la risorsa hardware."""
        ...
    
    @property
    def available(self) -> bool:
        """True se il contatore è accessibile e funzionante."""
        ...
    
    @property
    def method(self) -> str:
        """Token del canale: 'emi-counter' | 'pawnio-counter' | 'rapl' | 'energy-file'."""
        ...
    
    @property
    def notes(self) -> List[str]:
        """Note diagnostiche."""
        ...
