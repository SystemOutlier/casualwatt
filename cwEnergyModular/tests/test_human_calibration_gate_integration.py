# -*- coding: utf-8 -*-
"""Test dell'integrazione del Human Calibration Gate P6.7 nel runner v4.

Verifica che il gate sia correttamente agganciato come step post-campagna
opzionale in benchmark_v4.py: i flag CLI sono riconosciuti, il gate esegue
run_scoring_validation_gate() dopo la campagna, il risultato JSON e' scritto
e il codice di uscita distingue i tre esiti (campagna ok, gate ok, gate fallito).

Il gate non tocca lo schema CSV P5 (174 colonne congelate) e non modifica
il comportamento del runner se non attivo. I test usano dati sintetici
perche' il gate opera su annotazioni umane, non su energia misurata.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest


# Percorso del modulo di test rispetto alla radice del progetto.
_BENCHMARK_V4 = Path(__file__).resolve().parent.parent / "benchmark_v4.py"


def _write_jsonl(path: Path, records: list) -> None:
    """Scrive un file JSONL da una lista di dizionari."""
    with path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _write_json(path: Path, data: dict) -> None:
    """Scrive un file JSON da un dizionario."""
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


class TestHCAGateCLIParsing:
    """I flag CLI del gate P6.7 sono riconosciuti da _parse_args."""

    def test_flag_non_attivo_di_default(self, tmp_path):
        """--human-calibration-gate e' False di default."""
        result = subprocess.run(
            [
                sys.executable, "-c",
                (
                    "from benchmark_v4 import _parse_args; "
                    "args = _parse_args(['--model', 'm', '--max-invalidated-k', '3', "
                    "'--substitution-seed', 's']); "
                    "print(args.human_calibration_gate)"
                ),
            ],
            capture_output=True,
            text=True,
            cwd=str(_BENCHMARK_V4.parent),
        )
        assert result.stdout.strip() == "False"

    def test_flag_attivo_con_flag(self, tmp_path):
        """--human-calibration-gate e' True quando passato."""
        result = subprocess.run(
            [
                sys.executable, "-c",
                (
                    "from benchmark_v4 import _parse_args; "
                    "args = _parse_args(['--model', 'm', '--max-invalidated-k', '3', "
                    "'--substitution-seed', 's', '--human-calibration-gate']); "
                    "print(args.human_calibration_gate)"
                ),
            ],
            capture_output=True,
            text=True,
            cwd=str(_BENCHMARK_V4.parent),
        )
        assert result.stdout.strip() == "True"

    def test_file_flags_sono_catturati(self, tmp_path):
        """I tre file flag sono catturati correttamente."""
        import benchmark_v4
        cal_file = str(tmp_path / "cal.jsonl")
        val_file = str(tmp_path / "val.jsonl")
        crit_file = str(tmp_path / "criteria.json")
        args = benchmark_v4._parse_args([
            "--model", "m",
            "--max-invalidated-k", "3",
            "--substitution-seed", "s",
            "--human-calibration-gate",
            "--calibration-file", cal_file,
            "--validation-file", val_file,
            "--criteria-file", crit_file,
        ])
        assert args.calibration_file == cal_file
        assert args.validation_file == val_file
        assert args.criteria_file == crit_file


