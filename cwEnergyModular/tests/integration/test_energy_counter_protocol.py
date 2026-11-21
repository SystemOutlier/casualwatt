# -*- coding: utf-8 -*-
"""Integration test: EnergyCounterProtocol compliance."""
from __future__ import annotations

import pytest

from core.contracts.energy_counter import EnergyCounterProtocol
from tests.fakes.fake_energy_counter import FakeEnergyCounter


class TestEnergyCounterProtocol:
    """Test che FakeEnergyCounter implementa correttamente EnergyCounterProtocol."""
    
    def test_fake_counter_basic(self):
        """Verifica che il fake esponga i metodi del protocollo."""
        counter = FakeEnergyCounter()
        assert hasattr(counter, 'read_cumulative_energy_j')
        assert hasattr(counter, 'read_idle_window_j')
        assert hasattr(counter, 'read_package_j')
        assert hasattr(counter, 'read_power_j')
        assert hasattr(counter, 'emi_window_energy_j')
        assert hasattr(counter, 'close')
        assert counter.method == "emi-counter"
        assert counter.available is True
    
    def test_fake_read_returns_reading(self):
        """Verifica che read_cumulative_energy_j restituisca un float."""
        counter = FakeEnergyCounter()
        energy = counter.read_cumulative_energy_j()
        assert isinstance(energy, float)
        assert energy == 1000.0
    
    def test_fake_read_idle_window(self):
        """Verifica che read_idle_window_j restituisca una tupla valida."""
        counter = FakeEnergyCounter()
        result = counter.read_idle_window_j(30.0)
        assert result is not None
        delta_j, dt, mode = result
        assert delta_j == 1.0
        assert dt == 1.0
        assert mode == "emi-counter"
    
    def test_fake_read_package_j(self):
        """Verifica che read_package_j restituisca un float."""
        counter = FakeEnergyCounter()
        energy = counter.read_package_j(10.0)
        assert isinstance(energy, float)
        assert energy == 1000.0
    
    def test_fake_read_power_j(self):
        """Verifica che read_power_j restituisca un float."""
        counter = FakeEnergyCounter()
        power = counter.read_power_j()
        assert isinstance(power, float)
        assert power == 10.0
    
    def test_fake_emi_window_energy_j(self):
        """Verifica che emi_window_energy_j restituisca un float."""
        counter = FakeEnergyCounter()
        energy = counter.emi_window_energy_j(0.0, 30.0, None)
        assert isinstance(energy, float)
        assert energy == 500.0
    
    def test_fake_close(self):
        """Verifica che close non sollevi eccezioni."""
        counter = FakeEnergyCounter()
        counter.close()
    
    def test_fake_custom_readings(self):
        """Verifica che il fake accetti letture personalizzate."""
        counter = FakeEnergyCounter(cumulative_energy_j=42.0)
        assert counter.read_cumulative_energy_j() == 42.0
    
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
        assert counter.call_log == ["read_cumulative_energy_j", "read_idle_window_j", "close"]
    
    def test_fake_properties(self):
        """Verifica le proprietà del protocollo espanso."""
        counter = FakeEnergyCounter()
        assert counter.is_external() is False
        assert counter.get_raw_unit() == "pWh"
        assert counter.get_domain() == "pkg"
        assert counter.pp1_read_reason is None
        assert counter.last_read_error is None
        assert isinstance(counter.notes, list)
    
    def test_fake_energy_file_is_external(self):
        """Verifica che energy-file sia riconosciuto come esterno."""
        counter = FakeEnergyCounter(method="energy-file")
        assert counter.is_external() is True
        assert counter.get_raw_unit() == "J"
    
    def test_fake_rapl_raw_unit(self):
        """Verifica l'unita' grezza per RAPL."""
        counter = FakeEnergyCounter(method="rapl")
        assert counter.get_raw_unit() == "uJ"
    
    def test_fake_exception_handling(self):
        """Verifica che le eccezioni siano gestite correttamente."""
        counter = FakeEnergyCounter()
        counter.should_raise_on = "read_power_j"
        with pytest.raises(RuntimeError):
            counter.read_power_j()
        assert counter.call_log == ["read_power_j"]
        # Chiamate successive funzionano
        counter.read_cumulative_energy_j()
        assert counter.call_log == ["read_power_j", "read_cumulative_energy_j"]
