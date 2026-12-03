"""Deterministic tests for Fase D derivation and attribution modules.

Verifies the pure per-token estimands (equivalence with the legacy
``benchmark_unified.py`` formulas) and the CPU-busy-time allocation extracted from
``MeasurementService._attribute``.
"""
import unittest

from cwEnergyModular.architecture_v2 import (
    Attribution, EnergyKind, EnergyQuantity, WorkloadUsage, WorkloadUsageStatus,
    allocate_by_cpu_busy_time, energy_per_correct_answer_j,
    energy_per_output_token_j, energy_per_total_token_j,
    kwh_per_million_tokens, tokens_per_joule,
)


class DerivationTests(unittest.TestCase):
    def test_energy_per_total_token_j(self):
        # Legacy: round(e2e_j / tot_tok, 9).
        self.assertEqual(energy_per_total_token_j(60.0, 30), 2.0)
        self.assertEqual(energy_per_total_token_j(1.0, 3), round(1.0 / 3, 9))

    def test_energy_per_total_token_none_when_missing(self):
        self.assertIsNone(energy_per_total_token_j(None, 30))
        self.assertIsNone(energy_per_total_token_j(60.0, 0))
        self.assertIsNone(energy_per_total_token_j(60.0, None))

    def test_energy_per_output_token_j(self):
        self.assertEqual(energy_per_output_token_j(60.0, 20), 3.0)
        self.assertIsNone(energy_per_output_token_j(60.0, 0))
        self.assertIsNone(energy_per_output_token_j(None, 20))

    def test_tokens_per_joule(self):
        # Legacy: round(tot_tok / e2e_j, 9) when e2e_j > 0.
        self.assertEqual(tokens_per_joule(60.0, 30), 0.5)
        self.assertEqual(tokens_per_joule(2.0, 8), 4.0)

    def test_tokens_per_joule_none_when_nonpositive_energy(self):
        self.assertIsNone(tokens_per_joule(0.0, 30))
        self.assertIsNone(tokens_per_joule(-1.0, 30))
        self.assertIsNone(tokens_per_joule(None, 30))
        self.assertIsNone(tokens_per_joule(60.0, 0))

    def test_kwh_per_million_tokens(self):
        # Legacy: round(e2e_j / (3.6 * tot_tok), 12); 1 kWh = 3.6e6 J.
        # 60 J over 30 tokens -> 60/(3.6*30) = 0.555555... kWh/million.
        self.assertEqual(kwh_per_million_tokens(60.0, 30), round(60.0 / (3.6 * 30), 12))
        self.assertEqual(kwh_per_million_tokens(3.6e6, 1_000_000), 1.0)

    def test_kwh_per_million_none_when_missing(self):
        self.assertIsNone(kwh_per_million_tokens(None, 30))
        self.assertIsNone(kwh_per_million_tokens(60.0, 0))

    def test_energy_per_correct_answer_j(self):
        self.assertEqual(energy_per_correct_answer_j(100.0, 4), 25.0)
        self.assertIsNone(energy_per_correct_answer_j(100.0, 0))
        self.assertIsNone(energy_per_correct_answer_j(None, 4))

    def test_reciprocal_consistency(self):
        # energy_per_total_token_j and tokens_per_joule are reciprocals.
        e, t = 60.0, 30
        per_token = energy_per_total_token_j(e, t)
        per_joule = tokens_per_joule(e, t)
        self.assertAlmostEqual(per_token * per_joule, 1.0, places=6)


def _incremental(joules: float) -> EnergyQuantity:
    return EnergyQuantity(joules, EnergyKind.DERIVED, "gross_minus_baseline", "cpu_package")


class AttributionTests(unittest.TestCase):
    def test_allocates_by_cpu_busy_share(self):
        usage = WorkloadUsage(2.0, 4.0)
        reasons = []
        att = allocate_by_cpu_busy_time(_incremental(60.0), usage, reasons)
        self.assertIsNotNone(att)
        self.assertEqual(att.share, 0.5)
        self.assertEqual(att.energy.joules, 30.0)
        self.assertEqual(att.energy.kind, EnergyKind.ATTRIBUTED)
        self.assertEqual(att.energy.method, "cpu_busy_time_proportional_allocation")
        self.assertEqual(reasons, [])
        self.assertIn("proxy", att.energy.notes[0])

    def test_none_when_incremental_missing(self):
        reasons = []
        self.assertIsNone(allocate_by_cpu_busy_time(None, WorkloadUsage(2.0, 4.0), reasons))
        self.assertIn("attribution_requires_incremental_energy", reasons)

    def test_none_when_usage_missing(self):
        reasons = []
        self.assertIsNone(allocate_by_cpu_busy_time(_incremental(60.0), None, reasons))
        self.assertIn("workload_usage_unavailable", reasons)

    def test_none_on_blocking_state(self):
        usage = WorkloadUsage(2.0, 4.0, status=WorkloadUsageStatus.IDENTITY_UNAVAILABLE)
        reasons = []
        self.assertIsNone(allocate_by_cpu_busy_time(_incremental(60.0), usage, reasons))
        self.assertIn("workload_usage_identity_unavailable", reasons)

    def test_none_on_zero_denominator(self):
        usage = WorkloadUsage(2.0, 0.0)
        reasons = []
        self.assertIsNone(allocate_by_cpu_busy_time(_incremental(60.0), usage, reasons))
        self.assertIn("cpu_time_share_unavailable_or_zero_denominator", reasons)

    def test_none_when_workload_exceeds_system(self):
        usage = WorkloadUsage(5.0, 4.0)
        reasons = []
        self.assertIsNone(allocate_by_cpu_busy_time(_incremental(60.0), usage, reasons))
        self.assertIn("workload_cpu_time_exceeds_system_busy_cpu_time", reasons)

    def test_reasons_optional(self):
        # reasons is optional; function must not fail when omitted.
        att = allocate_by_cpu_busy_time(_incremental(60.0), WorkloadUsage(2.0, 4.0))
        self.assertIsNotNone(att)


class ServiceDelegationTests(unittest.TestCase):
    def test_service_attribute_delegates_equivalently(self):
        from cwEnergyModular.architecture_v2.service import MeasurementService
        usage = WorkloadUsage(2.0, 4.0)
        direct = allocate_by_cpu_busy_time(_incremental(60.0), usage, [])
        via_service = MeasurementService._attribute(_incremental(60.0), usage, [])
        self.assertIsNotNone(via_service)
        self.assertEqual(via_service.share, direct.share)
        self.assertEqual(via_service.energy.joules, direct.energy.joules)
        self.assertEqual(via_service.energy.method, direct.energy.method)

    def test_service_attribute_none_equivalence(self):
        from cwEnergyModular.architecture_v2.service import MeasurementService
        self.assertIsNone(MeasurementService._attribute(None, WorkloadUsage(2.0, 4.0), []))


if __name__ == "__main__":
    unittest.main()