# -*- coding: utf-8 -*-
"""Contracts (typing.Protocol) for CasualWatt modular architecture."""
from __future__ import annotations

from .energy_counter import EnergyCounterProtocol, EnergyReading, Baseline

__all__ = [
    "EnergyCounterProtocol",
    "EnergyReading",
    "Baseline",
]
