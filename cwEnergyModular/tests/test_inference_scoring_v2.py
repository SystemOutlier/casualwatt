"""Deterministic tests for Fase F inference backend and robust scoring.

No network: the Ollama backend is exercised with an injected poster fake. Scoring
verifies robustness properties (ADR-019): reference validation, tool
verifiability, non-finite rejection, traceable reasons.
"""
import unittest

from cwEnergyModular.architecture_v2 import (
    ExactMatchScorer, OllamaBackend, RobustAnswerScorer, ScoreResult,
)
from cwEnergyModular.architecture_v2.evaluation import EvaluationOutcome


class _FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def _poster(data):
    def _post(endpoint, json=None, timeout=None):
        return _FakeResponse(data)
    return _post


class OllamaBackendTests(unittest.TestCase):
    def test_run_normalizes_outcome(self):
        backend = OllamaBackend(
            host="http://fake:11434",
            poster=_poster({"response": "ciao", "prompt_eval_count": 10, "eval_count": 20}),
        )
        out = backend.run(model="m", prompt="p", temperature=0.0, num_predict=160)
        self.assertEqual(out["text"], "ciao")
        self.assertEqual(out["prompt_tokens"], 10)
        self.assertEqual(out["completion_tokens"], 20)
        self.assertIn("latency_s", out)
        self.assertEqual(out["raw"]["response"], "ciao")

    def test_run_defaults_when_counts_missing(self):
        # Missing token counts are never estimated: they stay 0 (P2.6).
        backend = OllamaBackend(host="http://fake:11434", poster=_poster({"response": "x"}))
        out = backend.run(model="m", prompt="p", temperature=0.0, num_predict=160)
        self.assertEqual(out["prompt_tokens"], 0)
        self.assertEqual(out["completion_tokens"], 0)


class ExactMatchScorerTests(unittest.TestCase):
    def test_correct_and_incorrect(self):
        scorer = ExactMatchScorer()
        self.assertEqual(scorer.score("ciao", "ciao").outcome, EvaluationOutcome.CORRECT)
        self.assertEqual(scorer.score("ciao", "hello").outcome, EvaluationOutcome.INCORRECT)

    def test_case_insensitive_and_trimmed(self):
        scorer = ExactMatchScorer()
        self.assertEqual(scorer.score("  CIAO ", "ciao").outcome, EvaluationOutcome.CORRECT)

    def test_invalid_reference_abstains(self):
        scorer = ExactMatchScorer()
        res = scorer.score("ciao", None)
        self.assertEqual(res.outcome, EvaluationOutcome.ABSTAINED)
        self.assertEqual(res.reason, "reference_not_valid")
        self.assertIsNone(res.score)

    def test_traceable_fields(self):
        res = ExactMatchScorer().score("ciao", "ciao")
        self.assertEqual(res.scorer_id, "exact-match")
        self.assertEqual(res.scorer_version, "1")


class RobustAnswerScorerTests(unittest.TestCase):
    def test_tool_not_verifiable_abstains(self):
        scorer = RobustAnswerScorer()
        res = scorer.score("ciao", "ciao", tool_verified=False)
        self.assertEqual(res.outcome, EvaluationOutcome.ABSTAINED)
        self.assertEqual(res.reason, "tool_call_not_verifiable")

    def test_invalid_reference_abstains(self):
        scorer = RobustAnswerScorer()
        res = scorer.score("ciao", "  ")
        self.assertEqual(res.outcome, EvaluationOutcome.ABSTAINED)
        self.assertEqual(res.reason, "reference_not_valid")

    def test_negation_flagged_ambiguous(self):
        scorer = RobustAnswerScorer()
        res = scorer.score("non ciao", "ciao")
        self.assertEqual(res.outcome, EvaluationOutcome.INCORRECT)
        self.assertEqual(res.reason, "ambiguous_negation")

    def test_correct_match(self):
        res = RobustAnswerScorer().score("ciao", "ciao")
        self.assertEqual(res.outcome, EvaluationOutcome.CORRECT)
        self.assertEqual(res.score, 1.0)

    def test_non_finite_score_rejected(self):
        # ScoreResult rejects NaN/inf (ADR-019: non-finite values never enter).
        with self.assertRaises(ValueError):
            ScoreResult(EvaluationOutcome.CORRECT, float("nan"), "x", "s", "1")

    def test_excluded_requires_reason(self):
        with self.assertRaises(ValueError):
            ScoreResult(EvaluationOutcome.EXCLUDED, None, "x", "s", "1")


if __name__ == "__main__":
    unittest.main()