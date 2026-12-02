# -*- coding: utf-8 -*-
"""phase_aligned_report.py — reporting phase-aligned in JSON.

Perché esiste. TokenPowerBench salva l'energia
per fase (prefill/decode) in file JSON strutturati, non solo nel CSV.
CasualWatt ha già le durate di fase (`prefill_duration_s`, `decoding_duration_s`)
e l'energia totale (`active_energy_j`), ma manca un report JSON che decomponga
l'energia per fase per ogni richiesta.

Questo modulo legge il CSV dei risultati e produce `phase_aligned.json` con
l'energia stimata per fase, basata sulla proporzione delle durate. Non tocca
lo schema P5 né il percorso di misura: è un artefatto di analisi derivato.

Cosa NON fa: non misura energia, non modifica il CSV, non cambia il runner.
Legge i risultati e li ristruttura in JSON per analisi phase-aligned.

Importante: la decomposizione per durata è una **stima**, non una misura diretta.
Il contatore EMI non ha risoluzione di fase: l'energia di prefill e decode
sono derivate dalla proporzione delle durate, non da letture separate del
contatore. Questo limite è dichiarato nel JSON prodotto.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def estimate_phase_energy(
    active_energy_j: float,
    prefill_duration_s: Optional[float],
    decoding_duration_s: Optional[float],
) -> Dict[str, Any]:
    """Stima l'energia per fase basata sulla proporzione delle durate.

    La decomposizione è una **stima**: il contatore EMI non ha risoluzione di
    fase. L'energia di prefill e decode sono derivate dalla proporzione delle
    durate, non da letture separate del contatore.

    Parametri:
    - ``active_energy_j``: energia attiva totale della richiesta.
    - ``prefill_duration_s``: durata della fase di prefill (può essere None).
    - ``decoding_duration_s``: durata della fase di decode (può essere None).

    Restituisce un dizionario con le energie stimate per fase e la provenienza.
    """
    result: Dict[str, Any] = {
        "provenance": "duration_proportion_estimate",
        "limitation": "EMI counter has no phase resolution",
    }

    if active_energy_j is None or active_energy_j <= 0:
        result["prefill_energy_j"] = None
        result["decode_energy_j"] = None
        result["note"] = "no_active_energy"
        return result

    if prefill_duration_s is None and decoding_duration_s is None:
        result["prefill_energy_j"] = None
        result["decode_energy_j"] = None
        result["note"] = "no_phase_durations"
        return result

    if prefill_duration_s is not None and decoding_duration_s is not None:
        total_duration = (prefill_duration_s or 0) + (decoding_duration_s or 0)
        if total_duration > 0:
            prefill_share = (prefill_duration_s or 0) / total_duration
            decode_share = (decoding_duration_s or 0) / total_duration
            result["prefill_energy_j"] = round(active_energy_j * prefill_share, 6)
            result["decode_energy_j"] = round(active_energy_j * decode_share, 6)
            result["prefill_share"] = round(prefill_share, 4)
            result["decode_share"] = round(decode_share, 4)
        else:
            result["note"] = "zero_total_duration"
    elif prefill_duration_s is not None:
        result["prefill_energy_j"] = active_energy_j
        result["decode_energy_j"] = 0.0
        result["note"] = "prefill_only"
    elif decoding_duration_s is not None:
        result["prefill_energy_j"] = 0.0
        result["decode_energy_j"] = active_energy_j
        result["note"] = "decode_only"

    return result


def read_csv_phases(csv_path: Path) -> List[Dict[str, Any]]:
    """Legge il CSV dei risultati e estrae i campi per il phase-aligned report.

    Restituisce una lista di dizionari con i campi necessari per il report
    phase-aligned: energia attiva, durate di fase, token, identificatori.
    """
    records: List[Dict[str, Any]] = []

    if not csv_path.exists():
        return records

    with open(csv_path, "r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rec: Dict[str, Any] = {}

            # Identificatori
            rec["run_id"] = row.get("run_id", "")
            rec["session_id"] = row.get("session_id", "")
            rec["model"] = row.get("model", "")
            rec["point_id"] = row.get("point_id", "")
            rec["block_id"] = row.get("block_id", "")

            # Energia
            try:
                rec["active_energy_j"] = float(row.get("active_energy_j", 0) or 0)
            except (ValueError, TypeError):
                rec["active_energy_j"] = None

            # Durate di fase
            try:
                val = row.get("prefill_duration_s", "")
                rec["prefill_duration_s"] = float(val) if val else None
            except (ValueError, TypeError):
                rec["prefill_duration_s"] = None

            try:
                val = row.get("decoding_duration_s", "")
                rec["decoding_duration_s"] = float(val) if val else None
            except (ValueError, TypeError):
                rec["decoding_duration_s"] = None

            # Token
            try:
                rec["input_tokens"] = int(row.get("input_tokens", 0) or 0)
            except (ValueError, TypeError):
                rec["input_tokens"] = None

            try:
                rec["output_tokens"] = int(row.get("output_tokens", 0) or 0)
            except (ValueError, TypeError):
                rec["output_tokens"] = None

            # Valutazione
            rec["is_correct"] = row.get("is_correct", "")
            rec["acc_comp"] = row.get("acc_comp", "")

            records.append(rec)

    return records


def build_phase_aligned_report(
    csv_path: Path,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Costruisce il report phase-aligned completo.

    Legge il CSV, stima l'energia per fase, e aggrega i risultati per modello
    e per punto di disegno.

    Restituisce un dizionario pronto per la serializzazione JSON.
    """
    records = read_csv_phases(csv_path)

    # Filtra per run_id se specificato
    if run_id:
        records = [r for r in records if r.get("run_id") == run_id]

    # Phase-aligned per richiesta
    requests: List[Dict[str, Any]] = []
    for rec in records:
        phase = estimate_phase_energy(
            rec.get("active_energy_j"),
            rec.get("prefill_duration_s"),
            rec.get("decoding_duration_s"),
        )
        entry: Dict[str, Any] = {
            "run_id": rec.get("run_id", ""),
            "model": rec.get("model", ""),
            "point_id": rec.get("point_id", ""),
            "block_id": rec.get("block_id", ""),
            "input_tokens": rec.get("input_tokens"),
            "output_tokens": rec.get("output_tokens"),
            "active_energy_j": rec.get("active_energy_j"),
            "prefill_duration_s": rec.get("prefill_duration_s"),
            "decoding_duration_s": rec.get("decoding_duration_s"),
            "phase_energy": phase,
            "is_correct": rec.get("is_correct", ""),
        }
        requests.append(entry)

    # Aggregazione per modello
    by_model: Dict[str, Dict[str, Any]] = {}
    for req in requests:
        model = req.get("model", "unknown")
        if model not in by_model:
            by_model[model] = {
                "model": model,
                "count": 0,
                "total_active_energy_j": 0.0,
                "total_prefill_energy_j": 0.0,
                "total_decode_energy_j": 0.0,
                "total_input_tokens": 0,
                "total_output_tokens": 0,
            }
        agg = by_model[model]
        agg["count"] += 1
        agg["total_active_energy_j"] += req.get("active_energy_j") or 0
        pe = req.get("phase_energy", {})
        agg["total_prefill_energy_j"] += pe.get("prefill_energy_j") or 0
        agg["total_decode_energy_j"] += pe.get("decode_energy_j") or 0
        agg["total_input_tokens"] += req.get("input_tokens") or 0
        agg["total_output_tokens"] += req.get("output_tokens") or 0

    # Aggregazione per punto di disegno
    by_point: Dict[str, Dict[str, Any]] = {}
    for req in requests:
        point = req.get("point_id", "unknown")
        if point not in by_point:
            by_point[point] = {
                "point_id": point,
                "count": 0,
                "total_active_energy_j": 0.0,
                "total_prefill_energy_j": 0.0,
                "total_decode_energy_j": 0.0,
            }
        agg = by_point[point]
        agg["count"] += 1
        agg["total_active_energy_j"] += req.get("active_energy_j") or 0
        pe = req.get("phase_energy", {})
        agg["total_prefill_energy_j"] += pe.get("prefill_energy_j") or 0
        agg["total_decode_energy_j"] += pe.get("decode_energy_j") or 0

    report: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "csv_source": str(csv_path),
        "provenance": "duration_proportion_estimate",
        "limitation": "EMI counter has no phase resolution - energy per phase is estimated from duration proportion",
        "total_requests": len(requests),
        "requests": requests,
        "by_model": list(by_model.values()),
        "by_point": list(by_point.values()),
    }

    if run_id:
        report["run_id"] = run_id

    return report


def write_phase_aligned_report(
    csv_path: Path,
    output_dir: Optional[Path] = None,
    run_id: Optional[str] = None,
) -> Path:
    """Costruisce e scrive il report phase-aligned in JSON.

    Restituisce il percorso del file scritto.
    """
    csv_path = Path(csv_path)

    if output_dir is None:
        output_dir = csv_path.parent

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    report = build_phase_aligned_report(csv_path, run_id)

    output_path = output_dir / "phase_aligned_report.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False, default=str)

    return output_path
