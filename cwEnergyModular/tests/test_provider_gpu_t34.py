# -*- coding: utf-8 -*-
"""Test del provider GPU T3.4, senza hardware e senza migrazione dei consumatori.

Il provider deve esporre il sampler inizializzato anche quando il dispositivo
non e' disponibile, convertire esplicitamente la tupla storica dell'identita'
e lasciare invariato il metodo legacy ``gpu_identity()``. I test usano sessioni
finte per isolare questo confine dalla calibrazione e dalle formule di
``calculation.py``, la cui migrazione appartiene a T3.5.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.contracts.gpu_sampler import GpuIdentity  # noqa: E402
from energy.acquisition import _EnergySessionAsProvider  # noqa: E402


UUID_VALIDO = "12345678-1234-4123-8123-123456789abc"


class _FakeSampler:
    """Sampler minimo: il provider deve delegare, non ricostruire il device."""

    def __init__(self, *, available=True, energy_counter=True, process=False):
        self.available = available
        self.energy_counter = energy_counter
        self._process = process

    def has_process_energy(self):
        return self._process


class _FakeSession:
    """Sessione con la sola superficie GPU richiesta dal provider."""

    def __init__(self, *, sampler=None, idle_power=None, idle_identity=None,
                 legacy_identity=None, provenance=None):
        self._gpu_sampler = sampler
        self.idle_gpu_power_w = idle_power
        self._gpu_idle_identity = idle_identity
        self._legacy_identity = legacy_identity
        self._provenance = provenance or {}
        self.provenance_calls = []

    def _gpu_identity(self):
        return self._legacy_identity

    def window_counter_provenance(self, t_start, t_end, domain="pkg"):
        self.provenance_calls.append((t_start, t_end, domain))
        return self._provenance


def _provider(session):
    return _EnergySessionAsProvider(lambda: session)


def test_gpu_sampler_restituito_anche_se_non_disponibile():
    """Un device non disponibile non deve cancellare l'adapter inizializzato."""
    sampler = _FakeSampler(available=False, energy_counter=False)
    provider = _provider(_FakeSession(sampler=sampler))

    assert provider.gpu_sampler is sampler
    assert provider.gpu_sampler.available is False


def test_gpu_sampler_assente_restituisce_none():
    """L'assenza del sampler si propaga come None, senza crearne uno nuovo."""
    assert _provider(_FakeSession()).gpu_sampler is None


@pytest.mark.parametrize("supportato", [True, False])
def test_gpu_process_energy_rispetta_il_supporto(supportato):
    """Il protocollo opzionale compare soltanto se il sampler lo dichiara."""
    sampler = _FakeSampler(process=supportato)
    provider = _provider(_FakeSession(sampler=sampler))

    if supportato:
        assert provider.gpu_process_energy is sampler
    else:
        assert provider.gpu_process_energy is None


def test_gpu_process_energy_senza_sampler_restituisce_none():
    """Senza sampler non esiste un'attribuzione per processo da esporre."""
    assert _provider(_FakeSession()).gpu_process_energy is None


@pytest.mark.parametrize("valore", [None, 0.0, 17.25])
def test_idle_gpu_power_w_preserva_none_zero_e_valori(valore):
    """La calibrazione idle non viene sostituita con zero o con una stima."""
    provider = _provider(_FakeSession(idle_power=valore))
    assert provider.idle_gpu_power_w == valore


def test_gpu_idle_identity_assente_restituisce_none():
    """Un'identita' mai acquisita resta assente, non diventa un'identita' vuota."""
    assert _provider(_FakeSession()).gpu_idle_identity is None


def test_gpu_idle_identity_nvidia_uuid_valido():
    """La tupla NVIDIA diventa un'identita' pubblica con UUID normalizzato."""
    provider = _provider(_FakeSession(
        idle_identity=("nvidia", "uuid", UUID_VALIDO),
    ))

    identita = provider.gpu_idle_identity
    assert isinstance(identita, GpuIdentity)
    assert identita.vendor == "nvidia"
    assert identita.uuid == UUID_VALIDO
    assert identita.normalized_uuid == UUID_VALIDO
    assert identita.uuid_valid is True
    assert identita.bdf is None


def test_gpu_idle_identity_nvidia_rimuove_il_prefisso_backend():
    """Il prefisso ``GPU-`` e' un dettaglio NVML, non parte della chiave UUID."""
    provider = _provider(_FakeSession(
        idle_identity=("nvidia", "uuid", "GPU-" + UUID_VALIDO),
    ))

    identita = provider.gpu_idle_identity
    assert identita.uuid == "GPU-" + UUID_VALIDO
    assert identita.normalized_uuid == UUID_VALIDO
    assert identita.uuid_valid is True


