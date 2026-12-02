# -*- coding: utf-8 -*-
"""T3.6: equivalenza semantica e diagnostica del consumer GPU pubblico.

La matrice usa esclusivamente sampler sintetici Livello 2. Verifica che il
consumer conservi token, valori, provenance e ragioni di fallback; non misura
hardware e non dimostra accuratezza metrologica dei contatori.
"""
from pathlib import Path
import sys

import pytest

# This regression suite depends on a verification harness that is not currently
# tracked in this repository. Skip explicitly rather than aborting collection;
# restore the module once `_verify_equiv.py` is added as a versioned test helper.
pytest.importorskip(
    "_verify_equiv",
    reason="T3.6 equivalence harness `_verify_equiv.py` is not present in this checkout",
)

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from _verify_equiv import (  # noqa: E402
    _legacy_protocol_cases,
    _run_t36_case,
    _t36_observable_signature,
    _t36_scenarios,
)


@pytest.mark.parametrize(
    "case", _legacy_protocol_cases(), ids=lambda case: case[0]
)
def test_confronto_legacy_protocollo_nel_dominio_comune(case):
    """Provider e fixture separati devono coincidere sui numeri e sulle attese letterali."""
    from _verify_equiv import compare_legacy_protocol

    assert compare_legacy_protocol(case) == []


@pytest.mark.parametrize("case", _t36_scenarios(), ids=lambda case: case.sid)
def test_matrice_t36_s01_s58_consumer_pubblico(case):
    """Ogni scenario deve conservare metodo, numero e diagnostica attesi."""
    assert _run_t36_case(case, verbose=False) == []


def test_matrice_t36_ha_58_fixture_osservabili_distinte():
    """Nessuno scenario puo' ripetere ingressi e stato del sampler di un altro."""
    cases = _t36_scenarios()
    assert [case.sid for case in cases] == [f"S{i:02d}" for i in range(1, 59)]
    signatures = [_t36_observable_signature(case) for case in cases]
    assert len(set(signatures)) == 58


def test_sampler_assente_non_inventa_un_indice_gpu():
    """L'assenza del dispositivo deve lasciare l'indice sconosciuto, non scegliere la scheda 0."""
    from energy.calculation import CasualWattLocalEnergyProfiler
    from _verify_equiv import T36_T0, T36_T1, _T36Provider

    provider = _T36Provider(None)
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T36_T0, T36_T1, ollama_pids=[4242])

    assert result.gpu_device_index is None
    assert result.gpu_available is False


def test_caricamento_originale_non_apre_file_in_scrittura(monkeypatch):
    """Il verificatore deve poter girare in sola lettura senza creare un modulo temporaneo."""
    import builtins
    from _verify_equiv import load_orig

    real_open = builtins.open

    def read_only_open(file, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+"):
            raise AssertionError(f"apertura in scrittura vietata: {file} mode={mode}")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", read_only_open)
    module = load_orig()
    assert callable(module.CasualWattLocalEnergyProfiler)


def test_sampler_none_con_emi_conserva_la_dichiarazione_della_igpu():
    """L'assenza di una GPU discreta non cancella l'informazione che PP1 e' incluso nel package."""
    from energy.calculation import CasualWattLocalEnergyProfiler
    from _verify_equiv import T36_T0, T36_T1, _T36Provider

    provider = _T36Provider(None)
    provider.source_method = "emi-counter"
    provider.read_igpu_energy_j = lambda start, end, exclusions: 7.0
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T36_T0, T36_T1, ollama_pids=[4242])

    assert result.gpu_attribution_method.startswith("igpu-included-in-package")
    assert result.igpu_energy_j == 7.0
    assert any("NON sommato" in note for note in result.notes)


def test_sampler_none_non_ricade_nel_monitor_privato():
    """La proprieta' pubblica assente e' un esito esplicito, non un invito a usare _gpu."""
    from energy.calculation import CasualWattLocalEnergyProfiler
    from _verify_equiv import T36_T0, T36_T1, _T36Provider

    provider = _T36Provider(None)
    provider._gpu.available = True
    provider._gpu.index = 3
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T36_T0, T36_T1, ollama_pids=[4242])

    assert result.gpu_attribution_method.startswith("unavailable")
    assert result.gpu_device_index is None


def test_provider_legacy_emi_conserva_igpu_informativa():
    """Il percorso senza gpu_sampler conserva PP1 come campo informativo non sommato."""
    from energy.calculation import CasualWattLocalEnergyProfiler
    from _verify_equiv import FakeProvider, T36_T0, T36_T1

    provider = FakeProvider()
    provider.read_igpu_energy_j = lambda start, end, exclusions: 7.0
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T36_T0, T36_T1, ollama_pids=[4242])

    assert result.gpu_attribution_method.startswith("igpu-included-in-package")
    assert result.igpu_energy_j == 7.0


def test_provider_legacy_senza_gpu_dichiara_not_applicable():
    """Un canale non applicativo non viene trasformato in una misura GPU mancante."""
    from energy.calculation import CasualWattLocalEnergyProfiler
    from _verify_equiv import FakeProvider, T36_T0, T36_T1

    provider = FakeProvider()
    provider.source_method = "energy-file"
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T36_T0, T36_T1, ollama_pids=[4242])

    assert result.gpu_attribution_method == "not-applicable"
    assert result.igpu_energy_j is None


@pytest.mark.parametrize("sampler_disponibile", [False, True], ids=["none", "unavailable"])
def test_provider_pubblico_energy_file_dichiara_not_applicable(sampler_disponibile):
    """Anche il ramo pubblico conserva il token non applicativo del canale esterno."""
    from energy.calculation import CasualWattLocalEnergyProfiler
    from _verify_equiv import (
        FakeGpuSamplerLevel2, T36_T0, T36_T1, _T36Provider,
    )

    sampler = FakeGpuSamplerLevel2(available=False) if sampler_disponibile else None
    provider = _T36Provider(sampler)
    provider.source_method = "energy-file"
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T36_T0, T36_T1, ollama_pids=[4242])

    assert result.gpu_attribution_method == "not-applicable"
    assert result.gpu_idle_provenance == "identity-unavailable"
    assert result.igpu_energy_j is None


def test_baseline_gpu_usa_la_stessa_storia_del_delta():
    """Una lettura aggiunta fra due get non puo' cambiare la durata della baseline."""
    from energy.calculation import CasualWattLocalEnergyProfiler
    from _verify_equiv import (
        FakeGpuSamplerLevel2, T36_T0, T36_T1, _t36_identity,
        _t36_reading, _T36Provider,
    )

    class SamplerConStoriaMutabile(FakeGpuSamplerLevel2):
        def __init__(self):
            super().__init__([
                _t36_reading(100000.0, T36_T0),
                _t36_reading(300000.0, T36_T1),
            ])
            self.letture_history = 0

        def get_energy_readings(self):
            self.letture_history += 1
            if self.letture_history == 2:
                self._readings = self._readings + (
                    _t36_reading(400000.0, T36_T1 + 1.0),
                )
            return super().get_energy_readings()

    sampler = SamplerConStoriaMutabile()
    provider = _T36Provider(sampler, calibrated_id=_t36_identity())
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T36_T0, T36_T1, ollama_pids=[4242])

    assert result.gpu_board_energy_j == 200.0
    assert result.gpu_energy_attributed_j == 160.0
    assert "counter delta over 2.000000s" in result.gpu_attribution_method
    assert sampler.letture_history == 1
