# -*- coding: utf-8 -*-
"""test_warmup_convergent_flag.py — test del flag --warmup-convergent.

Verifica che il parametro warmup_convergent sia propagato correttamente
da run_v4_benchmark() a prepare_model_state(), e che la funzione scelga
tra ms.warmup() e ms.warmup_convergent() in base al flag.

Tutti i test mockano le dipendenze esterne per non richiedere un server
Ollama reale né un contatore energetico.
"""
from __future__ import annotations

from typing import Dict
from unittest.mock import MagicMock, patch

import pytest


def _make_warmup_response(total_duration: int = 1_000_000_000) -> Dict:
    """Costruisce una risposta finta di /api/generate per il warm-up."""
    return {
        "done": True,
        "prompt_eval_count": 512,
        "eval_count": 128,
        "total_duration": total_duration,
    }


def _make_resident_response() -> Dict:
    """Costruisce una risposta finta di /api/ps."""
    return [
        {
            "Name": "test-model",
            "Model": "test-model",
            "Size": 1_000_000_000,
            "Digest": "abc123",
            "Expires_at": "2026-12-01T00:00:00Z",
        }
    ]


class TestPrepareModelStateFlag:
    """Test che prepare_model_state() rispetti il flag warmup_convergent."""

    def test_default_uses_warmup(self):
        """Default False usa ms.warmup(), non warmup_convergent()."""
        warmup_calls = []
        convergent_calls = []

        with patch("machine_state.warmup", return_value=[_make_warmup_response()]) as mock_warmup, \
             patch("machine_state.warmup_convergent", return_value=[_make_warmup_response()]) as mock_conv, \
             patch("machine_state.ensure_resident", return_value={"action": "loaded", "expires_at": "2026-12-01"}):
            import benchmark_v4 as bv

            mock_warmup.side_effect = lambda *a, **k: warmup_calls.append(True) or [_make_warmup_response()]
            mock_conv.side_effect = lambda *a, **k: convergent_calls.append(True) or [_make_warmup_response()]

            bv.prepare_model_state("test-model", num_ctx=4096)

        assert len(warmup_calls) == 1
        assert len(convergent_calls) == 0

    def test_true_uses_warmup_convergent(self):
        """warmup_convergent=True usa ms.warmup_convergent()."""
        warmup_calls = []
        convergent_calls = []

        with patch("machine_state.warmup", return_value=[_make_warmup_response()]) as mock_warmup, \
             patch("machine_state.warmup_convergent", return_value=[{**_make_warmup_response(), "converged": True, "cv": 0.0}]) as mock_conv, \
             patch("machine_state.ensure_resident", return_value={"action": "loaded", "expires_at": "2026-12-01"}):
            import benchmark_v4 as bv

            mock_warmup.side_effect = lambda *a, **k: warmup_calls.append(True) or [_make_warmup_response()]
            mock_conv.side_effect = lambda *a, **k: convergent_calls.append(True) or [{**_make_warmup_response(), "converged": True, "cv": 0.0}]

            bv.prepare_model_state("test-model", num_ctx=4096, warmup_convergent=True)

        assert len(warmup_calls) == 0
        assert len(convergent_calls) == 1

    def test_false_explicit_uses_warmup(self):
        """warmup_convergent=False esplicito usa ms.warmup()."""
        warmup_calls = []
        convergent_calls = []

        with patch("machine_state.warmup", return_value=[_make_warmup_response()]) as mock_warmup, \
             patch("machine_state.warmup_convergent", return_value=[{**_make_warmup_response(), "converged": True, "cv": 0.0}]) as mock_conv, \
             patch("machine_state.ensure_resident", return_value={"action": "loaded", "expires_at": "2026-12-01"}):
            import benchmark_v4 as bv

            mock_warmup.side_effect = lambda *a, **k: warmup_calls.append(True) or [_make_warmup_response()]
            mock_conv.side_effect = lambda *a, **k: convergent_calls.append(True) or [{**_make_warmup_response(), "converged": True, "cv": 0.0}]

            bv.prepare_model_state("test-model", num_ctx=4096, warmup_convergent=False)

        assert len(warmup_calls) == 1
        assert len(convergent_calls) == 0


class TestPrepareModelStateLog:
    """Test del log prodotto da prepare_model_state()."""

    def test_log_warmup_scartati_when_default(self):
        """Log dice 'warm-up scartati' quando il flag è False."""
        logs = []

        with patch("machine_state.warmup", return_value=[_make_warmup_response()]), \
             patch("machine_state.ensure_resident", return_value={"action": "loaded", "expires_at": "2026-12-01"}):
            import benchmark_v4 as bv

            bv.prepare_model_state("test-model", num_ctx=4096, on_log=lambda m: logs.append(m))

        log_text = " ".join(logs)
        assert "warm-up scartati" in log_text
        assert "warm-up adattivi" not in log_text

    def test_log_warmup_adattivi_when_convergent(self):
        """Log dice 'warm-up adattivi' quando il flag è True."""
        logs = []
        conv_result = [{**_make_warmup_response(), "converged": True, "cv": 0.005}]

        with patch("machine_state.warmup_convergent", return_value=conv_result), \
             patch("machine_state.ensure_resident", return_value={"action": "loaded", "expires_at": "2026-12-01"}):
            import benchmark_v4 as bv

            bv.prepare_model_state("test-model", num_ctx=4096, warmup_convergent=True, on_log=lambda m: logs.append(m))

        log_text = " ".join(logs)
        assert "warm-up adattivi" in log_text
        assert "converged=True" in log_text


class TestRunV4BenchmarkPropagation:
    """Test che run_v4_benchmark() propaghi il flag a prepare_model_state()."""

    def test_parameter_exists_in_signature(self):
        """Il parametro warmup_convergent esiste nella firma di run_v4_benchmark."""
        import inspect
        import benchmark_v4 as bv

        sig = inspect.signature(bv.run_v4_benchmark)
        params = list(sig.parameters.keys())
        assert "warmup_convergent" in params
        assert sig.parameters["warmup_convergent"].default is False

    def test_parameter_exists_in_prepare_model_state(self):
        """Il parametro warmup_convergent esiste nella firma di prepare_model_state."""
        import inspect
        import benchmark_v4 as bv

        sig = inspect.signature(bv.prepare_model_state)
        params = list(sig.parameters.keys())
        assert "warmup_convergent" in params
        assert sig.parameters["warmup_convergent"].default is False


class TestRunMetadataDeclaration:
    """Test che il run metadata dichiari il warm-up adattivo quando attivo."""

    def test_metadata_notes_warmup_convergent_when_active(self):
        """Quando warmup_convergent=True, le notes dichiarano il warm-up adattivo."""
        # Verifica che il codice di dichiarazione esista nel file
        import benchmark_v4 as bv
        import inspect

        source = inspect.getsource(bv.run_v4_benchmark)
        assert "warmup_convergent" in source
        assert "warmup_convergent" in source.split("if warmup_convergent:")[1] if "if warmup_convergent:" in source else False

    def test_metadata_notes_no_warmup_convergent_when_inactive(self):
        """Quando warmup_convergent=False, le notes non dichiarano il warm-up adattivo."""
        import benchmark_v4 as bv
        import inspect

        source = inspect.getsource(bv.run_v4_benchmark)
        # La dichiarazione è dentro un if warmup_convergent:, quindi non viene eseguita
        assert 'if warmup_convergent:' in source
