# -*- coding: utf-8 -*-
"""Fake providers for unit/integration testing."""
from __future__ import annotations

from .fake_energy_counter import FakeEnergyCounter
from .fake_gpu_monitor import FakeGpuMonitor

__all__ = [
    "FakeEnergyCounter",
    "FakeGpuMonitor",
]
