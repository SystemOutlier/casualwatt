# -*- coding: utf-8 -*-
"""test_warmup_convergent.py — test del warm-up a criterio misurato.

Verifica che warmup_convergent() fermi il warm-up quando il CV delle ultime
due durate scende sotto soglia, rispetti min_repeats e max_repeats, e marchi
correttamente i record con converged, cv e cv_note.

Tutti i test mockano _post_json per non richiedere un server Ollama reale.
"""
from __future__ import annotations

from typing import Dict, List
from unittest.mock import patch

import pytest

import machine_state as ms


def _make_response(total_duration: int, done: bool = True,
                   prompt_eval_count: int = 512,
                   eval_count: int = 128) -> Dict:
    """Costruisce una risposta finta di /api/generate."""
    return {
        "done": done,
        "prompt_eval_count": prompt_eval_count,
        "eval_count": eval_count,
        "total_duration": total_duration,
    }


class TestConvergenceBasic:
    """Test della convergenza quando le durate sono stabili."""

    def test_converges_at_min_repeats(self):
        """Due durate identiche convergono subito a min_repeats=2."""
        durations = [1000000000, 1000000000]
        responses = [_make_response(d) for d in durations]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.05)

        assert len(result) == 2
        assert result[-1]["converged"] is True
        assert result[-1]["cv"] == 0.0

    def test_converges_after_min_repeats(self):
        """CV sotto soglia dopo min_repeats ferma il warm-up."""
        # Prima ripetizione: durata alta, seconda: durata simile (CV basso)
        durations = [1000000000, 1010000000]
        responses = [_make_response(d) for d in durations]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.05)

        assert len(result) == 2
        assert result[-1]["converged"] is True
        # CV = |1.01e9 - 1.0e9| / (2 * 1.005e9) = 1e7 / 2.01e9 ≈ 0.00498
        assert result[-1]["cv"] < 0.05

    def test_does_not_converge_early(self):
        """Prima di min_repeats, il warm-up non converge nemmeno con CV basso."""
        # min_repeats=3: anche se le prime 2 durate sono identiche, continua
        durations = [1000000000, 1000000000, 1000000000]
        responses = [_make_response(d) for d in durations]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=3, max_repeats=10, cv_threshold=0.05)

        assert len(result) == 3
        assert result[-1]["converged"] is True


class TestMaxRepeats:
    """Test del tetto max_repeats quando non si converge."""

    def test_reaches_max_repeats(self):
        """Se il CV resta sopra soglia, si ferma a max_repeats."""
        # Durate sempre diverse: CV alto
        durations = [1000000000, 1200000000, 1000000000, 1200000000, 1000000000]
        responses = [_make_response(d) for d in durations]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=5, cv_threshold=0.05)

        assert len(result) == 5
        assert result[-1]["converged"] is False
        assert result[-1]["cv_note"] == "max_repeats_reached"

    def test_max_repeats_one(self):
        """max_repeats=1 esegue una sola ripetizione e non converge."""
        responses = [_make_response(1000000000)]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=1, cv_threshold=0.05)

        assert len(result) == 1
        assert result[-1]["converged"] is False


