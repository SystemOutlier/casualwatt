# -*- coding: utf-8 -*-
"""Confronto sperimentale delle strategie di baseline.

Modulo di sola analisi (come `extended_baseline.py`, `surface_fit.py`,
`geometry.py`, `control_gate.py`), non di acquisizione: riceve le potenze
delle finestre come input e restituisce i risultati delle strategie
confrontate. L'acquisizione resta responsabilita' di `EnergySession`.

Il modulo implementa il protocollo sperimentale di revisione P1.3:
- Strategia A: P1.3 ufficiale (3 finestre, mediana)
- Strategia B: 5 finestre fisse (mediana)
- Strategia C: 7 finestre fisse (mediana)
- Strategia D: 9 finestre fisse (mediana)
- Strategia E: Adattiva 3-7 finestre (blocco di 3, poi 5, poi 7)

Le strategie sono applicate alla stessa sequenza di acquisizione per
confronto appaiato. Il modulo non modifica i dati originali e non
e' chiamato dal runner di misura.

La dataclass `StrategyComparisonResult` e' immutabile (`frozen=True`)
per garantire che i risultati una volta calcolati non siano modificati.

Il modulo non dipende da hardware reale: usa solo dati sintetici per
verificare che le formule siano corrette e che il confronto sia
deterministico.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from statistics import median as _median
from typing import Dict, List, Optional, Tuple

from extended_baseline import (
    ExtendedBaselineAnalyzer,
    ExtendedBaselineResult,
    _compute_drift,
    _detect_transient,
    _evaluate_extended_stability,
    _is_finite,
)


@dataclass(frozen=True)
class StrategyResult:
    """Risultato immutabile di una singola strategia di baseline.

    Campi:
        strategy_id: identificatore della strategia (A, B, C, D, E).
        strategy_name: nome descrittivo (P1.3, 5 fisse, 7 fisse, 9 fisse, adattiva).
        baseline_w: stima della baseline [W].
        window_count: numero di finestre usate.
        duration_s: durata teorica minima delle finestre [s].
        cv_pct: coefficiente di variazione delle finestre usate.
        drift_w: deriva temporale delle finestre usate [W].
        stability_status: stato di stabilita' della strategia.
        transient_detected: True se transitorio rilevato.
        notes: dichiarazioni diagnostiche.
    """

    strategy_id: str
    strategy_name: str
    baseline_w: float
    window_count: int
    duration_s: float
    cv_pct: float
    drift_w: float
    stability_status: str
    transient_detected: bool
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        """Converte il risultato in un dizionario serializzabile."""
        return {
            "strategy_id": self.strategy_id,
            "strategy_name": self.strategy_name,
            "baseline_w": round(self.baseline_w, 4),
            "window_count": self.window_count,
            "duration_s": self.duration_s,
            "cv_pct": round(self.cv_pct, 4),
            "drift_w": round(self.drift_w, 4),
            "stability_status": self.stability_status,
            "transient_detected": self.transient_detected,
            "notes": self.notes,
        }


@dataclass(frozen=True)
class StrategyComparisonResult:
    """Risultato immutabile del confronto delle strategie.

    Campi:
        strategies: dizionario dei risultati per strategia (A-E).
        reference_baseline_w: baseline di riferimento (9 finestre, mediana).
        errors: dizionario degli errori assoluti rispetto al riferimento [W].
        relative_errors: dizionario degli errori relativi rispetto al riferimento [%].
        best_strategy_id: strategia con errore assoluto minimo.
        p13_result: risultato della strategia P1.3 (riferimento ufficiale).
        adaptive_windows_used: numero di finestre usate dalla strategia adattiva.
        notes: dichiarazioni diagnostiche del confronto.
    """

    strategies: Dict[str, StrategyResult]
    reference_baseline_w: float
    errors: Dict[str, float]
    relative_errors: Dict[str, float]
    best_strategy_id: str
    p13_result: StrategyResult
    adaptive_windows_used: int
    notes: List[str] = field(default_factory=list)

    def to_json(self) -> str:
        """Serializza il confronto in JSON compatto."""
        data = {
            "strategies": {k: v.to_dict() for k, v in self.strategies.items()},
            "reference_baseline_w": round(self.reference_baseline_w, 4),
            "errors": {k: round(v, 4) for k, v in self.errors.items()},
            "relative_errors": {k: round(v, 4) for k, v in self.relative_errors.items()},
            "best_strategy_id": self.best_strategy_id,
            "p13_result": self.p13_result.to_dict(),
            "adaptive_windows_used": self.adaptive_windows_used,
        }
        if self.notes:
            data["notes"] = self.notes
        return json.dumps(data, separators=(",", ":"), indent=2)


class BaselineExperiment:
    """Confronto sperimentale delle strategie di baseline.

    Applica le cinque strategie alla stessa sequenza di acquisizione
    e restituisce i risultati confrontati con il riferimento esteso
    (9 finestre, mediana).

    La strategia adattiva (E) usa la regola a blocchi:
    1. Acquisisce le prime 3 finestre.
    2. Valuta stabilita' statistica e temporale.
    3. Se i criteri sono soddisfatti, termina.
    4. Altrimenti acquisisce altre 2 finestre (totale 5).
    5. Rivaluta.
    6. Se necessario, acquisisce altre 2 finestre (totale 7).
    7. Raggiunto il massimo, termina con classificazione diagnostica.

    I criteri di stabilita' sono configurabili:
    - cv_max_pct: soglia massima del CV (default 10%).
    - transient_threshold_w: soglia di deriva temporale (default 1.0 W).
    """

    def __init__(
        self,
        cv_max_pct: float = 10.0,
        transient_threshold_w: float = 1.0,
    ) -> None:
        """Inizializza l'esperimento con i parametri di configurazione.

        Input:
            cv_max_pct: soglia massima del CV per considerare la baseline stabile.
            transient_threshold_w: soglia di deriva temporale per rilevare
                il transitorio.
        """
        self.cv_max_pct = cv_max_pct
        self.transient_threshold_w = transient_threshold_w
        self._analyzer = ExtendedBaselineAnalyzer(
            cv_max_pct=cv_max_pct,
            transient_threshold_w=transient_threshold_w,
        )

    def run(
        self,
        powers: List[Tuple[float, float]],
    ) -> StrategyComparisonResult:
        """Esegue il confronto delle strategie sulla sequenza fornita.

        Input:
            powers: lista di tuple (power_w, dt_s). Le finestre con dt <= 0
                o potenza negativa vengono scartate con dichiarazione.
                La sequenza deve contenere almeno 9 finestre per il confronto
                completo; se ne contiene meno, le strategie che richiedono
                piu' finestre saranno classificate come insufficient_data.

        Restituisce:
            Istanza immutabile di StrategyComparisonResult con tutti i
            risultati confrontati.
        """
        notes: List[str] = []

        # Filtra finestre non valide
        valid_powers: List[Tuple[float, float]] = []
        for power_w, dt_s in powers:
            if not _is_finite(power_w):
                notes.append(f"finestra scartata: potenza non finita ({power_w})")
                continue
            if not _is_finite(dt_s):
                notes.append(f"finestra scartata: dt non finito ({dt_s})")
                continue
            if dt_s <= 0:
                notes.append(f"finestra scartata: dt={dt_s:.3f} s <= 0")
                continue
            if power_w < 0:
                notes.append(f"finestra scartata: potenza negativa ({power_w:.3f} W)")
                continue
            valid_powers.append((power_w, dt_s))

        if not valid_powers:
            return self._empty_result(notes)

        power_values = [p for p, _ in valid_powers]
        window_duration = 30.0  # durata teorica minima per finestra

        # Riferimento esteso: mediana di tutte le finestre valide (max 9)
        ref_count = min(len(power_values), 9)
        ref_powers = power_values[:ref_count]
        reference_baseline_w = _median(ref_powers)

        # Strategia A: P1.3 (3 finestre, mediana)
        strat_a = self._strategy_fixed(
            "A", "P1.3", valid_powers, 3, window_duration, notes
        )

        # Strategia B: 5 finestre fisse
        strat_b = self._strategy_fixed(
            "B", "5 fisse", valid_powers, 5, window_duration, notes
        )

        # Strategia C: 7 finestre fisse
        strat_c = self._strategy_fixed(
            "C", "7 fisse", valid_powers, 7, window_duration, notes
        )

        # Strategia D: 9 finestre fisse
        strat_d = self._strategy_fixed(
            "D", "9 fisse", valid_powers, 9, window_duration, notes
        )

        # Strategia E: Adattiva 3-7 finestre
        strat_e = self._strategy_adaptive(valid_powers, window_duration, notes)

        strategies = {
            "A": strat_a,
            "B": strat_b,
            "C": strat_c,
            "D": strat_d,
            "E": strat_e,
        }

        # Errori assoluti e relativi rispetto al riferimento
        errors: Dict[str, float] = {}
        relative_errors: Dict[str, float] = {}
        for key, strat in strategies.items():
            abs_err = abs(strat.baseline_w - reference_baseline_w)
            errors[key] = abs_err
            if reference_baseline_w != 0.0:
                rel_err = (abs_err / reference_baseline_w) * 100.0
            else:
                rel_err = float("inf") if abs_err > 0 else 0.0
            relative_errors[key] = rel_err

        # Strategia con errore minimo
        best_strategy_id = min(errors, key=errors.get)

        return StrategyComparisonResult(
            strategies=strategies,
            reference_baseline_w=round(reference_baseline_w, 4),
            errors=errors,
            relative_errors=relative_errors,
            best_strategy_id=best_strategy_id,
            p13_result=strat_a,
            adaptive_windows_used=strat_e.window_count,
            notes=notes,
        )

    def _strategy_fixed(
        self,
        strategy_id: str,
        strategy_name: str,
        valid_powers: List[Tuple[float, float]],
        count: int,
        window_duration: float,
        notes: List[str],
    ) -> StrategyResult:
        """Applica una strategia fissa (N finestre, mediana).

        Se le finestre valide sono meno di N, la strategia usa quelle
        disponibili e viene classificata come insufficient_data se < 2.
        """
        actual_count = min(len(valid_powers), count)
        if actual_count < count:
            notes.append(
                f"Strategia {strategy_id}: solo {actual_count} finestre "
                f"disponibili su {count} richieste"
            )

        powers = [p for p, _ in valid_powers[:actual_count]]
        baseline_w = _median(powers) if powers else 0.0

        # Calcola metriche sulle finestre usate
        cv_pct, drift_w, stability_status, transient_detected = self._compute_metrics(
            powers
        )

        return StrategyResult(
            strategy_id=strategy_id,
            strategy_name=strategy_name,
            baseline_w=round(baseline_w, 4),
            window_count=actual_count,
            duration_s=actual_count * window_duration,
            cv_pct=round(cv_pct, 4),
            drift_w=round(drift_w, 4),
            stability_status=stability_status,
            transient_detected=transient_detected,
        )

    def _strategy_adaptive(
        self,
        valid_powers: List[Tuple[float, float]],
        window_duration: float,
        notes: List[str],
    ) -> StrategyResult:
        """Applica la strategia adattiva (3-7 finestre, regola a blocchi).

        La regola e':
        1. Valuta le prime 3 finestre.
        2. Se stabili (CV <= soglia, nessun transitorio), termina.
        3. Altrimenti valuta 5 finestre.
        4. Se stabili, termina.
        5. Altrimenti valuta 7 finestre (massimo).
        6. Termina con classificazione diagnostica.
        """
        blocks = [3, 5, 7]
        powers = [p for p, _ in valid_powers]

        for block_size in blocks:
            if block_size > len(powers):
                block_size = len(powers)
                notes.append(
                    f"Adattiva: solo {block_size} finestre disponibili "
                    f"(richieste {block_size})"
                )

            block_powers = powers[:block_size]
            cv_pct, drift_w, stability_status, transient_detected = (
                self._compute_metrics(block_powers)
            )

            if stability_status == "stable":
                baseline_w = _median(block_powers)
                notes.append(f"Adattiva: stabile a {block_size} finestre")
                return StrategyResult(
                    strategy_id="E",
                    strategy_name="adattiva",
                    baseline_w=round(baseline_w, 4),
                    window_count=block_size,
                    duration_s=block_size * window_duration,
                    cv_pct=round(cv_pct, 4),
                    drift_w=round(drift_w, 4),
                    stability_status=stability_status,
                    transient_detected=transient_detected,
                )

        # Massimo raggiunto senza stabilita'
        final_count = min(len(powers), 7)
        final_powers = powers[:final_count]
        cv_pct, drift_w, stability_status, transient_detected = self._compute_metrics(
            final_powers
        )
        baseline_w = _median(final_powers)
        notes.append(
            f"Adattiva: massimo {final_count} finestre, "
            f"stabilita'={stability_status}"
        )
        return StrategyResult(
            strategy_id="E",
            strategy_name="adattiva",
            baseline_w=round(baseline_w, 4),
            window_count=final_count,
            duration_s=final_count * window_duration,
            cv_pct=round(cv_pct, 4),
            drift_w=round(drift_w, 4),
            stability_status=stability_status,
            transient_detected=transient_detected,
        )

    def _compute_metrics(
        self, powers: List[float]
    ) -> Tuple[float, float, str, bool]:
        """Calcola le metriche per un insieme di finestre.

        Restituisce:
            Tuple (cv_pct, drift_w, stability_status, transient_detected).
        """
        if not powers:
            return 0.0, 0.0, "not_evaluated", False

        if len(powers) < 2:
            return 0.0, 0.0, "insufficient_data", False

        power_mean_w = sum(powers) / len(powers)

        if power_mean_w == 0.0:
            return 0.0, 0.0, "insufficient_data", False

        # Deviazione standard campione (n-1, Bessel)
        variance = sum((p - power_mean_w) ** 2 for p in powers) / (len(powers) - 1)
        power_std_w = math.sqrt(variance)

        # CV in percentuale
        cv_pct = (power_std_w / power_mean_w) * 100.0

        # Deriva temporale
        drift_w, _, _ = _compute_drift(powers)

        # Rilevamento transitorio
        transient_detected = _detect_transient(
            cv_pct=cv_pct,
            cv_max_pct=self.cv_max_pct,
            drift_w=drift_w,
            transient_threshold_w=self.transient_threshold_w,
        )

        # Valuta stabilità
        stability_status = _evaluate_extended_stability(
            window_count=len(powers),
            cv_pct=cv_pct,
            cv_max_pct=self.cv_max_pct,
            power_mean_w=power_mean_w,
            transient_detected=transient_detected,
        )

        return cv_pct, drift_w, stability_status, transient_detected

    def _empty_result(self, notes: List[str]) -> StrategyComparisonResult:
        """Restituisce un risultato vuoto quando nessuna finestra e' valida."""
        empty_strat = StrategyResult(
            strategy_id="A",
            strategy_name="P1.3",
            baseline_w=0.0,
            window_count=0,
            duration_s=0.0,
            cv_pct=0.0,
            drift_w=0.0,
            stability_status="not_evaluated",
            transient_detected=False,
            notes=notes or ["nessuna finestra valida"],
        )
        strategies = {
            "A": empty_strat,
            "B": replace(empty_strat, strategy_id="B", strategy_name="5 fisse"),
            "C": replace(empty_strat, strategy_id="C", strategy_name="7 fisse"),
            "D": replace(empty_strat, strategy_id="D", strategy_name="9 fisse"),
            "E": replace(empty_strat, strategy_id="E", strategy_name="adattiva"),
        }
        return StrategyComparisonResult(
            strategies=strategies,
            reference_baseline_w=0.0,
            errors={"A": 0.0, "B": 0.0, "C": 0.0, "D": 0.0, "E": 0.0},
            relative_errors={"A": 0.0, "B": 0.0, "C": 0.0, "D": 0.0, "E": 0.0},
            best_strategy_id="A",
            p13_result=empty_strat,
            adaptive_windows_used=0,
            notes=notes,
        )
