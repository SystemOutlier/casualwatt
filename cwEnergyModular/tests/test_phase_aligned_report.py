# -*- coding: utf-8 -*-
"""test_phase_aligned_report.py — test del reporting phase-aligned in JSON.

Verifica che la stima dell'energia per fase sia corretta basata sulla
proporzione delle durate, e che il report JSON sia strutturato correttamente.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from phase_aligned_report import (
    build_phase_aligned_report,
    estimate_phase_energy,
    read_csv_phases,
    write_phase_aligned_report,
)


class TestEstimatePhaseEnergy:
    """Test di estimate_phase_energy: stima per proporzione di durata."""

    def test_split_50_50(self):
        """Durate uguali dividono l'energia a metà."""
        result = estimate_phase_energy(
            active_energy_j=100.0,
            prefill_duration_s=1.0,
            decoding_duration_s=1.0,
        )
        assert result["prefill_energy_j"] == 50.0
        assert result["decode_energy_j"] == 50.0
        assert result["prefill_share"] == 0.5
        assert result["decode_share"] == 0.5

    def test_prefill_dominant(self):
        """Prefill più lungo riceve più energia."""
        result = estimate_phase_energy(
            active_energy_j=100.0,
            prefill_duration_s=3.0,
            decoding_duration_s=1.0,
        )
        assert result["prefill_energy_j"] == 75.0
        assert result["decode_energy_j"] == 25.0

    def test_decode_dominant(self):
        """Decode più lungo riceve più energia."""
        result = estimate_phase_energy(
            active_energy_j=100.0,
            prefill_duration_s=1.0,
            decoding_duration_s=3.0,
        )
        assert result["prefill_energy_j"] == 25.0
        assert result["decode_energy_j"] == 75.0

    def test_no_active_energy(self):
        """Energia nulla produce None per entrambe le fasi."""
        result = estimate_phase_energy(
            active_energy_j=None,
            prefill_duration_s=1.0,
            decoding_duration_s=1.0,
        )
        assert result["prefill_energy_j"] is None
        assert result["decode_energy_j"] is None
        assert result["note"] == "no_active_energy"

    def test_no_phase_durations(self):
        """Nessuna durata di fase produce None."""
        result = estimate_phase_energy(
            active_energy_j=100.0,
            prefill_duration_s=None,
            decoding_duration_s=None,
        )
        assert result["prefill_energy_j"] is None
        assert result["decode_energy_j"] is None
        assert result["note"] == "no_phase_durations"

    def test_prefill_only(self):
        """Solo prefill assegna tutta l'energia a prefill."""
        result = estimate_phase_energy(
            active_energy_j=100.0,
            prefill_duration_s=1.0,
            decoding_duration_s=None,
        )
        assert result["prefill_energy_j"] == 100.0
        assert result["decode_energy_j"] == 0.0
        assert result["note"] == "prefill_only"

    def test_decode_only(self):
        """Solo decode assegna tutta l'energia a decode."""
        result = estimate_phase_energy(
            active_energy_j=100.0,
            prefill_duration_s=None,
            decoding_duration_s=1.0,
        )
        assert result["prefill_energy_j"] == 0.0
        assert result["decode_energy_j"] == 100.0
        assert result["note"] == "decode_only"

    def test_provenance_declared(self):
        """La provenienza è sempre dichiarata."""
        result = estimate_phase_energy(100.0, 1.0, 1.0)
        assert result["provenance"] == "duration_proportion_estimate"
        assert result["limitation"] == "EMI counter has no phase resolution"


