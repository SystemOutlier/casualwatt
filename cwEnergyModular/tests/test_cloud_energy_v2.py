"""Deterministic tests for Fase G cloud/modelled energy estimators.

No network, no EcoLogits install: the EcoLogits adapter is exercised with an
injected backend fake. Verifies modelled kind, explicit assumptions, None when
unavailable, and that cloud/network/local domains stay separate (no summing).
"""
import unittest

from cwEnergyModular.architecture_v2 import (
    AnalyticalCloudEstimator, AnalyticalParams, EnergyKind,
    EcoloCloudEstimator, NetworkEnergyEstimator, NetworkParams,
)


class _FakeEcoResult:
    def __init__(self, energy_j, notes=None):
        self.energy_j = energy_j
        self.notes = notes or []


class EcoloCloudEstimatorTests(unittest.TestCase):
    def test_returns_modelled_quantity(self):
        est = EcoloCloudEstimator(backend=lambda *a, **k: _FakeEcoResult(12.5, ["ok"]))
        q = est.estimate(model_name="gpt-x", prompt_tokens=100,
                         completion_tokens=50, duration_s=1.2, provider="groq")
        self.assertIsNotNone(q)
        self.assertEqual(q.kind, EnergyKind.MODELLED)
        self.assertEqual(q.domain, "cloud_server")
        self.assertEqual(q.joules, 12.5)
        self.assertIn("modelled", q.notes[0])

    def test_none_when_unavailable(self):
        # Missing estimate is None, never zero (AGENTS.md rule 6).
        est = EcoloCloudEstimator(backend=lambda *a, **k: _FakeEcoResult(None))
        q = est.estimate(model_name="m", prompt_tokens=1, completion_tokens=1,
                         duration_s=0.1)
        self.assertIsNone(q)

    def test_notes_carry_assumptions(self):
        est = EcoloCloudEstimator(backend=lambda *a, **k: _FakeEcoResult(5.0, ["n1"]))
        q = est.estimate(model_name="m", prompt_tokens=1, completion_tokens=1,
                         duration_s=0.1, provider="openai")
        self.assertTrue(any("provider=openai" in n for n in q.notes))
        self.assertTrue(any("not attributed" in n for n in q.notes))


class AnalyticalEstimatorTests(unittest.TestCase):
    def test_prefill_decode_split(self):
        est = AnalyticalCloudEstimator()
        params = AnalyticalParams(
            prefill_power_w=100.0, decode_power_w=50.0,
            prefill_duration_s=2.0, decode_duration_s=10.0, pue=1.2)
        q = est.estimate(params)
        # E = 1.2 * (100*2 + 50*10) = 1.2 * 700 = 840 J.
        self.assertEqual(q.joules, 840.0)
        self.assertEqual(q.kind, EnergyKind.MODELLED)
        self.assertTrue(any("prefill_j=200" in n for n in q.notes))
        self.assertTrue(any("decode_j=500" in n for n in q.notes))

    def test_pue_below_one_rejected(self):
        with self.assertRaises(ValueError):
            AnalyticalParams(100.0, 50.0, 2.0, 10.0, pue=0.5)

    def test_negative_power_rejected(self):
        with self.assertRaises(ValueError):
            AnalyticalParams(-1.0, 50.0, 2.0, 10.0)


class NetworkEstimatorTests(unittest.TestCase):
    def test_separate_boundary(self):
        est = NetworkEnergyEstimator()
        q = est.estimate(NetworkParams(bytes_transferred=1000, joules_per_byte=0.5))
        self.assertEqual(q.joules, 500.0)
        self.assertEqual(q.kind, EnergyKind.MODELLED)
        self.assertEqual(q.domain, "network")
        self.assertTrue(any("separate boundary" in n for n in q.notes))

    def test_no_validated_default_coefficient(self):
        # The estimator requires an explicit coefficient; no hidden default.
        est = NetworkEnergyEstimator()
        q = est.estimate(NetworkParams(bytes_transferred=10, joules_per_byte=0.0))
        self.assertEqual(q.joules, 0.0)
        self.assertTrue(any("no validated" in n for n in q.notes))


class NoDoubleCountingTests(unittest.TestCase):
    def test_domains_are_distinct(self):
        # Cloud server and network are different domains; a caller must not sum
        # them into a single total without declaring the boundary.
        eco = EcoloCloudEstimator(backend=lambda *a, **k: _FakeEcoResult(10.0))
        cloud_q = eco.estimate(model_name="m", prompt_tokens=1,
                               completion_tokens=1, duration_s=0.1)
        net_q = NetworkEnergyEstimator().estimate(
            NetworkParams(bytes_transferred=100, joules_per_byte=0.1))
        self.assertEqual(cloud_q.domain, "cloud_server")
        self.assertEqual(net_q.domain, "network")
        self.assertNotEqual(cloud_q.domain, net_q.domain)


if __name__ == "__main__":
    unittest.main()