# -*- coding: utf-8 -*-
"""test_cli_flags.py — test dei flag CLI --inter-run-spacing e --warmup-convergent.

Verifica che _parse_args() produca i valori attesi per i due flag opzionali:
delay tra richieste consecutive (default 0.0 = back-to-back, P1.5) e warm-up
a criterio misurato (convergenza sul CV delle durate, default P1.4).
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
