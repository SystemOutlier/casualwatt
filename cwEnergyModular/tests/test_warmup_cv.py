# -*- coding: utf-8 -*-
"""test_warmup_cv.py — test del coefficiente di variazione del warm-up.

Verifica che warmup_cv() calcoli correttamente il CV dalle durate del warm-up,
gestisca i casi limite (meno di due durate, durate nulle, media zero) e
restituisca None quando il CV non è definibile.
"""
from __future__ import annotations

import math
import pytest

import machine_state as ms


class TestWarmupCVCalculation:
    """Test del calcolo del CV del warm-up."""

    def test_cv_two_identical_durations(self):
        """Due durate identiche danno CV = 0."""
        warmups = [
            {"total_duration_ns": 1000000000},
            {"total_duration_ns": 1000000000},
        ]
        cv = ms.warmup_cv(warmups)
        assert cv is not None
        assert cv == 0.0

    def test_cv_two_different_durations(self):
        """Due durate diverse danno CV > 0."""
        warmups = [
            {"total_duration_ns": 1000000000},
            {"total_duration_ns": 1200000000},
        ]
        cv = ms.warmup_cv(warmups)
        assert cv is not None
        assert cv > 0.0
        # CV = std / mean; con due valori, std = |a-b| / sqrt(2)
        # mean = 1.1e9, std = 2e8 / sqrt(2) ≈ 1.414e8
        # CV ≈ 1.414e8 / 1.1e9 ≈ 0.1287
        assert 0.12 < cv < 0.14

    def test_cv_three_durations(self):
        """Tre durate: il CV usa la deviazione standard campionaria."""
        warmups = [
            {"total_duration_ns": 1000000000},
            {"total_duration_ns": 1000000000},
            {"total_duration_ns": 1000000000},
        ]
        cv = ms.warmup_cv(warmups)
        assert cv is not None
        assert cv == 0.0

    def test_cv_three_varied_durations(self):
        """Tre durate variabili danno CV > 0."""
        warmups = [
            {"total_duration_ns": 1000000000},
            {"total_duration_ns": 1100000000},
            {"total_duration_ns": 1200000000},
        ]
        cv = ms.warmup_cv(warmups)
        assert cv is not None
        assert cv > 0.0
        # mean = 1.1e9, std = sqrt((1e16 + 0 + 1e16)/2) / 1.1e9
        # std = sqrt(1e16) = 1e8, CV = 1e8 / 1.1e9 ≈ 0.0909
        assert 0.08 < cv < 0.10

    def test_cv_float_durations(self):
        """Durate float sono accettate."""
        warmups = [
            {"total_duration_ns": 1000000000.5},
            {"total_duration_ns": 1000000000.5},
        ]
        cv = ms.warmup_cv(warmups)
        assert cv is not None
        assert cv == 0.0


class TestWarmupCVEdgeCases:
    """Test dei casi limite di warmup_cv()."""

    def test_cv_empty_list(self):
        """Lista vuota restituisce None."""
        assert ms.warmup_cv([]) is None

    def test_cv_single_duration(self):
        """Una sola durata restituisce None (varianza non definibile)."""
        warmups = [
            {"total_duration_ns": 1000000000},
        ]
        assert ms.warmup_cv(warmups) is None

    def test_cv_none_duration(self):
        """Durate None sono escluse dal calcolo."""
        warmups = [
            {"total_duration_ns": None},
            {"total_duration_ns": None},
        ]
        assert ms.warmup_cv(warmups) is None

    def test_cv_mixed_none_and_valid(self):
        """Una durata valida e una None: meno di 2 valide -> None."""
        warmups = [
            {"total_duration_ns": 1000000000},
            {"total_duration_ns": None},
        ]
        assert ms.warmup_cv(warmups) is None

    def test_cv_partial_none(self):
        """Due valide su tre: il CV si calcola sulle due valide."""
        warmups = [
            {"total_duration_ns": 1000000000},
            {"total_duration_ns": None},
            {"total_duration_ns": 1000000000},
        ]
        cv = ms.warmup_cv(warmups)
        assert cv is not None
        assert cv == 0.0

    def test_cv_zero_duration(self):
        """Durate a zero: media zero -> None."""
        warmups = [
            {"total_duration_ns": 0},
            {"total_duration_ns": 0},
        ]
        assert ms.warmup_cv(warmups) is None

    def test_cv_missing_key(self):
        """Record senza total_duration_ns sono trattati come None."""
        warmups = [
            {"repeat": 1},
            {"repeat": 2},
        ]
        assert ms.warmup_cv(warmups) is None

    def test_cv_string_duration_ignored(self):
        """Durate non numeriche sono ignorate."""
        warmups = [
            {"total_duration_ns": "1000000000"},
            {"total_duration_ns": "1200000000"},
        ]
        assert ms.warmup_cv(warmups) is None


class TestWarmupCVFormula:
    """Test della correttezza della formula del CV."""

    def test_cv_formula_matches_manual_calculation(self):
        """Il CV corrisponde al calcolo manuale (std campionario / media)."""
        durations = [100, 200, 300]
        warmups = [{"total_duration_ns": d} for d in durations]
        cv = ms.warmup_cv(warmups)

        # Calcolo manuale
        mean_d = sum(durations) / len(durations)
        variance = sum((d - mean_d) ** 2 for d in durations) / (len(durations) - 1)
        std_d = math.sqrt(variance)
        expected_cv = std_d / mean_d

        assert cv is not None
        assert abs(cv - expected_cv) < 1e-10

    def test_cv_invariance_to_scale(self):
        """Il CV è invariante rispetto alla scala delle durate."""
        warmups_1 = [
            {"total_duration_ns": 100},
            {"total_duration_ns": 200},
        ]
        warmups_1000 = [
            {"total_duration_ns": 100000},
            {"total_duration_ns": 200000},
        ]
        cv_1 = ms.warmup_cv(warmups_1)
        cv_1000 = ms.warmup_cv(warmups_1000)
        assert cv_1 is not None and cv_1000 is not None
        assert abs(cv_1 - cv_1000) < 1e-10

    def test_cv_high_variability(self):
        """Alta variabilità produce CV > 1."""
        warmups = [
            {"total_duration_ns": 100},
            {"total_duration_ns": 900},
        ]
        cv = ms.warmup_cv(warmups)
        assert cv is not None
        # mean = 500, std = |100-900|/sqrt(2) ≈ 565.7, CV ≈ 1.131
        assert 1.1 < cv < 1.2
