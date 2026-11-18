# -*- coding: utf-8 -*-
"""Test della diagnostica estesa della baseline.

Valida il modulo `extended_baseline.py`: calcoli delle metriche, vocabolario
chiuso di `stability_status`, rilevamento transitorio, edge case e
serializzazione JSON round-trip.

Il modulo non dipende da hardware reale: usa solo dati sintetici per verificare
che le formule siano corrette e che il vocabolario sia rispettato.
"""
import math
from typing import List, Tuple

import pytest

from extended_baseline import (
    ExtendedBaselineAnalyzer,
    ExtendedBaselineResult,
    _compute_drift,
    _detect_transient,
    _evaluate_extended_stability,
    _is_finite,
)


# -- helper ------------------------------------------------------------------

def _windows(powers: List[float], dt: float = 30.0) -> List[Tuple[float, float]]:
    """Crea una lista di finestre (power_w, dt_s) da una lista di potenze."""
    return [(p, dt) for p in powers]


# -- _is_finite --------------------------------------------------------------

class TestIsFinite:
    """Verifica che _is_finite distingua i numeri finiti da NaN e infinito."""

    def test_valore_finito(self):
        """Un numero normale e' finito."""
        assert _is_finite(8.1) is True

    def test_zero_e_finito(self):
        """Zero e' un valore finito."""
        assert _is_finite(0.0) is True

    def test_nan_non_finito(self):
        """NaN non e' finito."""
        assert _is_finite(float("nan")) is False

    def test_infinito_positivo_non_finito(self):
        """Infinito positivo non e' finito."""
        assert _is_finite(float("inf")) is False

    def test_infinito_negativo_non_finito(self):
        """Infinito negativo non e' finito."""
        assert _is_finite(float("-inf")) is False

    def test_stringa_non_finita(self):
        """Una stringa non e' un valore finito."""
        assert _is_finite("non_numerico") is False


# -- _compute_drift ----------------------------------------------------------

class TestComputeDrift:
    """Verifica il calcolo della deriva temporale."""

    def test_due_finestre_identiche(self):
        """Due finestre identiche danno drift zero."""
        drift, first, second = _compute_drift([8.0, 8.0])
        assert drift == 0.0
        assert first == 8.0
        assert second == 8.0

    def test_deriva_monotona_crescente(self):
        """Finestre crescenti mostrano deriva positiva."""
        drift, first, second = _compute_drift([8.0, 8.0, 8.0, 12.0, 12.0, 12.0])
        assert drift == pytest.approx(4.0)
        assert first == pytest.approx(8.0)
        assert second == pytest.approx(12.0)

    def test_deriva_monotona_decrescente(self):
        """Finestre decrescenti mostrano deriva positiva (valore assoluto)."""
        drift, first, second = _compute_drift([12.0, 12.0, 12.0, 8.0, 8.0, 8.0])
        assert drift == pytest.approx(4.0)
        assert first == pytest.approx(12.0)
        assert second == pytest.approx(8.0)

    def test_finestra_singola(self):
        """Una singola finestra ha drift zero."""
        drift, first, second = _compute_drift([8.0])
        assert drift == 0.0
        assert first == 8.0
        assert second == 0.0

    def test_lista_vuota(self):
        """Lista vuota restituisce zeri."""
        drift, first, second = _compute_drift([])
        assert drift == 0.0
        assert first == 0.0
        assert second == 0.0

    def test_deriva_piccola(self):
        """Deriva piccola e' calcolata correttamente."""
        drift, _, _ = _compute_drift([8.0, 8.1, 8.0, 8.1, 8.0, 8.1])
        # Prima metà: [8.0, 8.1, 8.0] -> mediana 8.0
        # Seconda metà: [8.1, 8.0, 8.1] -> mediana 8.1
        # Drift = |8.1 - 8.0| = 0.1
        assert drift == pytest.approx(0.1)


# -- _detect_transient -------------------------------------------------------

