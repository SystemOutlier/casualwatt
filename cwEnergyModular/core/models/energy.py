# -*- coding: utf-8 -*-
"""Energy domain models: readings, baselines."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple
from datetime import datetime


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
    timestamp: float = field(default_factory=lambda: datetime.now().timestamp())
    notes: str = ""
