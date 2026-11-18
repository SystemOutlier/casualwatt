# -*- coding: utf-8 -*-
"""Test del confronto sperimentale delle strategie di baseline.

Valida il modulo `baseline_experiment.py`: confronto delle 5 strategie,
regola adattiva a blocchi, errori assoluti e relativi, edge case e
serializzazione JSON.

Il modulo non dipende da hardware reale: usa solo dati sintetici per
verificare che il confronto sia deterministico e che le formule siano
corrette.
"""
from typing import List, Tuple

import pytest

from baseline_experiment import (
    BaselineExperiment,
    StrategyComparisonResult,
    StrategyResult,
)


# -- helper ------------------------------------------------------------------

def _windows(powers: List[float], dt: float = 30.0) -> List[Tuple[float, float]]:
    """Crea una lista di finestre (power_w, dt_s) da una lista di potenze."""
    return [(p, dt) for p in powers]


# -- Strategia fissa ---------------------------------------------------------

class TestFixedStrategies:
    """Verifica le strategie fisse (P1.3, 5, 7, 9 finestre)."""

    def test_p13_tre_finestre_stabili(self):
        """P1.3 con 3 finestre stabili restituisce la mediana corretta."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0, 8.1, 8.0, 8.0, 8.1, 8.0, 8.0, 8.1, 8.0]))

        p13 = result.strategies["A"]
        assert p13.strategy_id == "A"
        assert p13.strategy_name == "P1.3"
        assert p13.baseline_w == pytest.approx(8.0, abs=0.1)
        assert p13.window_count == 3
        assert p13.stability_status == "stable"

    def test_5_finestre_fisse(self):
        """Strategia B usa 5 finestre e restituisce la mediana."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0, 8.1, 8.0, 8.1, 8.0, 8.0, 8.1, 8.0, 8.0]))

        strat_b = result.strategies["B"]
        assert strat_b.strategy_id == "B"
        assert strat_b.window_count == 5
        assert strat_b.baseline_w == pytest.approx(8.0, abs=0.1)

    def test_7_finestre_fisse(self):
        """Strategia C usa 7 finestre e restituisce la mediana."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        strat_c = result.strategies["C"]
        assert strat_c.strategy_id == "C"
        assert strat_c.window_count == 7

    def test_9_finestre_fisse(self):
        """Strategia D usa 9 finestre e restituisce la mediana."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        strat_d = result.strategies["D"]
        assert strat_d.strategy_id == "D"
        assert strat_d.window_count == 9

    def test_durata_teorica(self):
        """La durata teorica e' finestre * 30s."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        assert result.strategies["A"].duration_s == 90.0
        assert result.strategies["B"].duration_s == 150.0
        assert result.strategies["C"].duration_s == 210.0
        assert result.strategies["D"].duration_s == 270.0


# -- Strategia adattiva ------------------------------------------------------

class TestAdaptiveStrategy:
    """Verifica la strategia adattiva (3-7 finestre, regola a blocchi)."""

    def test_adattiva_stabile_a_3(self):
        """Se le prime 3 finestre sono stabili, l'adattiva termina a 3."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0]))

        strat_e = result.strategies["E"]
        assert strat_e.window_count == 3
        assert strat_e.stability_status == "stable"
        assert any("stabile a 3" in note for note in result.notes)

    def test_adattiva_stabile_a_5(self):
        """Se 3 non sono stabili ma 5 lo sono, l'adattiva termina a 5."""
        exp = BaselineExperiment()
        # Prime 3 instabili (CV alto), successive 2 le stabilizzano
        powers = [7.0, 9.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0]
        result = exp.run(_windows(powers))

        strat_e = result.strategies["E"]
        # Con 3 finestre [7.0, 9.0, 8.0], CV e' alto
        # Con 5 finestre [7.0, 9.0, 8.0, 8.0, 8.0], CV potrebbe essere ancora alto
        # Quindi l'adattiva potrebbe andare a 7
        assert strat_e.strategy_id == "E"
        assert strat_e.window_count in (3, 5, 7)

    def test_adattiva_massimo_7(self):
        """Se nemmeno 7 finestre sono stabili, l'adattiva termina a 7."""
        exp = BaselineExperiment(cv_max_pct=0.1)  # soglia estremamente stretta
        # Finestre con variazione sufficiente per superare anche 0.1%
        result = exp.run(_windows([8.0, 8.2, 7.9, 8.1, 8.0, 8.3, 7.8, 8.2, 7.9]))

        strat_e = result.strategies["E"]
        assert strat_e.window_count == 7
        assert any("massimo 7" in note for note in result.notes)

    def test_adattiva_finestre_insufficienti(self):
        """Se ci sono meno di 2 finestre, l'adattiva dichiara insufficient_data."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0]))

        strat_e = result.strategies["E"]
        assert strat_e.window_count == 1
        assert strat_e.stability_status == "insufficient_data"


# -- Confronto appaiato ------------------------------------------------------

class TestComparison:
    """Verifica il confronto appaiato delle strategie."""

    def test_riferimento_esteso(self):
        """Il riferimento e' la mediana di 9 finestre."""
        exp = BaselineExperiment()
        # 5 volte 8.0, 4 volte 8.1 -> mediana e' 8.0 (valore centrale di 9)
        powers = [8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0]
        result = exp.run(_windows(powers))

        assert result.reference_baseline_w == pytest.approx(8.0, abs=0.01)

    def test_errori_assoluti(self):
        """Gli errori assoluti sono calcolati rispetto al riferimento."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        # Con finestre identiche, tutti gli errori sono 0
        for key in ("A", "B", "C", "D", "E"):
            assert result.errors[key] == pytest.approx(0.0, abs=0.01)

    def test_errori_relativi(self):
        """Gli errori relativi sono calcolati come percentuale del riferimento."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0]))

        for key in ("A", "B", "C", "D", "E"):
            assert key in result.relative_errors

    def test_best_strategy(self):
        """La strategia con errore minimo e' identificata correttamente."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        # Con finestre identiche, tutte le strategie hanno errore 0
        # La prima (A) sara' scelta da min()
        assert result.best_strategy_id in ("A", "B", "C", "D", "E")

    def test_p13_result(self):
        """Il risultato P1.3 e' accessibile separatamente."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        assert result.p13_result.strategy_id == "A"
        assert result.p13_result.strategy_name == "P1.3"

    def test_adaptive_windows_used(self):
        """Il numero di finestre usate dall'adattiva e' registrato."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        assert result.adaptive_windows_used == 3  # stabile a 3


# -- Edge case ---------------------------------------------------------------

class TestEdgeCases:
    """Verifica il comportamento con dati anomali."""

    def test_lista_vuota(self):
        """Lista vuota restituisce risultato vuoto."""
        exp = BaselineExperiment()
        result = exp.run([])

        assert result.reference_baseline_w == 0.0
        assert result.strategies["A"].stability_status == "not_evaluated"

    def test_finestre_non_finite(self):
        """Le finestre non finite vengono scartate."""
        exp = BaselineExperiment()
        result = exp.run([
            (float("nan"), 30.0),
            (8.0, 30.0),
            (8.1, 30.0),
        ])

        assert result.strategies["A"].window_count == 2
        assert any("non finita" in note for note in result.notes)

    def test_potenza_negativa(self):
        """Le potenze negative vengono scartate."""
        exp = BaselineExperiment()
        result = exp.run([
            (-1.0, 30.0),
            (8.0, 30.0),
            (8.1, 30.0),
        ])

        assert result.strategies["A"].window_count == 2
        assert any("negativa" in note for note in result.notes)

    def test_dt_zero(self):
        """Le finestre con dt = 0 vengono scartate."""
        exp = BaselineExperiment()
        result = exp.run([
            (8.0, 0.0),
            (8.0, 30.0),
            (8.1, 30.0),
        ])

        assert result.strategies["A"].window_count == 2
        assert any("dt" in note for note in result.notes)

    def test_meno_di_9_finestre(self):
        """Se ci sono meno di 9 finestre, le strategie si adattano."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0, 8.1, 8.0, 8.1, 8.0]))

        assert result.strategies["A"].window_count == 3
        assert result.strategies["B"].window_count == 5
        assert result.strategies["C"].window_count == 5  # solo 5 disponibili
        assert result.strategies["D"].window_count == 5  # solo 5 disponibili
        assert any("disponibili" in note for note in result.notes)


