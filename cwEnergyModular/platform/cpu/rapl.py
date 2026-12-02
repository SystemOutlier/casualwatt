# -*- coding: utf-8 -*-
"""RAPL Energy Counter — Linux Running Average Power Limit."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Optional, List

from core.contracts.energy_counter import EnergyCounterProtocol, ExcludeWindow
from core.models.energy import EnergyReading, Baseline


class RaplEnergyCounter:
    """RAPL backend come EnergyCounterProtocol (Linux)."""

    def __init__(self):
        self._pkg_path: Optional[str] = None
        self._dram_path: Optional[str] = None
        self._unit = "J"
        self._domain = "pkg"
        self._available = False
        self._detect_rapl()

    def _detect_rapl(self) -> None:
        """Rileva zone RAPL in /sys/class/powercap/intel-rapl/."""
        base = "/sys/class/powercap/intel-rapl"
        if not os.path.exists(base):
            self._available = False
            return

        try:
            for zone in sorted(os.listdir(base)):
                zone_path = os.path.join(base, zone)
                name_path = os.path.join(zone_path, "name")
                if os.path.exists(name_path):
                    with open(name_path) as f:
                        name = f.read().strip()
                    if name == "package-0":
                        energy_path = os.path.join(zone_path, "energy_uj")
                        if os.path.exists(energy_path):
                            self._pkg_path = energy_path
                            self._available = True
                    elif name == "dram":
                        energy_path = os.path.join(zone_path, "energy_uj")
                        if os.path.exists(energy_path):
                            self._dram_path = energy_path
        except Exception:
            self._available = False

    def _read_energy_uj(self, path: str) -> float:
        try:
            with open(path) as f:
                return float(f.read().strip()) / 1_000_000.0
        except Exception:
            return 0.0

    def read_cumulative_energy_j(self) -> EnergyReading:
        if not self._available:
            return EnergyReading(0.0, 0.0, method="rapl", is_external=False)

        energy_j = self._read_energy_uj(self._pkg_path) if self._pkg_path else 0.0
        return EnergyReading(
            energy_j=energy_j,
            timestamp=time.monotonic(),
            raw_value=energy_j * 1_000_000.0,
            unit="uJ",
            domain="pkg",
            counter_method="rapl",
            is_external=False,
        )

    def read_idle_window_j(self, duration_s: float) -> float:
        start = self.read_cumulative_energy_j()
        time.sleep(max(0.0, duration_s))
        end = self.read_cumulative_energy_j()
        return max(0.0, end.energy_j - start.energy_j)

    def read_between(
        self,
        t_start: float,
        t_end: float,
        exclude_windows: Optional[List[ExcludeWindow]] = None
    ) -> float:
        start = self.read_cumulative_energy_j()
        time.sleep(max(0.0, t_end - time.monotonic()))
        end = self.read_cumulative_energy_j()
        return max(0.0, end.energy_j - start.energy_j)

    def calibrate_idle(
        self,
        window_s: float = 30.0,
        repetitions: int = 3,
        step_s: float = 1.0,
        clock: Optional[callable] = None,
        sleep: Optional[callable] = None
    ) -> Baseline:
        powers = []
        for _ in range(repetitions):
            start = self.read_cumulative_energy_j()
            time.sleep(window_s)
            end = self.read_cumulative_energy_j()
            energy_j = max(0.0, end.energy_j - start.energy_j)
            powers.append(energy_j / window_s)

        powers = [p for p in powers if p > 0]
        if not powers:
            return Baseline(0.0, 0.0, "uncalibrated", "rapl", (0.0, 0.0, 0.0), 0.0)

        powers.sort()
        median_w = powers[len(powers) // 2]
        return Baseline(
            power_w=median_w,
            energy_j=median_w * window_s,
            provenance="calibrated",
            backend="rapl",
            windows=tuple(powers),
            median_w=median_w,
        )

    def is_available(self) -> bool:
        return self._available

    def method_name(self) -> str:
        return "rapl"

    def is_external(self) -> bool:
        return False

    def get_raw_unit(self) -> str:
        return "uJ"

    def get_domain(self) -> str:
        return "pkg"

    @property
    def notes(self) -> List[str]:
        return []

    def close(self) -> None:
        pass