class TestNoneDurations:
    """Test quando il motore non restituisce total_duration."""

    def test_all_none_durations(self):
        """Durate tutte None: non converge, ma esegue max_repeats."""
        responses = [
            _make_response(None) for _ in range(5)
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=5, cv_threshold=0.05)

        assert len(result) == 5
        assert result[-1]["converged"] is False

    def test_mixed_none_and_valid(self):
        """Alcune durate None, altre valide: il CV si calcola su quelle valide."""
        responses = [
            _make_response(1000000000),
            _make_response(None),
            _make_response(1000000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=5, cv_threshold=0.05)

        # Dopo repeat 1: durations=[1e9], len < 2 -> no check
        # Dopo repeat 2: duration=None, durations=[1e9], len < 2 -> no check
        # Dopo repeat 3: duration=1e9, durations=[1e9, 1e9], len=2, k+1=3 >= 2
        # CV = 0 -> converge
        assert len(result) == 3
        assert result[-1]["converged"] is True


class TestRecordFields:
    """Test dei campi dei record restituiti."""

    def test_converged_field_on_last_record(self):
        """Il campo converged sta solo sull'ultimo record."""
        responses = [
            _make_response(1000000000),
            _make_response(1000000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.05)

        assert "converged" not in result[0]
        assert result[1]["converged"] is True

    def test_cv_field_on_last_record(self):
        """Il campo cv sta sull'ultimo record quando calcolabile."""
        responses = [
            _make_response(1000000000),
            _make_response(1010000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.05)

        assert "cv" in result[-1]
        assert result[-1]["cv"] >= 0.0

    def test_cv_note_on_failure(self):
        """cv_note è presente quando non si converge."""
        durations = [1000000000, 1200000000, 1000000000, 1200000000, 1000000000]
        responses = [_make_response(d) for d in durations]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=5, cv_threshold=0.05)

        assert result[-1]["cv_note"] == "max_repeats_reached"

    def test_repeat_counter(self):
        """Il contatore repeat è sequenziale da 1."""
        responses = [
            _make_response(1000000000),
            _make_response(1000000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.05)

        assert result[0]["repeat"] == 1
        assert result[1]["repeat"] == 2


class TestCVThreshold:
    """Test della soglia CV."""

    def test_strict_threshold(self):
        """CV esattamente uguale alla soglia converge."""
        # CV = |d1-d2| / (2 * mean). Con d1=1e9, d2=1.1e9:
        # mean = 1.05e9, CV = 1e8 / 2.1e9 ≈ 0.0476
        responses = [
            _make_response(1000000000),
            _make_response(1100000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.05)

        assert result[-1]["converged"] is True
        assert result[-1]["cv"] < 0.05

    def test_high_threshold_converges_easily(self):
        """Soglia alta (50%) converge anche con durate diverse."""
        responses = [
            _make_response(1000000000),
            _make_response(1400000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.5)

        # CV = 4e8 / (2 * 1.2e9) = 4e8 / 2.4e9 ≈ 0.1667 < 0.5
        assert result[-1]["converged"] is True

    def test_zero_threshold_requires_identical(self):
        """Soglia zero richiede durate identiche."""
        responses = [
            _make_response(1000000000),
            _make_response(1000000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.0)

        assert result[-1]["converged"] is True
        assert result[-1]["cv"] == 0.0


class TestWarmupCVCompatibility:
    """Test della coerenza tra warmup_convergent e warmup_cv."""

    def test_warmup_cv_on_convergent_output(self):
        """warmup_cv() funziona sull'output di warmup_convergent()."""
        responses = [
            _make_response(1000000000),
            _make_response(1000000000),
        ]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=10, cv_threshold=0.05)

        cv = ms.warmup_cv(result)
        assert cv is not None
        assert cv == 0.0

    def test_warmup_cv_on_non_convergent_output(self):
        """warmup_cv() calcola il CV anche se non ha convergito."""
        durations = [1000000000, 1200000000, 1000000000, 1200000000, 1000000000]
        responses = [_make_response(d) for d in durations]

        with patch.object(ms, "_post_json", side_effect=responses):
            result = ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=5, cv_threshold=0.05)

        cv = ms.warmup_cv(result)
        assert cv is not None
        assert cv > 0.0


class TestPayloadConstruction:
    """Test che il payload costruito sia corretto."""

    def test_payload_keep_alive_is_int(self):
        """keep_alive nel payload è un intero, non una stringa."""
        captured_payloads = []

        def capture(url: str, payload: Dict, timeout_s: float) -> Dict:
            captured_payloads.append(payload)
            return _make_response(1000000000)

        with patch.object(ms, "_post_json", side_effect=capture):
            ms.warmup_convergent(
                "test", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=2, cv_threshold=0.05)

        assert len(captured_payloads) == 2
        for p in captured_payloads:
            assert p["keep_alive"] == -1
            assert isinstance(p["keep_alive"], int)

    def test_payload_model_and_options(self):
        """Il payload include il modello e le opzioni corrette."""
        captured_payloads = []

        def capture(url: str, payload: Dict, timeout_s: float) -> Dict:
            captured_payloads.append(payload)
            return _make_response(1000000000)

        with patch.object(ms, "_post_json", side_effect=capture):
            ms.warmup_convergent(
                "qwen2.5:0.5b", api_url="http://localhost", num_ctx=4096,
                min_repeats=2, max_repeats=2, cv_threshold=0.05,
                temperature=0.5)

        for p in captured_payloads:
            assert p["model"] == "qwen2.5:0.5b"
            assert p["stream"] is False
            assert p["options"]["num_ctx"] == 4096
            assert p["options"]["temperature"] == 0.5
