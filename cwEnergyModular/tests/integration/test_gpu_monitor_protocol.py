# -*- coding: utf-8 -*-
"""Integration test: GpuMonitorProtocol compliance with FakeGpuMonitor."""
from __future__ import annotations

import pytest

from core.contracts.gpu_monitor import GpuMonitorProtocol
from tests.fakes.fake_gpu_monitor import FakeGpuMonitor


class TestGpuMonitorProtocol:
    """Test che FakeGpuMonitor implementa correttamente GpuMonitorProtocol."""
    
    def test_fake_gpu_monitor_basic(self):
        """Verifica che il fake esponga i metodi del protocollo."""
        monitor = FakeGpuMonitor()
        assert hasattr(monitor, 'read')
        assert hasattr(monitor, 'read_energy')
        assert hasattr(monitor, 'shutdown')
        assert hasattr(monitor, 'get_uuid')
        assert hasattr(monitor, 'get_amd_uuid')
        assert hasattr(monitor, 'get_bdf')
        assert monitor.available is True
        assert monitor.backend == "nvml"
        assert monitor.index == 0
    
    def test_fake_gpu_monitor_read(self):
        """Verifica che read restituisca una tupla (gpu_w, gpu_u)."""
        monitor = FakeGpuMonitor()
        gpu_w, gpu_u = monitor.read()
        assert gpu_w == 50.0
        assert gpu_u == 25.0
        assert "read" in monitor.call_log
    
    def test_fake_gpu_monitor_read_energy(self):
        """Verifica che read_energy restituisca una tupla (gpu_mj, gpu_ts)."""
        monitor = FakeGpuMonitor()
        gpu_mj, gpu_ts = monitor.read_energy()
        assert gpu_mj == 1000.0
        assert gpu_ts == 1_000_000_000
        assert "read_energy" in monitor.call_log
    
    def test_fake_gpu_monitor_shutdown(self):
        """Verifica che shutdown registri la chiamata."""
        monitor = FakeGpuMonitor()
        monitor.shutdown()
        assert "shutdown" in monitor.call_log
    
    def test_fake_gpu_monitor_identity(self):
        """Verifica che i metodi di identità restituiscano i valori attesi."""
        monitor = FakeGpuMonitor()
        assert monitor.get_uuid() == "GPU-FAKE-UUID"
        assert monitor.get_amd_uuid() is None
        assert monitor.get_bdf() == "0000:01:00.0"
    
    def test_fake_gpu_monitor_unavailable(self):
        """Verifica che il fake possa essere segnato come non disponibile."""
        monitor = FakeGpuMonitor(available=False)
        assert monitor.available is False
    
    def test_fake_gpu_monitor_no_energy_counter(self):
        """Verifica che il fake possa simulare monitor senza contatore."""
        monitor = FakeGpuMonitor(energy_counter=False)
        assert monitor.energy_counter is False
    
    def test_fake_gpu_monitor_custom_values(self):
        """Verifica che il fake accetti valori personalizzati."""
        monitor = FakeGpuMonitor(power_w=200.0, util_pct=750.0, backend="amdsmi", index=1)
        gpu_w, gpu_u = monitor.read()
        assert gpu_w == 200.0
        assert gpu_u == 750.0
        assert monitor.backend == "amdsmi"
        assert monitor.index == 1
