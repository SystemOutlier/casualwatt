# -*- coding: utf-8 -*-
"""Integration test: EnergySession con Dependency Injection."""
from __future__ import annotations

import pytest
from datetime import datetime

# Minimal test - verifica solo che EnergySession importi e istanzi
def test_energy_session_imports():
    """Verifica che EnergySession sia importabile e istanziabile."""
    from energy.energy_session import EnergySession
    session = EnergySession()
    assert session is not None
    # EnergySession espone source_method, non cpu_counter
    assert hasattr(session, 'source_method')
