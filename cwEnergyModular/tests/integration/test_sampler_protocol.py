# -*- coding: utf-8 -*-
"""Integration test: SamplerProtocol compliance with FakeSampler."""
from __future__ import annotations

import inspect

from core.contracts.sampler import SamplerProtocol
from energy.energy_session import SystemSample
from tests.fakes.fake_sampler import FakeSampler

# Membri dichiarati dal protocollo: running, start, stop, close e
# samples_between sono quelli che i chiamanti usano oggi su EnergySession.
# read_samples e available non esistono sul sampler reale e non devono
# rientrare: il test protegge dal drift in entrambe le direzioni.
_PROTOCOL_MEMBERS = {
    "start",
    "stop",
    "close",
    "samples_between",
}


def _protocol_members() -> set:
    return {
        name for name, _ in inspect.getmembers(
            SamplerProtocol, predicate=inspect.isfunction
        )
        if not name.startswith("_")
    }


class TestSamplerProtocol:
    """Test che FakeSampler implementa correttamente SamplerProtocol."""

    def test_protocol_dichiara_i_metodi_reali(self):
        """Il protocollo dichiara esattamente i metodi usati dai chiamanti."""
        assert _protocol_members() == _PROTOCOL_MEMBERS

    def test_protocol_dichiara_la_proprieta_running(self):
        """running e' una proprieta' del protocollo, non un metodo."""
        assert isinstance(
            inspect.getattr_static(SamplerProtocol, "running"), property
        )

    def test_fake_espone_tutti_i_metodi_del_protocollo(self):
        """Verifica che il fake esponga ogni membro del protocollo."""
        sampler = FakeSampler()
        for name in _PROTOCOL_MEMBERS:
            assert hasattr(sampler, name), name
        assert hasattr(sampler, "running")

    def test_ciclo_di_vita_start_stop_running(self):
        """start attiva running, stop lo disattiva senza chiudere."""
        sampler = FakeSampler()
        assert sampler.running is False
        sampler.start()
        assert sampler.running is True
        sampler.stop()
        assert sampler.running is False
        assert sampler.closed is False
        assert sampler.call_log == ["start", "stop"]

    def test_close_ferma_e_chiude(self):
        """close ferma il campionamento e marca il fake come chiuso."""
        sampler = FakeSampler()
        sampler.start()
        sampler.close()
        assert sampler.running is False
        assert sampler.closed is True
        assert "close" in sampler.call_log

    def test_samples_between_filtra_per_finestra(self):
        """I campioni fuori dalla finestra non vengono restituiti."""
        samples = [
            SystemSample(t=1.0, wall=100.0, package_energy_j=None,
                         cpu_busy_seconds=0.0, cpu_percent=1.0),
            SystemSample(t=2.0, wall=101.0, package_energy_j=None,
                         cpu_busy_seconds=0.0, cpu_percent=2.0),
            SystemSample(t=3.0, wall=102.0, package_energy_j=None,
                         cpu_busy_seconds=0.0, cpu_percent=3.0),
        ]
        sampler = FakeSampler(samples=samples)
        inside = sampler.samples_between(1.5, 2.5)
        assert [s.t for s in inside] == [2.0]
        assert "samples_between" in sampler.call_log

    def test_samples_between_include_i_bordi(self):
        """I campioni esattamente sui bordi appartengono alla finestra."""
        samples = [
            SystemSample(t=1.0, wall=100.0, package_energy_j=None,
                         cpu_busy_seconds=0.0, cpu_percent=1.0),
            SystemSample(t=2.0, wall=101.0, package_energy_j=None,
                         cpu_busy_seconds=0.0, cpu_percent=2.0),
        ]
        sampler = FakeSampler(samples=samples)
        inside = sampler.samples_between(1.0, 2.0)
        assert [s.t for s in inside] == [1.0, 2.0]