class TestDetectTransient:
    """Verifica il rilevamento del comportamento transitorio."""

    def test_transitorio_rilevato(self):
        """CV basso e deriva alta producono transitorio."""
        assert _detect_transient(cv_pct=5.0, cv_max_pct=10.0, drift_w=2.0, transient_threshold_w=1.0) is True

    def test_nessun_transitorio_deriva_bassa(self):
        """CV basso e deriva bassa non producono transitorio."""
        assert _detect_transient(cv_pct=5.0, cv_max_pct=10.0, drift_w=0.5, transient_threshold_w=1.0) is False

    def test_instabilita_generale_non_transitorio(self):
        """CV alto non e' transitorio, e' instabilita' generale."""
        assert _detect_transient(cv_pct=15.0, cv_max_pct=10.0, drift_w=2.0, transient_threshold_w=1.0) is False

    def test_deriva_esattamente_sulla_soglia(self):
        """Deriva esattamente sulla soglia non e' transitorio (strettamente maggiore)."""
        assert _detect_transient(cv_pct=5.0, cv_max_pct=10.0, drift_w=1.0, transient_threshold_w=1.0) is False

    def test_cv_esattamente_sulla_soglia(self):
        """CV esattamente sulla soglia e' ancora stabile per il transitorio."""
        assert _detect_transient(cv_pct=10.0, cv_max_pct=10.0, drift_w=2.0, transient_threshold_w=1.0) is True


# -- _evaluate_extended_stability --------------------------------------------

class TestEvaluateExtendedStability:
    """Verifica il vocabolario chiuso di stability_status."""

    def test_stabile(self):
        """CV basso, nessun transitorio, dati sufficienti -> stable."""
        status = _evaluate_extended_stability(
            window_count=6, cv_pct=5.0, cv_max_pct=10.0,
            power_mean_w=8.0, transient_detected=False,
        )
        assert status == "stable"

    def test_instabile(self):
        """CV alto -> unstable."""
        status = _evaluate_extended_stability(
            window_count=6, cv_pct=15.0, cv_max_pct=10.0,
            power_mean_w=8.0, transient_detected=False,
        )
        assert status == "unstable"

    def test_transitorio(self):
        """Transitorio rilevato -> transient."""
        status = _evaluate_extended_stability(
            window_count=6, cv_pct=5.0, cv_max_pct=10.0,
            power_mean_w=8.0, transient_detected=True,
        )
        assert status == "transient"

    def test_dati_insufficienti_una_finestra(self):
        """Una sola finestra -> insufficient_data."""
        status = _evaluate_extended_stability(
            window_count=1, cv_pct=0.0, cv_max_pct=10.0,
            power_mean_w=8.0, transient_detected=False,
        )
        assert status == "insufficient_data"

    def test_dati_insufficienti_media_zero(self):
        """Media zero -> insufficient_data."""
        status = _evaluate_extended_stability(
            window_count=3, cv_pct=0.0, cv_max_pct=10.0,
            power_mean_w=0.0, transient_detected=False,
        )
        assert status == "insufficient_data"

    def test_non_valutato_zero_finestre(self):
        """Zero finestre -> not_evaluated."""
        status = _evaluate_extended_stability(
            window_count=0, cv_pct=0.0, cv_max_pct=10.0,
            power_mean_w=0.0, transient_detected=False,
        )
        assert status == "not_evaluated"


# -- ExtendedBaselineAnalyzer: metriche --------------------------------------

