"""Tests for descriptive independent-source interval comparisons."""
import unittest

from cwEnergyModular.architecture_v2.domain import EnergyReading
from cwEnergyModular.architecture_v2.validation import CounterInterval, compare_counter_intervals


class SourceComparisonTests(unittest.TestCase):
    def interval(self, method, counter, start_j, end_j, start_s, end_s, start_utc, end_utc,
                 uncertainty=0.1, boundary="cpu-package-0"):
        return CounterInterval(
            EnergyReading(start_j, start_s, method, "cpu_package", counter,
                          uncertainty_j=uncertainty, wall_time_utc=start_utc),
            EnergyReading(end_j, end_s, method, "cpu_package", counter,
                          uncertainty_j=uncertainty, wall_time_utc=end_utc),
            boundary,
        )

    def test_compares_same_boundary_and_propagates_uncertainty(self):
        primary = self.interval("emi-counter", "pkg", 100, 160, 1, 4,
                                "2026-12-02T12:00:00Z", "2026-12-02T12:00:03Z")
        reference = self.interval("external-meter", "meter", 20, 80, 1.1, 4.2,
                                  "2026-12-02T12:00:00.100Z", "2026-12-02T12:00:03.200Z")
        result = compare_counter_intervals(primary, reference)
        self.assertEqual(result.primary_energy_j, 60)
        self.assertEqual(result.reference_energy_j, 60)
        self.assertEqual(result.signed_difference_j, 0)
        self.assertAlmostEqual(result.relative_difference_percent, 0)
        self.assertAlmostEqual(result.start_time_offset_s, -0.1)
        self.assertAlmostEqual(result.end_time_offset_s, -0.2)
        self.assertAlmostEqual(result.combined_uncertainty_j, 0.2)
        self.assertEqual(result.verdict, "descriptive_only")
        self.assertIn("unverified", result.source_independence)
        self.assertEqual(result.as_dict()["schema_version"], "casualwatt.source-comparison/1")

    def test_zero_reference_has_no_relative_percent(self):
        primary = self.interval("emi-counter", "pkg", 1, 2, 1, 2, None, None)
        reference = self.interval("external-meter", "meter", 1, 1, 1, 2, None, None)
        result = compare_counter_intervals(primary, reference)
        self.assertIsNone(result.relative_difference_percent)
        self.assertIsNone(result.start_time_offset_s)

    def test_rejects_same_method_or_different_boundaries(self):
        first = self.interval("emi-counter", "pkg-a", 1, 2, 1, 2, None, None)
        same = self.interval("emi-counter", "pkg-b", 1, 2, 1, 2, None, None)
        with self.assertRaisesRegex(ValueError, "distinct methods"):
            compare_counter_intervals(first, same)
        other = self.interval("external-meter", "meter", 1, 2, 1, 2, None, None,
                              boundary="system-wall")
        with self.assertRaisesRegex(ValueError, "boundaries differ"):
            compare_counter_intervals(first, other)

    def test_rejects_domain_mismatch(self):
        first = self.interval("emi-counter", "pkg", 1, 2, 1, 2, None, None)
        other = CounterInterval(
            EnergyReading(1, 1, "external-meter", "system", "meter"),
            EnergyReading(2, 2, "external-meter", "system", "meter"),
            "cpu-package-0",
        )
        with self.assertRaisesRegex(ValueError, "domains differ"):
            compare_counter_intervals(first, other)


if __name__ == "__main__":
    unittest.main()