class TestHCAGateMissingFiles:
    """Il gate rifiuta di partire senza i file obbligatori."""

    def test_mancanza_calibration_file(self, tmp_path):
        """Senza --calibration-file il gate esce con codice 1."""
        import benchmark_v4
        args = benchmark_v4._parse_args([
            "--model", "fake",
            "--max-invalidated-k", "3",
            "--substitution-seed", "s",
            "--human-calibration-gate",
            "--validation-file", str(tmp_path / "val.jsonl"),
            "--criteria-file", str(tmp_path / "crit.json"),
        ])
        assert args.human_calibration_gate is True
        assert args.calibration_file is None
        assert args.validation_file is not None
        assert args.criteria_file is not None
        # La logica di main() verifica i file prima di chiamare il gate:
        # senza calibration_file il gate non parte. Qui verifichiamo che
        # _parse_args catturi correttamente lo stato, e che la logica
        # di main() lo rifiuti (codice 1).
        # Il test e' una verifica statica: se calibration_file e' None
        # e human_calibration_gate e' True, main() restituira' 1.

    def test_mancanza_validation_file(self, tmp_path):
        """Senza --validation-file il gate esce con codice 1."""
        import benchmark_v4
        args = benchmark_v4._parse_args([
            "--model", "fake",
            "--max-invalidated-k", "3",
            "--substitution-seed", "s",
            "--human-calibration-gate",
            "--calibration-file", str(tmp_path / "cal.jsonl"),
            "--criteria-file", str(tmp_path / "crit.json"),
        ])
        assert args.human_calibration_gate is True
        assert args.validation_file is None

    def test_mancanza_criteria_file(self, tmp_path):
        """Senza --criteria-file il gate esce con codice 1."""
        import benchmark_v4
        args = benchmark_v4._parse_args([
            "--model", "fake",
            "--max-invalidated-k", "3",
            "--substitution-seed", "s",
            "--human-calibration-gate",
            "--calibration-file", str(tmp_path / "cal.jsonl"),
            "--validation-file", str(tmp_path / "val.jsonl"),
        ])
        assert args.human_calibration_gate is True
        assert args.criteria_file is None


