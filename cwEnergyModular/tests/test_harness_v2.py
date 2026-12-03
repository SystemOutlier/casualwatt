"""Contract tests for the LM Evaluation Harness adapter (Fase F.2).

No lm_eval install required: the backend is exercised with an injected runner
fake. Verifies normalization, lazy-unavailable behavior, and that token counts
are never fabricated.
"""
import unittest

from cwEnergyModular.architecture_v2 import HarnessUnavailable, LMEvaluationHarnessBackend


class HarnessAdapterTests(unittest.TestCase):
    def test_run_normalizes_dict_outcome(self):
        backend = LMEvaluationHarnessBackend(
            runner=lambda model, prompt, n: {
                "text": "answer", "prompt_tokens": 12, "completion_tokens": 7,
                "latency_s": 0.3})
        out = backend.run(model="m", prompt="p", temperature=0.0, num_predict=50)
        self.assertEqual(out["text"], "answer")
        self.assertEqual(out["prompt_tokens"], 12)
        self.assertEqual(out["completion_tokens"], 7)
        self.assertEqual(out["latency_s"], 0.3)

    def test_run_wraps_scalar_result(self):
        backend = LMEvaluationHarnessBackend(runner=lambda m, p, n: "plain")
        out = backend.run(model="m", prompt="p", temperature=0.0, num_predict=50)
        self.assertEqual(out["text"], "plain")
        self.assertEqual(out["prompt_tokens"], 0)
        self.assertEqual(out["completion_tokens"], 0)

    def test_missing_counts_never_fabricated(self):
        backend = LMEvaluationHarnessBackend(
            runner=lambda m, p, n: {"text": "x"})
        out = backend.run(model="m", prompt="p", temperature=0.0, num_predict=50)
        self.assertEqual(out["prompt_tokens"], 0)
        self.assertEqual(out["completion_tokens"], 0)

    def test_default_runner_unavailable_raises(self):
        backend = LMEvaluationHarnessBackend()
        with self.assertRaises(HarnessUnavailable):
            backend.run(model="m", prompt="p", temperature=0.0, num_predict=50)


if __name__ == "__main__":
    unittest.main()