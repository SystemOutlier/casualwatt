# -*- coding: utf-8 -*-
"""test_cli_flags.py — test dei flag opzionali del runner v4.

Verifica che _parse_args() produca i valori attesi per spaziatura tra richieste,
warm-up a criterio misurato e modalità di calibrazione della baseline.
I test non richiedono un server Ollama né un contatore energetico.
"""
from __future__ import annotations

import pytest


class TestInterRunSpacingFlag:
    """Test del flag --inter-run-spacing."""

    def test_default_zero(self):
        """Default è 0.0 (back-to-back, protocollo P1.5)."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test"])
        assert args.inter_run_spacing == 0.0

    def test_explicit_zero(self):
        """--inter-run-spacing 0.0 è esplicitamente zero."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test", "--inter-run-spacing", "0.0"])
        assert args.inter_run_spacing == 0.0

    def test_positive_value(self):
        """--inter-run-spacing 10.0 è dieci secondi."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test", "--inter-run-spacing", "10.0"])
        assert args.inter_run_spacing == 10.0

    def test_fractional_value(self):
        """--inter-run-spacing 5.5 è cinque secondi e mezzo."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test", "--inter-run-spacing", "5.5"])
        assert args.inter_run_spacing == 5.5

    def test_integer_value(self):
        """--inter-run-spacing 10 è dieci secondi (intero)."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test", "--inter-run-spacing", "10"])
        assert args.inter_run_spacing == 10.0


class TestWarmupConvergentFlag:
    """Test del flag --warmup-convergent."""

    def test_default_false(self):
        """Default è False (protocollo P1.4, 2 ripetizioni fisse)."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test"])
        assert args.warmup_convergent is False

    def test_true_when_set(self):
        """--warmup-convergent attiva il warm-up adattivo."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test", "--warmup-convergent"])
        assert args.warmup_convergent is True


class TestCalibrationModeFlag:
    """Test della scelta della modalità di calibrazione idle."""

    def test_default_standard(self):
        """La CLI mantiene la calibrazione standard come modalità predefinita."""
        import benchmark_v4 as bv

        args = bv._parse_args(["--model", "test"])
        assert args.calibration_mode == "standard"

    def test_extended_mode(self):
        """--calibration-mode extended seleziona dieci finestre e CV al 5%."""
        import benchmark_v4 as bv

        args = bv._parse_args([
            "--model", "test", "--calibration-mode", "extended",
        ])
        assert args.calibration_mode == "extended"

    def test_estimated_times_reflect_the_selected_mode(self, monkeypatch):
        """Le stime includono 5 s di preparazione e rispettano il floor di 30 s."""
        import config

        monkeypatch.setenv("CW_IDLE_WINDOW_S", "20")
        assert config.idle_calibration_estimate_s(
            "standard", config.IDLE_CALIBRATION_WINDOW_S) == 95.0
        assert config.idle_calibration_estimate_s(
            "extended", config.IDLE_CALIBRATION_WINDOW_S) == 305.0

    def test_help_shows_each_mode_duration(self, capsys):
        """L'help CLI espone i tempi nominali accanto a entrambe le modalità."""
        import benchmark_v4 as bv

        with pytest.raises(SystemExit) as exc_info:
            bv._parse_args(["--model", "test", "--help"])
        assert exc_info.value.code == 0
        output = " ".join(capsys.readouterr().out.split())
        assert "standard (3 finestre, circa 95 s)" in output
        assert "extended (10 finestre, circa 305 s)" in output


class TestGuiCalibrationSelection:
    """La GUI riutilizza solo una baseline ottenuta con la modalità scelta."""

    def test_baseline_must_match_selected_mode(self, monkeypatch):
        """Una baseline standard non viene riutilizzata per un run esteso."""
        from types import SimpleNamespace

        import energy.energy_session as energy_session
        from gui.benchmark_panel import SESSION_has_idle

        session = SimpleNamespace(
            idle_power_w=42.0,
            idle_provenance="calibrated",
            idle_calibration_mode="standard",
        )
        monkeypatch.setattr(energy_session, "SESSION", session)

        assert SESSION_has_idle("standard")
        assert not SESSION_has_idle("extended")


class TestCombinedFlags:
    """Test dei due flag usati insieme."""

    def test_both_flags_together(self):
        """--inter-run-spacing e --warmup-convergent possono essere usati insieme."""
        import benchmark_v4 as bv

        args = bv._parse_args([
            "--model", "test",
            "--inter-run-spacing", "10.0",
            "--warmup-convergent",
        ])
        assert args.inter_run_spacing == 10.0
        assert args.warmup_convergent is True

    def test_spacing_without_warmup(self):
        """--inter-run-spacing senza --warmup-convergent."""
        import benchmark_v4 as bv

        args = bv._parse_args([
            "--model", "test",
            "--inter-run-spacing", "5.0",
        ])
        assert args.inter_run_spacing == 5.0
        assert args.warmup_convergent is False

    def test_warmup_without_spacing(self):
        """--warmup-convergent senza --inter-run-spacing."""
        import benchmark_v4 as bv

        args = bv._parse_args([
            "--model", "test",
            "--warmup-convergent",
        ])
        assert args.inter_run_spacing == 0.0
        assert args.warmup_convergent is True
