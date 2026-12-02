"""Deterministic tests for session baseline analysis."""
import unittest

from cwEnergyModular.architecture_v2.baseline import (
    BaselineProtocolConfig,
    BaselineWindow,
    PowerObservation,
    SessionBaselineAnalyzer,
)


def window(name, start, powers, spacing=1.0):
    observations = tuple(
        PowerObservation(start + i * spacing, power)
        for i, power in enumerate(powers)
    )
    end = start + max((len(powers) - 1) * spacing, 1.0)
    return BaselineWindow(name, start, end, observations)


class SessionBaselineAnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.config = BaselineProtocolConfig(
            protocol_version="session-baseline-v2-test",
            min_samples_per_window=4,
            min_window_duration_s=3.0,
            max_cv_percent=5.0,
            max_pre_post_drift_percent=8.0,
            relative_drift_floor_w=1.0,
        )
        self.analyzer = SessionBaselineAnalyzer(self.config)

    def analyze(self, pre, post):
        return self.analyzer.analyze(
            pre=pre, post=post, method="fake-counter",
            domain="cpu_package", session_id="session-a", profile_id="profile-a",
        )

    def test_stable_matched_pair_returns_median_midpoint_and_provenance(self):
        result = self.analyze(
            window("pre", 1, [9.9, 10.0, 10.1, 10.0]),
            window("post", 10, [10.0, 10.1, 9.9, 10.0]),
        )
        self.assertEqual(result.snapshot.stability, "stable")
        self.assertAlmostEqual(result.snapshot.power_w, 10.0)
        self.assertEqual(result.snapshot.session_id, "session-a")
        self.assertEqual(result.snapshot.protocol_version, "session-baseline-v2-test")
        self.assertGreaterEqual(result.snapshot.uncertainty_w, 0.0)

    def test_pre_post_drift_rejects_baseline_even_when_windows_are_quiet(self):
        result = self.analyze(
            window("pre", 1, [10.0, 10.0, 10.0, 10.0]),
            window("post", 10, [14.0, 14.0, 14.0, 14.0]),
        )
        self.assertEqual(result.snapshot.stability, "unstable")
        self.assertIn("pre_post_drift_exceeds_limit", result.reasons)

    def test_high_within_window_cv_rejects_baseline(self):
        result = self.analyze(
            window("pre", 1, [1.0, 15.0, 1.0, 15.0]),
            window("post", 10, [1.0, 15.0, 1.0, 15.0]),
        )
        self.assertEqual(result.snapshot.stability, "unstable")
        self.assertIn(
            "within_window_variability_exceeds_limit_or_undefined",
            result.reasons)

    def test_short_window_is_insufficient_not_stable(self):
        result = self.analyze(
            window("pre", 1, [10.0, 10.0]),
            window("post", 10, [10.0, 10.0]),
        )
        self.assertEqual(result.snapshot.stability, "insufficient_data")
        self.assertIn("pre_insufficient_samples", result.reasons)
        self.assertIn("post_insufficient_duration", result.reasons)

    def test_zero_mean_cv_is_undefined_and_not_accepted(self):
        result = self.analyze(
            window("pre", 1, [0.0, 0.0, 0.0, 0.0]),
            window("post", 10, [0.0, 0.0, 0.0, 0.0]),
        )
        self.assertIsNone(result.pre_cv_percent)
        self.assertEqual(result.snapshot.stability, "unstable")

    def test_duplicate_window_ids_are_rejected(self):
        w = window("same", 1, [10.0] * 4)
        with self.assertRaises(ValueError):
            self.analyze(w, w)

    def test_repeated_blocks_use_phase_medians_and_preserve_between_block_variability(self):
        result = self.analyzer.analyze_blocks(
            pre=(window("pre-1", 1, [9.9, 10.0, 10.1, 10.0]),
                 window("pre-2", 6, [10.0, 10.1, 9.9, 10.0])),
            post=(window("post-1", 12, [10.0, 10.1, 9.9, 10.0]),
                  window("post-2", 17, [10.1, 10.0, 9.9, 10.0])),
            method="fake-counter", domain="cpu_package", session_id="session-a",
            profile_id="profile-a",
        )
        self.assertEqual(result.snapshot.stability, "stable")
        self.assertAlmostEqual(result.snapshot.power_w, 10.0)
        self.assertAlmostEqual(result.pre_median_w, 10.0)
        self.assertEqual(result.reasons, ())

    def test_inconsistent_repeated_blocks_fail_the_phase_stability_gate(self):
        result = self.analyzer.analyze_blocks(
            pre=(window("pre-1", 1, [10.0] * 4), window("pre-2", 6, [12.0] * 4)),
            post=(window("post-1", 12, [10.0] * 4), window("post-2", 17, [12.0] * 4)),
            method="fake-counter", domain="cpu_package", session_id="session-a",
            profile_id="profile-a",
        )
        self.assertEqual(result.snapshot.stability, "unstable")
        self.assertIn("pre_between_block_variability_exceeds_limit_or_undefined", result.reasons)

    def test_quiet_block_medians_do_not_hide_high_within_block_variability(self):
        noisy = [8.0, 12.0, 8.0, 12.0]
        result = self.analyzer.analyze_blocks(
            pre=(window("pre-1", 1, noisy), window("pre-2", 6, noisy)),
            post=(window("post-1", 12, noisy), window("post-2", 17, noisy)),
            method="fake-counter", domain="cpu_package", session_id="session-a",
            profile_id="profile-a",
        )
        self.assertEqual(result.snapshot.stability, "unstable")
        self.assertIn("pre_block_0_within_window_variability_exceeds_limit_or_undefined", result.reasons)

    def test_observation_outside_bounds_is_rejected(self):
        with self.assertRaises(ValueError):
            BaselineWindow("bad", 1.0, 3.0, (
                PowerObservation(0.5, 2.0), PowerObservation(2.0, 2.0),
            ))

    def test_negative_or_nonfinite_power_is_rejected(self):
        with self.assertRaises(ValueError):
            PowerObservation(1.0, -0.1)
        with self.assertRaises(ValueError):
            PowerObservation(1.0, float("nan"))


if __name__ == "__main__":
    unittest.main()
