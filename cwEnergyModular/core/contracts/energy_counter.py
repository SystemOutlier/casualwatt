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
    timestamp: float = 0.0
    notes: str = ""


class EnergyCounterProtocol(Protocol):
    """Interfaccia minima per contatori energetici package CPU.
    
    Implementazioni: EMI (Windows), PawnIO (Windows MSR), RAPL (Linux), EnergyFile (override).
    
    I metodi qui dichiarati sono l'intersezione minima effettivamente usata da
    EnergySession (cwEnergyModular/energy/energy_session.py) sul proprio _source.
    Nessun metodo aggiuntivo oltre a quelli realmente invocati.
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
    
    def read_package_j(self, busy_seconds_total: float) -> Optional[float]:
        """Energia del package su un intervallo di CPU busy (Joule)."""
        ...
    
    def read_power_j(self) -> Optional[float]:
        """Potenza istantanea del package in Watt."""
        ...
    
    def emi_window_energy_j(
        self, t_start: float, t_end: float, exclude_windows: Optional[List[Tuple[float, float]]]
    ) -> Optional[float]:
        """Energia misurata da EMI su finestra [t_start, t_end] escludendo sottofinestre."""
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
    
    @property
    def pp1_read_reason(self) -> Optional[str]:
        """Motivo della lettura PP1 (diagnostica CSV)."""
        ...
    
    @property
    def last_read_error(self) -> Optional[str]:
        """Ultimo errore di lettura, se presente."""
        ...
    
    def is_external(self) -> bool:
        """True se il contatore proviene da un canale esterno (energy-file)."""
        ...
    
    def get_raw_unit(self) -> str:
        """Unità grezza del contatore."""
        ...
    
    def get_domain(self) -> str:
        """Dominio hardware del contatore (pkg, dram, pp0, pp1)."""
        ...
