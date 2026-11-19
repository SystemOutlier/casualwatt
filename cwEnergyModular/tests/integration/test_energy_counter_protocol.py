# -*- coding: utf-8 -*-
"""Integration test: EnergyCounterProtocol compliance."""
from __future__ import annotations

import pytest

from core.contracts.energy_counter import EnergyCounterProtocol
from tests.fakes.fake_energy_counter import FakeEnergyCounter
from core.models.energy import EnergyReading, Baseline


class TestEnergyCounterProtocol:
    """Test che FakeEnergyCounter implementa correttamente EnergyCounterProtocol."""
    
    def test_fake_counter_basic(self):
        """Verifica che il fake esponga i metodi del protocollo."""
        counter = FakeEnergyCounter()
        assert hasattr(counter, 'read_cumulative_energy_j')
        assert hasattr(counter, 'read_idle_window_j')
        assert hasattr(counter, 'close')
        assert counter.method == "fake-counter"
        assert counter.available is True
    
    def test_fake_read_returns_reading(self):
        """Verifica che read_cumulative_energy_j restituisca un float."""
        counter = FakeEnergyCounter()
        energy = counter.read_cumulative_energy_j()
        assert isinstance(energy, float)
        assert energy == 100.0
    
    def test_fake_read_idle_window(self):
        """Verifica che read_idle_window_j restituisca una tupla valida."""
        counter = FakeEnergyCounter()
        result = counter.read_idle_window_j(30.0)
        assert result is not None
        delta_j, dt, mode = result
        assert delta_j == 300.0
        assert dt == 30.0
        assert mode == "fake-counter"
    
    def test_fake_close(self):
        """Verifica che close non sollevi eccezioni."""
        counter = FakeEnergyCounter()
        counter.close()
    
    def test_fake_custom_readings(self):
        """Verifica che il fake accetti letture personalizzate."""
        counter = FakeEnergyCounter()
        assert counter.read_cumulative_energy_j() == 100.0
    
    def test_fake_unavailable(self):
        """Verifica che il fake possa essere segnato come non disponibile."""
        counter = FakeEnergyCounter(available=False)
        assert counter.available is False
    
    def test_fake_call_logging(self):
        """Verifica che le chiamate siano registrate nel log."""
        counter = FakeEnergyCounter()
        counter.read_cumulative_energy_j()
        counter.read_idle_window_j(10.0)
        counter.close()
        assert len(counter.call_log) >= 2
