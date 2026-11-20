# -*- coding: utf-8 -*-
"""Energy domain models: readings, baselines."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple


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
    # Default 0.0, non datetime.now(): un timestamp fabbricato di default in un
    # modulo di misura è un valore inventato. Il chiamante passa il timestamp
    # reale della calibrazione; 0.0 dice "non dichiarato".
    timestamp: float = 0.0
    notes: str = ""