class TestReadCsvPhases:
    """Test di read_csv_phases: lettura del CSV."""

    def test_empty_file(self, tmp_path: Path):
        """File CSV vuoto restituisce lista vuota."""
        csv_path = tmp_path / "empty.csv"
        csv_path.write_text("")
        records = read_csv_phases(csv_path)
        assert records == []

    def test_nonexistent_file(self, tmp_path: Path):
        """File inesistente restituisce lista vuota."""
        records = read_csv_phases(tmp_path / "nonexistent.csv")
        assert records == []

    def test_single_record(self, tmp_path: Path):
        """Record singolo con tutti i campi."""
        csv_path = tmp_path / "test.csv"
        csv_path.write_text(
            "run_id,model,active_energy_j,prefill_duration_s,decoding_duration_s,"
            "input_tokens,output_tokens,is_correct\n"
            "run1,qwen2.5,10.5,0.5,1.5,512,128,1\n"
        )
        records = read_csv_phases(csv_path)
        assert len(records) == 1
        assert records[0]["run_id"] == "run1"
        assert records[0]["model"] == "qwen2.5"
        assert records[0]["active_energy_j"] == 10.5
        assert records[0]["prefill_duration_s"] == 0.5
        assert records[0]["decoding_duration_s"] == 1.5


class TestBuildPhaseAlignedReport:
    """Test di build_phase_aligned_report: costruzione del report."""

    def test_empty_report(self, tmp_path: Path):
        """Report vuoto ha la struttura corretta."""
        csv_path = tmp_path / "empty.csv"
        csv_path.write_text("")
        report = build_phase_aligned_report(csv_path)
        assert report["total_requests"] == 0
        assert report["requests"] == []
        assert report["provenance"] == "duration_proportion_estimate"

    def test_aggregation_by_model(self, tmp_path: Path):
        """Aggregazione per modello somma le energie."""
        csv_path = tmp_path / "test.csv"
        csv_path.write_text(
            "run_id,model,active_energy_j,prefill_duration_s,decoding_duration_s,"
            "input_tokens,output_tokens,is_correct\n"
            "run1,qwen2.5,10.0,0.5,0.5,512,128,1\n"
            "run1,qwen2.5,20.0,1.0,1.0,1024,256,1\n"
        )
        report = build_phase_aligned_report(csv_path)
        assert len(report["by_model"]) == 1
        model_agg = report["by_model"][0]
        assert model_agg["model"] == "qwen2.5"
        assert model_agg["count"] == 2
        assert model_agg["total_active_energy_j"] == 30.0

    def test_run_id_filter(self, tmp_path: Path):
        """Filtro per run_id seleziona solo le righe corrispondenti."""
        csv_path = tmp_path / "test.csv"
        csv_path.write_text(
            "run_id,model,active_energy_j,prefill_duration_s,decoding_duration_s,"
            "input_tokens,output_tokens,is_correct\n"
            "run1,qwen2.5,10.0,0.5,0.5,512,128,1\n"
            "run2,qwen2.5,20.0,1.0,1.0,1024,256,1\n"
        )
        report = build_phase_aligned_report(csv_path, run_id="run1")
        assert report["total_requests"] == 1
        assert report["run_id"] == "run1"


class TestWritePhaseAlignedReport:
    """Test di write_phase_aligned_report: scrittura del file JSON."""

    def test_write_creates_file(self, tmp_path: Path):
        """Scrittura crea il file JSON."""
        csv_path = tmp_path / "test.csv"
        csv_path.write_text(
            "run_id,model,active_energy_j,prefill_duration_s,decoding_duration_s\n"
            "run1,qwen2.5,10.0,0.5,0.5\n"
        )
        output_dir = tmp_path / "output"
        output_path = write_phase_aligned_report(csv_path, output_dir)
        assert output_path.exists()
        assert output_path.suffix == ".json"
        with open(output_path) as f:
            data = json.load(f)
        assert data["total_requests"] == 1

    def test_default_output_dir(self, tmp_path: Path):
        """Senza output_dir, scrive nella directory del CSV."""
        csv_path = tmp_path / "test.csv"
        csv_path.write_text(
            "run_id,model,active_energy_j,prefill_duration_s,decoding_duration_s\n"
            "run1,qwen2.5,10.0,0.5,0.5\n"
        )
        output_path = write_phase_aligned_report(csv_path)
        assert output_path.parent == csv_path.parent