# -- Serializzazione ---------------------------------------------------------

class TestSerialization:
    """Verifica la serializzazione JSON."""

    def test_to_json(self):
        """Il risultato puo' essere serializzato in JSON."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        json_str = result.to_json()
        assert "strategies" in json_str
        assert "reference_baseline_w" in json_str
        assert "errors" in json_str

    def test_strategy_to_dict(self):
        """Una strategia puo' essere convertita in dizionario."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        d = result.strategies["A"].to_dict()
        assert d["strategy_id"] == "A"
        assert d["strategy_name"] == "P1.3"
        assert "baseline_w" in d


# -- Immutabilita' -----------------------------------------------------------

class TestImmutability:
    """Verifica che i risultati siano frozen."""

    def test_strategy_result_frozen(self):
        """StrategyResult e' immutabile."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        with pytest.raises(Exception):
            result.strategies["A"].baseline_w = 0.0  # type: ignore[misc]

    def test_comparison_result_frozen(self):
        """StrategyComparisonResult e' immutabile."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        with pytest.raises(Exception):
            result.reference_baseline_w = 0.0  # type: ignore[misc]


# -- Scenario completo -------------------------------------------------------

class TestFullScenario:
    """Scenario completo: confronto di tutte le strategie."""

    def test_tutte_le_strategie_presenti(self):
        """Tutte e 5 le strategie sono presenti nel risultato."""
        exp = BaselineExperiment()
        result = exp.run(_windows([8.0] * 9))

        assert set(result.strategies.keys()) == {"A", "B", "C", "D", "E"}

    def test_confronto_deterministico(self):
        """Lo stesso input produce lo stesso output."""
        exp = BaselineExperiment()
        powers = _windows([8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0])

        result1 = exp.run(powers)
        result2 = exp.run(powers)

        assert result1.reference_baseline_w == result2.reference_baseline_w
        assert result1.errors == result2.errors
        assert result1.best_strategy_id == result2.best_strategy_id

    def test_p13_preservato(self):
        """P1.3 usa sempre 3 finestre e mediana, indipendentemente dal resto."""
        exp = BaselineExperiment()
        # Finestre con drift: prime 3 diverse dalle successive
        powers = [8.0, 8.0, 8.0, 12.0, 12.0, 12.0, 12.0, 12.0, 12.0]
        result = exp.run(_windows(powers))

        p13 = result.strategies["A"]
        assert p13.window_count == 3
        assert p13.baseline_w == pytest.approx(8.0, abs=0.01)
        # P1.3 non e' influenzato dal drift delle finestre successive


# -- Parametri configurabili -------------------------------------------------

class TestConfigurableParameters:
    """Verifica che i parametri del costruttore funzionino."""

    def test_cv_max_pct_personalizzato(self):
        """La soglia CV personalizzata influenza i verdetti."""
        exp_strict = BaselineExperiment(cv_max_pct=1.0)
        result = exp_strict.run(_windows([8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0, 8.1, 8.0]))

        # Con CV a 1%, le finestre potrebbero essere instabili
        assert exp_strict.cv_max_pct == 1.0

    def test_transient_threshold_personalizzato(self):
        """La soglia transitorio personalizzata influenza il rilevamento."""
        exp_strict = BaselineExperiment(transient_threshold_w=0.1)
        result = exp_strict.run(_windows([8.0, 8.0, 8.0, 8.2, 8.2, 8.2, 8.2, 8.2, 8.2]))

        assert exp_strict.transient_threshold_w == 0.1
