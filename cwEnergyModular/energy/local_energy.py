# -*- coding: utf-8 -*-
"""
energy/local_energy.py — Re-export per compatibilità (Fase 4).

Tutta la logica di calcolo e' stata spostata in energy/calculation.py.
Questo modulo re-esporta i simboli pubblici per non rompere il codice esistente.
"""
from __future__ import annotations

import psutil

from .calculation import (
    LocalEnergyResult,
    CasualWattLocalEnergyProfiler,
)

# Re-export per compatibilità con codice esistente
__all__ = [
    "LocalEnergyResult",
    "CasualWattLocalEnergyProfiler",
]
