# -*- coding: utf-8 -*-
"""Test dell'integrazione del manifesto ISO nel runner v4.

Verifica che il manifesto ISO sia correttamente generato come step post-campagna
opzionale in benchmark_v4.py: il flag CLI e' riconosciuto, il manifesto e' scritto
come JSON nella directory dei risultati e contiene i campi attesi.

Il manifesto non tocca lo schema CSV P5 (182 colonne) e non modifica
il comportamento del runner se non attivo.
"""

import json
import sys
from pathlib import Path

import pytest


# Percorso del modulo di test rispetto alla radice del progetto.
_BENCHMARK_V4 = Path(__file__).resolve().parent.parent / "benchmark_v4.py"


class TestISOManifestCLIParsing:
    """I flag CLI del manifesto ISO sono riconosciuti da _parse_args."""

    def test_flag_non_attivo_di_default(self):
        """--iso-manifest e' False di default."""
        import benchmark_v4
        args = benchmark_v4._parse_args([
            "--model", "m",
            "--max-invalidated-k", "3",
            "--substitution-seed", "s",
        ])
        assert args.iso_manifest is False

    def test_flag_attivo_con_flag(self):
        """--iso-manifest e' True quando passato."""
        import benchmark_v4
        args = benchmark_v4._parse_args([
            "--model", "m",
            "--max-invalidated-k", "3",
            "--substitution-seed", "s",
            "--iso-manifest",
        ])
        assert args.iso_manifest is True


class TestISOManifestGeneration:
    """Il manifesto ISO e' generato e scritto come JSON."""

    def test_manifest_generato_e_scritto(self, tmp_path):
        """Il manifesto ISO e' generato e scritto nella directory dei risultati."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({"run_id": "test-run-001"})

        output_path = tmp_path / "iso_manifest.json"
        assert output_path.exists(), "Il manifesto ISO non e' stato scritto"

        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        assert manifest["schema_version"] == "1.0"
        assert manifest["run_id"] == "test-run-001"
        assert "primary_standard" in manifest
        assert "enpi" in manifest
        assert "enb" in manifest
        assert "idle_baseline" in manifest
        assert "boundaries" in manifest
        assert "not_claimed" in manifest

    def test_manifest_contiene_riferimenti_iso(self, tmp_path):
        """Il manifesto ISO contiene i riferimenti agli standard ISO."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({"run_id": "test-run-002"})

        output_path = tmp_path / "iso_manifest.json"
        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        assert manifest["primary_standard"] == "ISO 50006:2023"
        assert manifest["m_and_v_reference"] == "ISO 50015:2014"
        assert "ISO/IEC Guide 98-3" in manifest["uncertainty_reference"]
        assert manifest["ai_quality_reference"] == "ISO/IEC 25059:2023"

    def test_manifest_contiene_enpi(self, tmp_path):
        """Il manifesto ISO contiene gli EnPI dichiarati."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({"run_id": "test-run-003"})

        output_path = tmp_path / "iso_manifest.json"
        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        enpi = manifest["enpi"]
        assert "energy_per_output_token_j" in enpi
        assert "energy_per_correct_answer_j" in enpi
        assert "e_net_j" in enpi

    def test_manifest_contiene_limiti_dichiarati(self, tmp_path):
        """Il manifesto ISO dichiara cosa NON rivendica."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({"run_id": "test-run-004"})

        output_path = tmp_path / "iso_manifest.json"
        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        not_claimed = manifest["not_claimed"]
        assert "ISO 50001 certification" in not_claimed
        assert "ISO 14064 verification" in not_claimed

    def test_manifest_run_id_sconosciuto(self, tmp_path):
        """Se run_id e' assente, il manifesto usa 'unknown'."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({})

        output_path = tmp_path / "iso_manifest.json"
        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        assert manifest["run_id"] == "unknown"

    def test_manifest_enb_vuoto(self, tmp_path):
        """I parametri EnB sono vuoti finche' la superficie non e' calibrata."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({"run_id": "test-run-005"})

        output_path = tmp_path / "iso_manifest.json"
        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        enb = manifest["enb"]
        assert enb["model_id"] == ""
        assert enb["fit_method"] == ""
        assert enb["coefficients_sha256"] == ""

    def test_manifest_idle_baseline(self, tmp_path):
        """Il manifesto dichiara il metodo e il ruolo della baseline idle."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({"run_id": "test-run-006"})

        output_path = tmp_path / "iso_manifest.json"
        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        idle_baseline = manifest["idle_baseline"]
        assert idle_baseline["method"] == "median-of-3-idle-windows"
        assert idle_baseline["role"] == "background-subtraction"

    def test_manifest_confini_misura(self, tmp_path):
        """Il manifesto dichiara i confini di misura."""
        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._write_iso_manifest({"run_id": "test-run-007"})

        output_path = tmp_path / "iso_manifest.json"
        with output_path.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        boundaries = manifest["boundaries"]
        assert boundaries["cpu"] == "package"
        assert boundaries["gpu"] == "separate"
        assert boundaries["network"] == "estimated"
        assert boundaries["cloud"] == "estimated"