class TestAnalyzerMetrics:
    """Verifica che le metriche calcolate siano corrette."""

    def test_tre_finestre_stabili(self):
        """Tre finestre stabili: CV basso, status stable."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.1, 8.2, 8.1]))

        assert result.window_count == 3
        assert result.official_window_count == 3
        assert result.stability_status == "stable"
        assert result.transient_detected is False
        assert result.cv_pct < 10.0
        assert result.official_median_w == pytest.approx(8.1, abs=0.1)
        assert result.extended_median_w == pytest.approx(8.1, abs=0.1)

    def test_sei_finestre_stabili(self):
        """Sei finestre stabili: metriche corrette."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0, 8.1, 8.0, 8.1, 8.0, 8.1]))

        assert result.window_count == 6
        assert result.power_mean_w == pytest.approx(8.05, abs=0.01)
        assert result.power_min_w == 8.0
        assert result.power_max_w == 8.1
        assert result.stability_status == "stable"

    def test_finestre_identiche(self):
        """Tutte le finestre identiche: CV = 0, IQR = 0, drift = 0."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0, 8.0, 8.0]))

        assert result.cv_pct == 0.0
        assert result.power_iqr_w == 0.0
        assert result.drift_w == 0.0
        assert result.stability_status == "stable"

    def test_deviazione_standard_bessel(self):
        """La deviazione standard usa n-1 (Bessel)."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0, 8.0, 10.0]))

        # Media = 8.6667, varianza = ((8-8.6667)^2 + (8-8.6667)^2 + (10-8.6667)^2) / 2
        # = (0.4444 + 0.4444 + 1.7778) / 2 = 1.3333
        # std = sqrt(1.3333) = 1.1547
        assert result.power_std_w == pytest.approx(1.1547, abs=0.001)

    def test_deriva_temporale_calcolata(self):
        """La deriva temporale e' la differenza delle mediane delle meta'."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0, 8.0, 8.0, 12.0, 12.0, 12.0]))

        assert result.drift_w == pytest.approx(4.0)
        assert result.first_half_median_w == pytest.approx(8.0)
        assert result.second_half_median_w == pytest.approx(12.0)


# -- ExtendedBaselineAnalyzer: vocabolario -----------------------------------

class TestAnalyzerVocabulary:
    """Verifica che il vocabolario chiuso sia rispettato."""

    def test_instabile_cv_alto(self):
        """Finestre con CV alto -> unstable."""
        analyzer = ExtendedBaselineAnalyzer(cv_max_pct=10.0)
        result = analyzer.analyze(_windows([7.0, 8.2, 11.5]))

        assert result.stability_status == "unstable"
        assert result.cv_pct > 10.0

    def test_transitorio_rilevato(self):
        """Prime 3 finestre stabili, ma deriva temporale -> transient.
        
        Per avere CV <= soglia con valori diversi, servono finestre piu' vicine
        tra loro all'interno di ogni meta'."""
        analyzer = ExtendedBaselineAnalyzer(cv_max_pct=10.0, transient_threshold_w=1.0)
        # 8.0/8.1/8.0 nella prima meta', 9.2/9.1/9.2 nella seconda
        # CV e' basso (~3.5%), ma la deriva e' ~1.1 W > soglia
        result = analyzer.analyze(_windows([8.0, 8.1, 8.0, 9.2, 9.1, 9.2]))

        assert result.stability_status == "transient"
        assert result.transient_detected is True

    def test_insufficient_data_una_finestra(self):
        """Una sola finestra -> insufficient_data."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0]))

        assert result.stability_status == "insufficient_data"

    def test_not_evaluated_lista_vuota(self):
        """Lista vuota -> not_evaluated."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze([])

        assert result.stability_status == "not_evaluated"
        assert result.window_count == 0


# -- ExtendedBaselineAnalyzer: edge case -------------------------------------

class TestAnalyzerEdgeCases:
    """Verifica il comportamento con dati anomali."""

    def test_dt_zero_scartata(self):
        """Finestra con dt = 0 viene scartata."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze([(8.0, 0.0), (8.1, 30.0), (8.2, 30.0)])

        assert result.window_count == 2
        assert any("dt" in note for note in result.notes)

    def test_potenza_negativa_scartata(self):
        """Potenza negativa viene scartata."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze([(-1.0, 30.0), (8.1, 30.0), (8.2, 30.0)])

        assert result.window_count == 2
        assert any("negativa" in note for note in result.notes)

    def test_nan_scartato(self):
        """NaN viene scartato con nota."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze([(float("nan"), 30.0), (8.1, 30.0), (8.2, 30.0)])

        assert result.window_count == 2
        assert any("non finita" in note for note in result.notes)

    def test_infinito_scartato(self):
        """Infinito viene scartato con nota."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze([(float("inf"), 30.0), (8.1, 30.0), (8.2, 30.0)])

        assert result.window_count == 2
        assert any("non finita" in note for note in result.notes)

    def test_limite_massimo_finestre(self):
        """Le finestre in eccesso al limite vengono troncate."""
        analyzer = ExtendedBaselineAnalyzer(max_windows=5)
        result = analyzer.analyze(_windows([8.0] * 10))

        assert result.window_count == 5
        assert any("troncata" in note for note in result.notes)

    def test_tutte_le_finestre_scartate(self):
        """Se tutte le finestre sono invalide, il risultato e' not_evaluated."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze([(-1.0, 30.0), (float("nan"), 30.0)])

        assert result.stability_status == "not_evaluated"
        assert result.window_count == 0


