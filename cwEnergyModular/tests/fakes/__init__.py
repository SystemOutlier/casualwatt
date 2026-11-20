# -*- coding: utf-8 -*-
"""Fake providers for unit/integration testing."""
from __future__ import annotations

from .fake_background_monitor import FakeBackgroundMonitor
from .fake_energy_counter import FakeEnergyCounter
from .fake_gpu_monitor import FakeGpuMonitor
from .fake_process_tree import FakeProcessTree
from .fake_sampler import FakeSampler

__all__ = [
    "FakeBackgroundMonitor",
    "FakeEnergyCounter",
    "FakeGpuMonitor",
    "FakeProcessTree",
    "FakeSampler",
]