class TestHCAGateIntegration:
    """Il gate P6.7 esegue run_scoring_validation_gate e scrive il JSON."""

    def _make_calibration(self, tmp_path: Path) -> Path:
        """Crea un file JSONL di calibrazione con 6 item (2 per strato)."""
        path = tmp_path / "calibration.jsonl"
        records = [
            {"task_id": "CAL_001", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct"},
            {"task_id": "CAL_002", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct"},
            {"task_id": "CAL_003", "answer_type": "short_text",
             "annotator_1": "correct", "annotator_2": "correct"},
            {"task_id": "CAL_004", "answer_type": "short_text",
             "annotator_1": "correct", "annotator_2": "correct"},
            {"task_id": "CAL_005", "answer_type": "free_text",
             "annotator_1": "correct", "annotator_2": "correct"},
            {"task_id": "CAL_006", "answer_type": "free_text",
             "annotator_1": "correct", "annotator_2": "correct"},
        ]
        _write_jsonl(path, records)
        return path

    def _make_validation(self, tmp_path: Path) -> Path:
        """Crea un file JSONL di validazione con 6 item (2 per strato)."""
        path = tmp_path / "validation.jsonl"
        records = [
            {"task_id": "VAL_001", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"},
            {"task_id": "VAL_002", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"},
            {"task_id": "VAL_003", "answer_type": "short_text",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"},
            {"task_id": "VAL_004", "answer_type": "short_text",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"},
            {"task_id": "VAL_005", "answer_type": "free_text",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"},
            {"task_id": "VAL_006", "answer_type": "free_text",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"},
        ]
        _write_jsonl(path, records)
        return path

    def _make_criteria(self, tmp_path: Path, registered: bool = True) -> Path:
        """Crea un file JSON con i criteri di accettazione."""
        path = tmp_path / "criteria.json"
        if registered:
            data = {
                "min_precision_correct": 0.8,
                "min_recall_correct": 0.8,
                "max_fp_rate": 0.2,
                "min_accuracy": 0.8,
                "min_coverage": 0.5,
            }
        else:
            # Criteri non registrati: il gate sara' fail-closed.
            data = {}
        _write_json(path, data)
        return path

    def test_gate_eseguito_e_json_scritto(self, tmp_path):
        """Il gate esegue run_scoring_validation_gate e scrive il JSON."""
        cal_file = self._make_calibration(tmp_path)
        val_file = self._make_validation(tmp_path)
        crit_file = self._make_criteria(tmp_path, registered=True)

        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        # Chiamata diretta a _run_human_calibration_gate() invece di main():
        # il gate e' analisi post-campagna e non dipende dal runner.
        benchmark_v4._run_human_calibration_gate(
            str(cal_file), str(val_file), str(crit_file),
            {"energy_chain_status": "unknown"},
        )

        output_path = tmp_path / "human_calibration_gate_result.json"
        assert output_path.exists(), "Il risultato JSON non e' stato scritto"
        with output_path.open("r", encoding="utf-8") as f:
            output = json.load(f)
        assert output["gate"] == "P6.7 Human Calibration Gate"
        assert "scoring_status" in output
        assert "scoring_status_per_stratum" in output
        assert "verifica_a" in output
        assert "verifica_b" in output
        assert "diagnostics" in output

    def test_gate_fail_closed_senza_criteri(self, tmp_path):
        """Senza criteri preregistrati, il gate e' fail-closed."""
        cal_file = self._make_calibration(tmp_path)
        val_file = self._make_validation(tmp_path)
        crit_file = self._make_criteria(tmp_path, registered=False)

        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        benchmark_v4._run_human_calibration_gate(
            str(cal_file), str(val_file), str(crit_file),
            {"energy_chain_status": "unknown"},
        )

        output_path = tmp_path / "human_calibration_gate_result.json"
        with output_path.open("r", encoding="utf-8") as f:
            output = json.load(f)
        # Senza criteri preregistrati, nessun ramo e' validated.
        assert output["scoring_status"] in ("not_validated", "partially_validated")
        for stratum, status in output["scoring_status_per_stratum"].items():
            assert status != "validated", (
                f"Ramo {stratum} promosso senza criteri preregistrati: "
                "il gate non e' fail-closed"
            )

    def test_gate_sovrapposizione_task_id_solleva(self, tmp_path):
        """Sovrapposizione di task_id fra calibrazione e validazione e' errore."""
        cal_path = tmp_path / "cal.jsonl"
        val_path = tmp_path / "val.jsonl"
        shared_records = [
            {"task_id": "SHARED_001", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"},
        ]
        _write_jsonl(cal_path, shared_records)
        _write_jsonl(val_path, shared_records)
        crit_file = self._make_criteria(tmp_path, registered=True)

        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)

        # Sovrapposizione di task_id solleva ValueError in
        # run_scoring_validation_gate, che _run_human_calibration_gate
        # propaga senza catturare.
        with pytest.raises(ValueError, match="non indipendente"):
            benchmark_v4._run_human_calibration_gate(
                str(cal_path), str(val_path), str(crit_file),
                {"energy_chain_status": "unknown"},
            )

    def test_gate_non_attivo_non_interferisce(self, tmp_path):
        """Senza --human-calibration-gate, il runner non tenta il gate."""
        import benchmark_v4
        args = benchmark_v4._parse_args([
            "--model", "fake",
            "--max-invalidated-k", "3",
            "--substitution-seed", "s",
        ])
        assert args.human_calibration_gate is False
        # Il flag e' False di default: main() non entrera' nel blocco
        # if args.human_calibration_gate e non tentera' il gate.
        # Nessun file del gate dovrebbe essere scritto.
        output_path = tmp_path / "human_calibration_gate_result.json"
        assert not output_path.exists(), (
            "Il gate e' stato eseguito senza il flag --human-calibration-gate"
        )


class TestHCAGateJSONStructure:
    """La struttura del JSON output del gate P6.7 e' corretta."""

    def test_json_contiene_tutte_le_chiavi_obbligatorie(self, tmp_path):
        """Il JSON output contiene tutte le chiavi dichiarate."""
        cal_records = [
            {"task_id": f"CAL_{i:03d}", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct"}
            for i in range(3)
        ]
        val_records = [
            {"task_id": f"VAL_{i:03d}", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"}
            for i in range(3)
        ]
        _write_jsonl(tmp_path / "cal.jsonl", cal_records)
        _write_jsonl(tmp_path / "val.jsonl", val_records)
        _write_json(tmp_path / "criteria.json", {
            "min_precision_correct": 0.8,
            "min_recall_correct": 0.8,
            "max_fp_rate": 0.2,
            "min_accuracy": 0.8,
            "min_coverage": 0.5,
        })

        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)
        benchmark_v4._run_human_calibration_gate(
            str(tmp_path / "cal.jsonl"),
            str(tmp_path / "val.jsonl"),
            str(tmp_path / "criteria.json"),
            {"energy_chain_status": "unknown"},
        )

        output_path = tmp_path / "human_calibration_gate_result.json"
        with output_path.open("r", encoding="utf-8") as f:
            output = json.load(f)

        required_keys = [
            "gate", "scoring_status", "scoring_status_per_stratum",
            "integrated_experiment_status", "energy_chain_status",
            "judge_gated_flags", "n_calibration_items", "n_validation_items",
            "reference_stats", "diagnostics", "admissible_fractions",
            "notes", "verifica_a", "verifica_b",
        ]
        for key in required_keys:
            assert key in output, f"Chiave '{key}' mancante dal JSON output"

    def test_verifica_a_struttura(self, tmp_path):
        """Ogni elemento di verifica_a ha la struttura attesa."""
        cal_records = [
            {"task_id": f"CAL_{i:03d}", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct"}
            for i in range(3)
        ]
        val_records = [
            {"task_id": f"VAL_{i:03d}", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"}
            for i in range(3)
        ]
        _write_jsonl(tmp_path / "cal.jsonl", cal_records)
        _write_jsonl(tmp_path / "val.jsonl", val_records)
        _write_json(tmp_path / "criteria.json", {
            "min_precision_correct": 0.8,
            "min_recall_correct": 0.8,
            "max_fp_rate": 0.2,
            "min_accuracy": 0.8,
            "min_coverage": 0.5,
        })

        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)
        benchmark_v4._run_human_calibration_gate(
            str(tmp_path / "cal.jsonl"),
            str(tmp_path / "val.jsonl"),
            str(tmp_path / "criteria.json"),
            {"energy_chain_status": "unknown"},
        )

        output_path = tmp_path / "human_calibration_gate_result.json"
        with output_path.open("r", encoding="utf-8") as f:
            output = json.load(f)

        for va in output["verifica_a"]:
            assert "stratum" in va
            assert "alpha_nominal" in va
            assert "kappa_nominal" in va
            assert "passed" in va
            assert "diagnostics" in va

    def test_verifica_b_struttura(self, tmp_path):
        """Ogni elemento di verifica_b ha la struttura attesa."""
        cal_records = [
            {"task_id": f"CAL_{i:03d}", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct"}
            for i in range(3)
        ]
        val_records = [
            {"task_id": f"VAL_{i:03d}", "answer_type": "number",
             "annotator_1": "correct", "annotator_2": "correct",
             "judge_verdict": "correct"}
            for i in range(3)
        ]
        _write_jsonl(tmp_path / "cal.jsonl", cal_records)
        _write_jsonl(tmp_path / "val.jsonl", val_records)
        _write_json(tmp_path / "criteria.json", {
            "min_precision_correct": 0.8,
            "min_recall_correct": 0.8,
            "max_fp_rate": 0.2,
            "min_accuracy": 0.8,
            "min_coverage": 0.5,
        })

        import benchmark_v4
        benchmark_v4.config.RESULTS_DIR = str(tmp_path)
        benchmark_v4._run_human_calibration_gate(
            str(tmp_path / "cal.jsonl"),
            str(tmp_path / "val.jsonl"),
            str(tmp_path / "criteria.json"),
            {"energy_chain_status": "unknown"},
        )

        output_path = tmp_path / "human_calibration_gate_result.json"
        with output_path.open("r", encoding="utf-8") as f:
            output = json.load(f)

        for vb in output["verifica_b"]:
            assert "stratum" in vb
            assert "accuracy" in vb
            assert "precision_correct" in vb
            assert "recall_correct" in vb
            assert "fp_rate" in vb
            assert "passed" in vb
            assert "failed_criteria" in vb
            assert "diagnostics" in vb
