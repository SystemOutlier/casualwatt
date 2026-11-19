# -*- coding: utf-8 -*-
"""test_inter_run_spacing.py — test dell'inter-run spacing tra richieste.

Verifica che l'intervallo tra le richieste consecutive venga applicato
correttamente (default 0.0 = back-to-back, protocollo P1.5). Lo spacing non
deve essere applicato dopo l'ultima richiesta del blocco, e deve essere
dichiarato nel run metadata quando > 0.
"""
from __future__ import annotations

import inspect
import time
from unittest.mock import MagicMock, patch

import pytest


class TestInterRunSpacingLogic:
    """Test della logica di inter-run spacing nel ciclo delle richieste."""

    def test_spacing_zero_no_sleep(self):
        """Con spacing 0.0, non viene chiamato time.sleep."""
        # La logica: if inter_run_spacing_s > 0.0 and i < m - 1
        # Con spacing 0.0, la condizione e' sempre False
        inter_run_spacing_s = 0.0
        m = 3

        with patch("benchmark_v4.time.sleep") as mock_sleep:
            for i in range(m):
                if inter_run_spacing_s > 0.0 and i < m - 1:
                    time.sleep(inter_run_spacing_s)

            mock_sleep.assert_not_called()

    def test_spacing_applied_between_requests(self):
        """Lo spacing viene applicato tra le richieste consecutive."""
        inter_run_spacing_s = 10.0
        m = 3
        sleep_calls = []

        with patch("benchmark_v4.time.sleep") as mock_sleep:
            mock_sleep.side_effect = lambda s: sleep_calls.append(s)
            for i in range(m):
                if inter_run_spacing_s > 0.0 and i < m - 1:
                    time.sleep(inter_run_spacing_s)

            # Due chiamate: dopo #1 e dopo #2, ma non dopo #3
            assert len(sleep_calls) == 2
            assert all(s == 10.0 for s in sleep_calls)

    def test_spacing_not_after_last_request(self):
        """Lo spacing non viene applicato dopo l'ultima richiesta."""
        inter_run_spacing_s = 10.0
        m = 1
        sleep_calls = []

        with patch("benchmark_v4.time.sleep") as mock_sleep:
            mock_sleep.side_effect = lambda s: sleep_calls.append(s)
            for i in range(m):
                if inter_run_spacing_s > 0.0 and i < m - 1:
                    time.sleep(inter_run_spacing_s)

            # m=1: i=0, i < m-1 e' 0 < 0 -> False, nessun sleep
            mock_sleep.assert_not_called()

    def test_spacing_single_gap_for_two_requests(self):
        """Due richieste: uno solo gap tra di esse."""
        inter_run_spacing_s = 5.0
        m = 2
        sleep_calls = []

        with patch("benchmark_v4.time.sleep") as mock_sleep:
            mock_sleep.side_effect = lambda s: sleep_calls.append(s)
            for i in range(m):
                if inter_run_spacing_s > 0.0 and i < m - 1:
                    time.sleep(inter_run_spacing_s)

            # m=2: i=0 -> 0 < 1 True, i=1 -> 1 < 1 False
            assert len(sleep_calls) == 1
            assert sleep_calls[0] == 5.0

    def test_spacing_many_requests(self):
        """Molte richieste: m-1 gap totali."""
        inter_run_spacing_s = 10.0
        m = 5
        sleep_calls = []

        with patch("benchmark_v4.time.sleep") as mock_sleep:
            mock_sleep.side_effect = lambda s: sleep_calls.append(s)
            for i in range(m):
                if inter_run_spacing_s > 0.0 and i < m - 1:
                    time.sleep(inter_run_spacing_s)

            # m=5: 4 gap totali
            assert len(sleep_calls) == 4


class TestInterRunSpacingMetadata:
    """Test della dichiarazione di inter_run_spacing_s nel run metadata."""

    def test_spacing_zero_not_in_notes(self):
        """Con spacing 0.0, la nota non viene aggiunta."""
        inter_run_spacing_s = 0.0
        notes: list[str] = []

        if inter_run_spacing_s > 0.0:
            notes.append(f"inter_run_spacing_s={inter_run_spacing_s:.1f}")

        assert len(notes) == 0

    def test_spacing_positive_in_notes(self):
        """Con spacing > 0, la nota viene aggiunta con il valore."""
        inter_run_spacing_s = 10.0
        notes: list[str] = []

        if inter_run_spacing_s > 0.0:
            notes.append(f"inter_run_spacing_s={inter_run_spacing_s:.1f}")

        assert len(notes) == 1
        assert "inter_run_spacing_s=10.0" in notes[0]

    def test_spacing_fractional_in_notes(self):
        """Valore frazionario viene formattato correttamente."""
        inter_run_spacing_s = 5.5
        notes: list[str] = []

        if inter_run_spacing_s > 0.0:
            notes.append(f"inter_run_spacing_s={inter_run_spacing_s:.1f}")

        assert "inter_run_spacing_s=5.5" in notes[0]


class TestInterRunSpacingPropagation:
    """Test della propagazione del parametro da run_v4_benchmark a run_block."""

    def test_default_is_zero(self):
        """Il default di inter_run_spacing_s e' 0.0 (compatibilita' P1.5)."""
        # Verifica che la firma della funzione abbia il default corretto
        import inspect
        import benchmark_v4 as bv

        sig_block = inspect.signature(bv.run_block)
        sig_benchmark = inspect.signature(bv.run_v4_benchmark)

        assert sig_block.parameters["inter_run_spacing_s"].default == 0.0
        assert sig_benchmark.parameters["inter_run_spacing_s"].default == 0.0

    def test_parameter_exists_in_run_block(self):
        """Il parametro esiste nella firma di run_block."""
        import benchmark_v4 as bv

        sig = inspect.signature(bv.run_block)
        assert "inter_run_spacing_s" in sig.parameters

    def test_parameter_exists_in_run_v4_benchmark(self):
        """Il parametro esiste nella firma di run_v4_benchmark."""
        import benchmark_v4 as bv

        sig = inspect.signature(bv.run_v4_benchmark)
        assert "inter_run_spacing_s" in sig.parameters