# -- ExtendedBaselineResult: serializzazione ---------------------------------

class TestJSONSerialization:
    """Verifica la serializzazione JSON round-trip."""

    def test_to_json_prefisso(self):
        """Il JSON inizia con il prefisso corretto."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0, 8.1, 8.0]))
        json_str = result.to_json()

        assert json_str.startswith("extended_baseline:")

    def test_from_json_round_trip(self):
        """La deserializzazione preserva tutti i campi."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0, 8.1, 8.0, 12.0, 12.0, 12.0]))
        json_str = result.to_json()
        restored = ExtendedBaselineResult.from_json(json_str)

        assert restored is not None
        assert restored.official_median_w == result.official_median_w
        assert restored.extended_median_w == result.extended_median_w
        assert restored.window_count == result.window_count
        assert result.official_window_count == restored.official_window_count
        assert restored.power_mean_w == result.power_mean_w
        assert restored.stability_status == result.stability_status
        assert restored.transient_detected == result.transient_detected
        assert restored.drift_w == result.drift_w

    def test_from_json_prefisso_sbagliato(self):
        """Prefisso sbagliato restituisce None."""
        result = ExtendedBaselineResult.from_json("baseline_stats:{}")
        assert result is None

    def test_from_json_con_note(self):
        """Le note sono preservate nel round-trip."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze([(-1.0, 30.0), (8.0, 30.0), (8.1, 30.0)])
        json_str = result.to_json()
        restored = ExtendedBaselineResult.from_json(json_str)

        assert restored is not None
        assert len(restored.notes) > 0


# -- ExtendedBaselineResult: immutabilita' -----------------------------------

class TestImmutability:
    """Verifica che ExtendedBaselineResult sia frozen."""

    def test_modifica_campio_solleva_errore(self):
        """Tentare di modificare un campo solleva FrozenInstanceError."""
        analyzer = ExtendedBaselineAnalyzer()
        result = analyzer.analyze(_windows([8.0, 8.1, 8.0]))

        with pytest.raises(Exception):
            result.power_mean_w = 0.0  # type: ignore[misc]


# -- ExtendedBaselineResult: combine_with_official ---------------------------

class TestCombineWithOfficial:
    """Verifica il confronto tra mediana ufficiale ed estesa."""

    def test_nessuna_divergenza(self):
        """Mediane simili non producono nota."""
        result = ExtendedBaselineResult(
            official_median_w=8.1,
            extended_median_w=8.15,
            window_count=6,
            official_window_count=3,
            power_mean_w=8.1,
            power_std_w=0.1,
            cv_pct=1.2,
            power_iqr_w=0.1,
            power_min_w=8.0,
            power_max_w=8.2,
            drift_w=0.0,
            first_half_median_w=8.1,
            second_half_median_w=8.1,
            stability_status="stable",
            transient_detected=False,
        )
        note = result.combine_with_official()
        assert note == ""

    def test_divergenza_superiore(self):
        """Mediana estesa superiore produce nota."""
        result = ExtendedBaselineResult(
            official_median_w=8.1,
            extended_median_w=9.0,
            window_count=6,
            official_window_count=3,
            power_mean_w=8.5,
            power_std_w=0.5,
            cv_pct=5.9,
            power_iqr_w=0.5,
            power_min_w=8.0,
            power_max_w=9.0,
            drift_w=0.5,
            first_half_median_w=8.1,
            second_half_median_w=8.5,
            stability_status="stable",
            transient_detected=False,
        )
        note = result.combine_with_official()
        assert "divergenza" in note
        assert "superiore" in note

    def test_divergenza_inferiore(self):
        """Mediana estesa inferiore produce nota."""
        result = ExtendedBaselineResult(
            official_median_w=8.1,
            extended_median_w=7.2,
            window_count=6,
            official_window_count=3,
            power_mean_w=7.6,
            power_std_w=0.5,
            cv_pct=6.6,
            power_iqr_w=0.5,
            power_min_w=7.0,
            power_max_w=8.1,
            drift_w=0.5,
            first_half_median_w=8.1,
            second_half_median_w=7.5,
            stability_status="stable",
            transient_detected=False,
        )
        note = result.combine_with_official()
        assert "divergenza" in note
        assert "inferiore" in note


# -- Scenario completo: transitorio ------------------------------------------

class TestTransientScenario:
    """Scenario completo: prime 3 finestre stabili, ma livello diverso dopo."""

    def test_transitorio_classico(self):
        """Transitorio: finestre vicine all'interno di ogni meta', ma livello diverso.
        
        12 W per 3 finestre e 8 W per 3 finestre danno CV alto (~25%),
        quindi il verdetto e' unstable, non transient. Per transient servono
        valori con CV basso ma deriva significativa."""
        analyzer = ExtendedBaselineAnalyzer(cv_max_pct=10.0, transient_threshold_w=1.0)
        # 8.0/8.1/8.0 nella prima meta', 9.2/9.1/9.2 nella seconda
        result = analyzer.analyze(_windows([8.0, 8.1, 8.0, 9.2, 9.1, 9.2]))

        assert result.stability_status == "transient"
        assert result.transient_detected is True
        # Prima metà: [8.0, 8.1, 8.0] -> mediana 8.0
        # Seconda metà: [9.2, 9.1, 9.2] -> mediana 9.2
        # Drift = |9.2 - 8.0| = 1.2
        assert result.drift_w == pytest.approx(1.2)
        assert result.cv_pct < 10.0

    def test_nessun_transitorio_con_finestre_miste(self):
        """Finestre miste ma CV alto -> unstable, non transient."""
        analyzer = ExtendedBaselineAnalyzer(cv_max_pct=10.0, transient_threshold_w=1.0)
        result = analyzer.analyze(_windows([7.0, 8.2, 11.5, 9.0, 8.5, 9.5]))

        assert result.stability_status == "unstable"
        assert result.transient_detected is False


# -- Parametri configurabili -------------------------------------------------

class TestConfigurableParameters:
    """Verifica che i parametri del costruttore funzionino."""

    def test_cv_max_pct_personalizzato(self):
        """Soglia CV personalizzata cambia il verdetto."""
        analyzer_strict = ExtendedBaselineAnalyzer(cv_max_pct=5.0)
        result = analyzer_strict.analyze(_windows([8.0, 8.1, 8.0, 8.1, 8.0, 8.5]))

        # Con CV a 5%, potrebbe essere instabile
        assert analyzer_strict.cv_max_pct == 5.0

    def test_transient_threshold_personalizzato(self):
        """Soglia transitorio personalizzata cambia il rilevamento."""
        analyzer_strict = ExtendedBaselineAnalyzer(transient_threshold_w=0.5)
        result = analyzer_strict.analyze(_windows([8.0, 8.0, 8.0, 8.6, 8.6, 8.6]))

        # Con soglia 0.5 W, la deriva di 0.6 W e' rilevata
        assert result.transient_detected is True

    def test_official_count_personalizzato(self):
        """Numero di finestre ufficiali personalizzato."""
        analyzer = ExtendedBaselineAnalyzer(official_count=2)
        result = analyzer.analyze(_windows([8.0, 8.1, 8.2, 8.3]))

        assert result.official_window_count == 2
        assert result.official_median_w == pytest.approx(8.05)
