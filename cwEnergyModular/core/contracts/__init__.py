# -*- coding: utf-8 -*-
"""Contracts (typing.Protocol) for CasualWatt modular architecture."""
from __future__ import annotations

from .energy_counter import EnergyCounterProtocol, EnergyReading, Baseline
from .gpu_monitor import GpuMonitorProtocol
from .process_tree import ProcessTreeProtocol
from .sampler import SamplerProtocol
from .background_monitor import BackgroundMonitorProtocol

__all__ = [
    "EnergyCounterProtocol",
    "EnergyReading",
    "Baseline",
    "GpuMonitorProtocol",
    "ProcessTreeProtocol",
    "SamplerProtocol",
    "BackgroundMonitorProtocol",
]