def test_gpu_idle_identity_amd_uuid_valido():
    """Anche il ramo AMD conserva il vendor e valida l'UUID senza prefissi."""
    provider = _provider(_FakeSession(
        idle_identity=("amd", "uuid", UUID_VALIDO),
    ))

    identita = provider.gpu_idle_identity
    assert identita.vendor == "amd"
    assert identita.normalized_uuid == UUID_VALIDO
    assert identita.uuid_valid is True


def test_gpu_idle_identity_uuid_invalido_non_viene_promosso():
    """Un UUID malformato resta non verificabile e non abilita same_device."""
    provider = _provider(_FakeSession(
        idle_identity=("nvidia", "uuid", "not-a-uuid"),
    ))

    identita = provider.gpu_idle_identity
    assert identita.uuid == "not-a-uuid"
    assert identita.normalized_uuid == ""
    assert identita.uuid_valid is False
    altra = GpuIdentity.create("nvidia", UUID_VALIDO)
    assert identita.same_device(altra) is None


def test_gpu_idle_identity_bdf_amd_e_solo_diagnostico():
    """Il BDF viene conservato come contesto, mai come UUID identificativo."""
    bdf = "0000:65:00.0"
    provider = _provider(_FakeSession(
        idle_identity=("amd", "bdf", bdf),
    ))

    identita = provider.gpu_idle_identity
    assert identita.vendor == "amd"
    assert identita.uuid == ""
    assert identita.normalized_uuid == ""
    assert identita.uuid_valid is False
    assert identita.bdf == bdf
    assert identita.same_device(identita) is None


def test_gpu_idle_identity_tipo_sconosciuto_restituisce_none():
    """Un tipo di identita' non previsto non viene convertito implicitamente."""
    provider = _provider(_FakeSession(
        idle_identity=("nvidia", "serial", UUID_VALIDO),
    ))
    assert provider.gpu_idle_identity is None


def test_identita_non_dipende_dal_contatore_energetico():
    """L'identita' resta leggibile anche se il contatore cumulativo manca."""
    sampler = _FakeSampler(available=True, energy_counter=False)
    provider = _provider(_FakeSession(
        sampler=sampler,
        idle_identity=("nvidia", "uuid", UUID_VALIDO),
    ))

    assert provider.gpu_sampler is sampler
    assert provider.gpu_sampler.energy_counter is False
    assert provider.gpu_idle_identity.uuid_valid is True


def test_identita_non_dipende_dalla_calibrazione_idle():
    """Una baseline assente non deve cancellare l'identita' gia' acquisita."""
    provider = _provider(_FakeSession(
        idle_power=None,
        idle_identity=("amd", "uuid", UUID_VALIDO),
    ))

    assert provider.idle_gpu_power_w is None
    assert provider.gpu_idle_identity.uuid_valid is True


def test_gpu_identity_legacy_conserva_tupla_e_valori():
    """Il metodo storico continua a restituire la tupla, senza conversione."""
    legacy = ("nvidia", "uuid", "GPU-" + UUID_VALIDO)
    provider = _provider(_FakeSession(legacy_identity=legacy))

    assert provider.gpu_identity() is legacy
    assert provider.gpu_identity() == legacy


def test_gpu_identity_legacy_assente_restituisce_none():
    """La mancanza di identita' nel percorso legacy resta None."""
    assert _provider(_FakeSession()).gpu_identity() is None


def test_window_counter_provenance_restituisce_il_dizionario():
    """La provenienza resta un mapping e conserva tutti i campi del contatore."""
    provenance = {
        "raw_start": 10.0,
        "raw_end": 12.0,
        "raw_unit": "J",
        "domain": "pkg",
        "sampling_interval_observed_s": 0.05,
        "backend_version": "fake/1",
    }
    session = _FakeSession(provenance=provenance)
    provider = _provider(session)

    assert provider.window_counter_provenance(1.0, 2.0) is provenance
    assert provider.window_counter_provenance(3.0, 4.0, "dram") is provenance
    assert session.provenance_calls == [(1.0, 2.0, "pkg"), (3.0, 4.0, "dram")]


def test_provider_risolve_la_sessione_tramite_callable():
    """Il getter viene rivalutato, come nel wiring ``lambda: SESSION``."""
    prima = _FakeSession(idle_power=1.0)
    seconda = _FakeSession(idle_power=2.0)
    corrente = [prima]
    provider = _EnergySessionAsProvider(lambda: corrente[0])

    assert provider.idle_gpu_power_w == 1.0
    corrente[0] = seconda
    assert provider.idle_gpu_power_w == 2.0


def test_provider_espone_i_membri_gpu_del_contratto():
    """La conformita' e' strutturale: i protocolli non sono runtime_checkable."""
    for nome in ("idle_gpu_power_w", "gpu_idle_identity", "gpu_sampler",
                 "gpu_process_energy"):
        assert isinstance(getattr(_EnergySessionAsProvider, nome), property)
    assert callable(_EnergySessionAsProvider.gpu_identity)
    assert callable(_EnergySessionAsProvider.window_counter_provenance)
