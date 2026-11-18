# -*- coding: utf-8 -*-
"""Diagnostica estesa della baseline idle.

Modulo di sola analisi (come `surface_fit.py`, `geometry.py`, `control_gate.py`,
`baseline_statistics.py`), non di acquisizione: riceve le potenze delle finestre
come input e restituisce le statistiche calcolate. L'acquisizione resta
responsabilita' di `EnergySession` e del gate P4.4.

La diagnostica estesa e' un livello separato dalla calibrazione ufficiale P1.3:
- La baseline ufficiale resta la mediana delle prime 3 finestre (P1.3 congelato).
- La diagnostica estesa studia stabilita' statistica, rappresentativita' e
  rilevamento di interferenze su un insieme piu' ampio di finestre.
- Il modulo non e' chiamato dal runner di misura; e' un tool di analisi che
  riceve dati e restituisce risultati.

La dataclass `ExtendedBaselineResult` e' immutabile (`frozen=True`) per garantire
che le statistiche una volta calcolate non siano modificate.

Vocabolario chiuso per `stability_status`:
- `stable`: CV ≤ soglia, ≥ 2 finestre valide, nessuna deriva temporale significativa
- `unstable`: CV > soglia
- `transient`: CV ≤ soglia ma deriva temporale significativa (stazionarieta'
  temporale violata)
- `insufficient_data`: < 2 finestre o media = 0
- `not_evaluated`: lista vuota

Le formule sono:
- CV = (std_campione / media) × 100, dove std_campione usa n-1 (Bessel)
- IQR = Q3 - Q1 (percentili al 25° e 75°)
- Drift temporale: |mediana(prima_meta') - mediana(seconda_meta')|
- Rilevamento transitorio: CV ≤ soglia ma drift > soglia (default 1.0 W)
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from statistics import median as _median
from typing import List, Optional, Tuple

# Import opzionale di BaselineStatistics per compatibilita'
try:
    from baseline_statistics import BaselineStatistics
except ImportError:
    BaselineStatistics = None  # type: ignore[assignment,misc]


@dataclass(frozen=True)
class ExtendedBaselineResult:
    """Risultato immutabile della diagnostica estesa della baseline.

    Campi:
        official_median_w: baseline ufficiale P1.3, mediana delle prime 3 finestre [W].
        extended_median_w: mediana su tutte le finestre valide [W].
        window_count: numero totale di finestre valide usate per il calcolo.
        official_window_count: numero di finestre ufficiali (sempre 3).
        power_mean_w: media aritmetica delle potenze [W].
        power_std_w: deviazione standard campione (n-1, Bessel) [W].
        cv_pct: coefficiente di variazione in percentuale.
        power_iqr_w: dispersione interquartile Q3 - Q1 [W].
        power_min_w: potenza minima osservata [W].
        power_max_w: potenza massima osservata [W].
        drift_w: deriva temporale, |mediana(prima_meta') - mediana(seconda_meta')| [W].
        first_half_median_w: mediana della prima meta' delle finestre [W].
        second_half_median_w: mediana della seconda meta' delle finestre [W].
        stability_status: uno dei cinque token chiusi:
            `stable`, `unstable`, `transient`, `insufficient_data`, `not_evaluated`.
        transient_detected: True se la stazionarieta' temporale e' violata.
        notes: dichiarazioni diagnostiche (es. finestre scartate, ragioni).
    """

    official_median_w: float
    extended_median_w: float
    window_count: int
    official_window_count: int
    power_mean_w: float
    power_std_w: float
    cv_pct: float
    power_iqr_w: float
    power_min_w: float
    power_max_w: float
    drift_w: float
    first_half_median_w: float
    second_half_median_w: float
    stability_status: str
    transient_detected: bool
    notes: List[str] = field(default_factory=list)

    # -- serializzazione -----------------------------------------------------

    def to_json(self) -> str:
        """Serializza in JSON compatto per il campo `notes` del runner.

        Il formato e' una stringa JSON con chiave strutturata per facilitare
        l'estrazione: `extended_baseline:{...}`.
        """
        data = {
            "official_median_w": self.official_median_w,
            "extended_median_w": self.extended_median_w,
            "window_count": self.window_count,
            "official_window_count": self.official_window_count,
            "power_mean_w": self.power_mean_w,
            "power_std_w": self.power_std_w,
            "cv_pct": self.cv_pct,
            "power_iqr_w": self.power_iqr_w,
            "power_min_w": self.power_min_w,
            "power_max_w": self.power_max_w,
            "drift_w": self.drift_w,
            "first_half_median_w": self.first_half_median_w,
            "second_half_median_w": self.second_half_median_w,
            "stability_status": self.stability_status,
            "transient_detected": self.transient_detected,
        }
        if self.notes:
            data["notes"] = self.notes
        return "extended_baseline:" + json.dumps(data, separators=(",", ":"))

    @classmethod
    def from_json(cls, json_str: str) -> Optional[ExtendedBaselineResult]:
        """Deserializza da una stringa JSON prodotta da `to_json()`.

        Restituisce None se la stringa non inizia con `extended_baseline:`.
        """
        if not json_str.startswith("extended_baseline:"):
            return None
        data = json.loads(json_str[len("extended_baseline:"):])
        return cls(
            official_median_w=data["official_median_w"],
            extended_median_w=data["extended_median_w"],
            window_count=data["window_count"],
            official_window_count=data["official_window_count"],
            power_mean_w=data["power_mean_w"],
            power_std_w=data["power_std_w"],
            cv_pct=data["cv_pct"],
            power_iqr_w=data["power_iqr_w"],
            power_min_w=data["power_min_w"],
            power_max_w=data["power_max_w"],
            drift_w=data["drift_w"],
            first_half_median_w=data["first_half_median_w"],
            second_half_median_w=data["second_half_median_w"],
            stability_status=data["stability_status"],
            transient_detected=data["transient_detected"],
            notes=data.get("notes", []),
        )

    def combine_with_official(self) -> str:
        """Confronta la mediana ufficiale con quella estesa e produce una nota.

        Restituisce una stringa vuota se le mediane coincidono entro 0.1 W,
        altrimenti una nota che dichiara la divergenza.
        """
        diff = abs(self.official_median_w - self.extended_median_w)
        if diff <= 0.1:
            return ""
        direction = "superiore" if self.extended_median_w > self.official_median_w else "inferiore"
        return (
            f"divergenza: mediana estesa ({self.extended_median_w:.2f} W) "
            f"{direction} di {diff:.2f} W rispetto all'ufficiale ({self.official_median_w:.2f} W)"
        )


class ExtendedBaselineAnalyzer:
    """Analizzatore della diagnostica estesa della baseline.

    Riceve le finestre (potenza, durata), separa le finestre ufficiali dal resto,
    calcola tutte le metriche diagnostiche e valuta la stabilita' con il
    vocabolario esteso che include `transient`.

    La regola di arresto e' configurabile: il numero massimo di finestre
    (`max_windows`, default 9) e la soglia CV (`cv_max_pct`, default 10.0)
    sono parametri del costruttore, non costanti globali.
    """

    def __init__(
        self,
        official_count: int = 3,
        max_windows: int = 9,
        cv_max_pct: float = 10.0,
        transient_threshold_w: float = 1.0,
    ) -> None:
        """Inizializza l'analizzatore con i parametri di configurazione.

        Input:
            official_count: numero di finestre ufficiali P1.3 (default 3).
            max_windows: numero massimo di finestre totali (default 9).
            cv_max_pct: soglia massima del CV per considerare la baseline stabile
                (default 10%, coerente con la regola "soglie congelate prima
                dei dati").
            transient_threshold_w: soglia di deriva temporale per rilevare
                il transitorio (default 1.0 W).
        """
        self.official_count = official_count
        self.max_windows = max_windows
        self.cv_max_pct = cv_max_pct
        self.transient_threshold_w = transient_threshold_w

    def analyze(
        self,
        powers: List[Tuple[float, float]],
    ) -> ExtendedBaselineResult:
        """Calcola la diagnostica estesa da finestre con potenza e durata.

        Input:
            powers: lista di tuple (power_w, dt_s). Le finestre con dt ≤ 0
                o potenza negativa vengono scartate con dichiarazione.
                Le prime `official_count` finestre sono considerate ufficiali P1.3.

        Restituisce:
            Istanza immutabile di ExtendedBaselineResult con tutte le metriche
            calcolate e lo stability_status valutato.
        """
        notes: List[str] = []

        # Filtra finestre non valide, inclusi valori non finiti
        valid_powers: List[Tuple[float, float]] = []
        for power_w, dt_s in powers:
            if not _is_finite(power_w):
                notes.append(f"finestra scartata: potenza non finita ({power_w})")
                continue
            if not _is_finite(dt_s):
                notes.append(f"finestra scartata: dt non finito ({dt_s})")
                continue
            if dt_s <= 0:
                notes.append(f"finestra scartata: dt={dt_s:.3f} s ≤ 0")
                continue
            if power_w < 0:
                notes.append(f"finestra scartata: potenza negativa ({power_w:.3f} W)")
                continue
            valid_powers.append((power_w, dt_s))

        # Limita al numero massimo di finestre
        if len(valid_powers) > self.max_windows:
            excess = len(valid_powers) - self.max_windows
            notes.append(f"{excess} finestra(e) in eccesso troncata(e) al limite {self.max_windows}")
            valid_powers = valid_powers[: self.max_windows]

        if not valid_powers:
            return ExtendedBaselineResult(
                official_median_w=0.0,
                extended_median_w=0.0,
                window_count=0,
                official_window_count=self.official_count,
                power_mean_w=0.0,
                power_std_w=0.0,
                cv_pct=0.0,
                power_iqr_w=0.0,
                power_min_w=0.0,
                power_max_w=0.0,
                drift_w=0.0,
                first_half_median_w=0.0,
                second_half_median_w=0.0,
                stability_status="not_evaluated",
                transient_detected=False,
                notes=notes or ["nessuna finestra valida"],
            )

        power_values = [p for p, _ in valid_powers]
        window_count = len(power_values)

        # Baseline ufficiale P1.3: mediana delle prime N finestre
        official_powers = power_values[: self.official_count]
        official_median_w = _median(official_powers) if official_powers else 0.0

        # Statistiche estese su tutte le finestre
        power_mean_w = sum(power_values) / window_count

        if power_mean_w == 0.0:
            return ExtendedBaselineResult(
                official_median_w=round(official_median_w, 4),
                extended_median_w=0.0,
                window_count=window_count,
                official_window_count=self.official_count,
                power_mean_w=0.0,
                power_std_w=0.0,
                cv_pct=0.0,
                power_iqr_w=0.0,
                power_min_w=0.0,
                power_max_w=0.0,
                drift_w=0.0,
                first_half_median_w=0.0,
                second_half_median_w=0.0,
                stability_status="insufficient_data",
                transient_detected=False,
                notes=notes + ["media delle potenze = 0 W: CV non calcolabile"],
            )

        # Deviazione standard campione (n-1, Bessel)
        if window_count < 2:
            power_std_w = 0.0
        else:
            variance = sum((p - power_mean_w) ** 2 for p in power_values) / (window_count - 1)
            power_std_w = math.sqrt(variance)

        # CV in percentuale
        cv_pct = (power_std_w / power_mean_w) * 100.0

        # Mediana estesa
        extended_median_w = _median(power_values)

        # IQR (Q3 - Q1)
        power_iqr_w = _compute_iqr(power_values)

        # Min e Max
        power_min_w = min(power_values)
        power_max_w = max(power_values)

        # Deriva temporale: mediana prima meta' vs seconda meta'
        drift_w, first_half_median_w, second_half_median_w = _compute_drift(power_values)

        # Rilevamento transitorio
        transient_detected = _detect_transient(
            cv_pct=cv_pct,
            cv_max_pct=self.cv_max_pct,
            drift_w=drift_w,
            transient_threshold_w=self.transient_threshold_w,
        )

        # Valuta stabilità estesa
        stability_status = _evaluate_extended_stability(
            window_count=window_count,
            cv_pct=cv_pct,
            cv_max_pct=self.cv_max_pct,
            power_mean_w=power_mean_w,
            transient_detected=transient_detected,
        )

        return ExtendedBaselineResult(
            official_median_w=round(official_median_w, 4),
            extended_median_w=round(extended_median_w, 4),
            window_count=window_count,
            official_window_count=self.official_count,
            power_mean_w=round(power_mean_w, 4),
            power_std_w=round(power_std_w, 4),
            cv_pct=round(cv_pct, 4),
            power_iqr_w=round(power_iqr_w, 4),
            power_min_w=round(power_min_w, 4),
            power_max_w=round(power_max_w, 4),
            drift_w=round(drift_w, 4),
            first_half_median_w=round(first_half_median_w, 4),
            second_half_median_w=round(second_half_median_w, 4),
            stability_status=stability_status,
            transient_detected=transient_detected,
            notes=notes,
        )


# -- funzioni helper ---------------------------------------------------------

def _is_finite(value) -> bool:
    """Verifica che un valore sia un numero finito (non NaN, non inf)."""
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _compute_iqr(values: List[float]) -> float:
    """Calcola l'IQR (Q3 - Q1) usando il metodo dei quartili.

    Q1 = mediana della prima meta' dei dati ordinati.
    Q3 = mediana della seconda meta' dei dati ordinati.
    """
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    if n < 2:
        return 0.0

    # Q1: mediana della prima meta'
    q1_idx = n // 4
    if n % 4 == 0:
        q1 = (sorted_vals[q1_idx - 1] + sorted_vals[q1_idx]) / 2.0
    else:
        q1 = sorted_vals[q1_idx]

    # Q3: mediana della seconda meta'
    q3_idx = 3 * n // 4
    if n % 4 == 0:
        q3 = (sorted_vals[q3_idx - 1] + sorted_vals[q3_idx]) / 2.0
    else:
        q3 = sorted_vals[q3_idx]

    return q3 - q1


def _compute_drift(values: List[float]) -> Tuple[float, float, float]:
    """Calcola la deriva temporale dividendo le finestre in due meta'.

    La deriva e' |mediana(prima_meta') - mediana(seconda_meta')|.
    Usa la mediana invece della media per robustezza rispetto agli outlier.

    Restituisce:
        Tuple (drift_w, first_half_median_w, second_half_median_w).
    """
    if len(values) < 2:
        return 0.0, values[0] if values else 0.0, 0.0

    mid = len(values) // 2
    first_half = values[:mid]
    second_half = values[mid:]

    first_median = _median(first_half) if first_half else 0.0
    second_median = _median(second_half) if second_half else 0.0

    drift = abs(second_median - first_median)
    return drift, first_median, second_median


def _detect_transient(
    cv_pct: float,
    cv_max_pct: float,
    drift_w: float,
    transient_threshold_w: float,
) -> bool:
    """Rileva se la baseline mostra un comportamento transitorio.

    Un transitorio e' presente quando:
    - CV ≤ soglia (le finestre sembrano stabili localmente)
    - Ma la deriva temporale > soglia (il livello cambia nel tempo)

    Questo rileva il caso in cui le prime 3 finestre sono stabili ma
    rappresentano una condizione diversa dalle successive, ad esempio
    un processo in background che termina durante la calibrazione.

    Restituisce:
        True se il transitorio e' rilevato, False altrimenti.
    """
    if cv_pct > cv_max_pct:
        return False  # Instabilita' generale, non transitorio
    return drift_w > transient_threshold_w


def _evaluate_extended_stability(
    window_count: int,
    cv_pct: float,
    cv_max_pct: float,
    power_mean_w: float,
    transient_detected: bool,
) -> str:
    """Valuta lo status di stabilità della diagnostica estesa.

    Vocabolario chiuso:
        - `stable`: CV ≤ soglia, ≥ 2 finestre, media > 0, nessun transitorio
        - `unstable`: CV > soglia
        - `transient`: CV ≤ soglia ma deriva temporale significativa
        - `insufficient_data`: < 2 finestre o media = 0
        - `not_evaluated`: lista vuota (gestito prima di questa funzione)

    La soglia CV e' parametrizzabile (default 10%), coerente con la regola
    "soglie congelate prima dei dati".
    """
    if window_count == 0:
        return "not_evaluated"
    if window_count < 2 or power_mean_w == 0.0:
        return "insufficient_data"
    if transient_detected:
        return "transient"
    if cv_pct > cv_max_pct:
        return "unstable"
    return "stable"
