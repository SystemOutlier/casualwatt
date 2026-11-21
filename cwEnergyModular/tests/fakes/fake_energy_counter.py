# -*- coding: utf-8 -*-
"""Fake energy counter implementing EnergyCounterProtocol deterministically."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.contracts.energy_counter import EnergyCounterProtocol


class FakeEnergyCounter:
    """Fake deterministico per EnergyCounterProtocol, usato nei test DI.

    Lo stato e' controllato dal test: il fake non legge contatori reali,
    non dipende dall'orologio e non avvia thread. Tutti i metodi registrano
    la chiamata in ``call_log`` per verificare la delega.
    """

    def __init__(
        self,
        method: str = "emi-counter",
        available: bool = True,
        cumulative_energy_j: float = 1000.0,
        power_j: float = 10.0,
        idle_delta_j: float = 1.0,
        idle_dt: float = 1.0,
        idle_mode: str = "emi-counter",
        package_energy_j: float = 1000.0,
        emi_window_energy_j: float = 500.0,
        notes: Optional[List[str]] = None,
        pp1_read_reason: Optional[str] = None,
        last_read_error: Optional[str] = None,
    ) -> None:
        self._method = method
        self._available = available
        self._cumulative_energy_j = cumulative_energy_j
        self._power_j = power_j
        self._idle_delta_j = idle_delta_j
        self._idle_dt = idle_dt
        self._idle_mode = idle_mode
        self._package_energy_j = package_energy_j
        self._emi_window_energy_j = emi_window_energy_j
        self._notes = list(notes or [])
        self._pp1_read_reason = pp1_read_reason
        self._last_read_error = last_read_error
        self.call_log: List[str] = []
        self.should_raise_on: Optional[str] = None

    def _maybe_raise(self, method_name: str) -> None:
        if self.should_raise_on == method_name:
            self.call_log.append(method_name)
            raise RuntimeError(f"Fake {method_name} raised intentionally")

    def read_cumulative_energy_j(self) -> Optional[float]:
        self._maybe_raise("read_cumulative_energy_j")
        self.call_log.append("read_cumulative_energy_j")
        return self._cumulative_energy_j

    def read_idle_window_j(self, duration_s: float) -> Optional[Tuple[float, float, str]]:
        self._maybe_raise("read_idle_window_j")
        self.call_log.append("read_idle_window_j")
        return (self._idle_delta_j, self._idle_dt, self._idle_mode)

    def read_package_j(self, busy_seconds_total: float) -> Optional[float]:
        self._maybe_raise("read_package_j")
        self.call_log.append("read_package_j")
        return self._package_energy_j

    def read_power_j(self) -> Optional[float]:
        self._maybe_raise("read_power_j")
        self.call_log.append("read_power_j")
        return self._power_j

    def emi_window_energy_j(
        self, t_start: float, t_end: float, exclude_windows: Optional[List[Tuple[float, float]]]
    ) -> Optional[float]:
        self._maybe_raise("emi_window_energy_j")
        self.call_log.append("emi_window_energy_j")
        return self._emi_window_energy_j

    def close(self) -> None:
        self._maybe_raise("close")
        self.call_log.append("close")

    @property
    def available(self) -> bool:
        self.call_log.append("available")
        return self._available

    @property
    def method(self) -> str:
        self.call_log.append("method")
        return self._method

    @property
    def notes(self) -> List[str]:
        self.call_log.append("notes")
        return list(self._notes)

    @property
    def pp1_read_reason(self) -> Optional[str]:
        self.call_log.append("pp1_read_reason")
        return self._pp1_read_reason

    @property
    def last_read_error(self) -> Optional[str]:
        self.call_log.append("last_read_error")
        return self._last_read_error

    def is_external(self) -> bool:
        self.call_log.append("is_external")
        return self._method == "energy-file"

    def get_raw_unit(self) -> str:
        self.call_log.append("get_raw_unit")
        if self._method in ("emi-counter", "pawnio-counter"):
            return "pWh"
        if self._method == "rapl":
            return "uJ"
        if self._method == "energy-file":
            return "J"
        return "unknown"

    def get_domain(self) -> str:
        self.call_log.append("get_domain")
        return "pkg"
