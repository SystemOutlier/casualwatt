# -*- coding: utf-8 -*-
"""Fake EnergyCounterProtocol for testing."""
from __future__ import annotations

from typing import Optional, List, Tuple

from core.contracts.energy_counter import EnergyCounterProtocol
from core.models.energy import EnergyReading, Baseline


class FakeEnergyCounter:
    """Contatore energetico finto per test (implementa EnergyCounterProtocol)."""
    
    def __init__(
        self,
        readings: Optional[List] = None,
        baseline: Optional[object] = None,
        available: bool = True,
        external: bool = False,
        method: str = "fake-counter",
        raw_unit: str = "J",
        domain: str = "pkg",
    ):
        self.readings = readings or []
        self.baseline = baseline
        self._available = available
        self.external = external
        self._method = method
        self.raw_unit = raw_unit
        self.domain = domain
        self.call_log: List[tuple] = []
        self._notes: List[str] = []
    
    def read_cumulative_energy_j(self) -> Optional[float]:
        """Energia cumulata del package in Joule."""
        self.call_log.append(("read_cumulative_energy_j",))
        if self.readings:
            return self.readings.pop(0).energy_j
        return 100.0
    
    def read_idle_window_j(self, duration_s: float) -> Optional[Tuple[float, float, str]]:
        """Misura energia su finestra idle."""
        self.call_log.append(("read_idle_window_j", duration_s))
        return (10.0 * duration_s, duration_s, "fake-counter")
    
    def close(self) -> None:
        """Chiude la risorsa hardware."""
        self.call_log.append(("close",))
    
    @property
    def available(self) -> bool:
        """True se il contatore è accessibile e funzionante."""
        return self._available
    
    @available.setter
    def available(self, value: bool):
        self._available = value
    
    @property
    def method(self) -> str:
        """Token del canale."""
        return self._method
    
    @method.setter
    def method(self, value: str):
        self._method = value
    
    @property
    def notes(self) -> List[str]:
        """Note diagnostiche."""
        return self._notes
    
    @notes.setter
    def notes(self, value: List[str]):
        self._notes = value
    
    def is_external(self) -> bool:
        """True se il contatore è esterno."""
        return self.external
    
    def get_raw_unit(self) -> str:
        """Unità grezza del contatore."""
        return self.raw_unit
    
    def get_domain(self) -> str:
        """Dominio del contatore."""
        return self.domain
