# -*- coding: utf-8 -*-
"""Pytest configuration e fixture standardizzate."""
from __future__ import annotations

import pytest
from datetime import datetime

from core.contracts.energy_counter import EnergyCounterProtocol

from tests.fakes.fake_energy_counter import FakeEnergyCounter


# === Fixture Base ===

@pytest.fixture
def fake_cpu_counter() -> EnergyCounterProtocol:
    return FakeEnergyCounter()


# === Markers ===

def pytest_configure(config):
    config.addinivalue_line("markers", "unit: test unitari (no hardware)")
    config.addinivalue_line("markers", "integration: test integrazione (fake providers)")
    config.addinivalue_line("markers", "hardware: test hardware reale")
    config.addinivalue_line("markers", "scientific: validazione scientifica")
    config.addinivalue_line("markers", "slow: test lenti (>10s)")
    config.addinivalue_line("markers", "fast: test rapidi (<1s)")
