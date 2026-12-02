"""Tests for bounded/adaptive baseline window acquisition."""
import unittest

from cwEnergyModular.architecture_v2.domain import EnergyReading
from cwEnergyModular.architecture_v2.acquisition import (
    AdaptiveBaselineWindowCollector,
    AdaptiveWindowConfig,
    CumulativeCounterPowerSampler,
)


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


class FakeCounterSource:
    def __init__(self, timer, watts=10.0):
        self.timer = timer
        self.watts = watts

    def read(self):
        return EnergyReading(
            value_j=self.watts * self.timer.now,
            monotonic_s=self.timer.now,
            method="fake-counter", domain="cpu_package",
            counter_id="fake-cpu0",
        )


class CounterDeltaSamplerTests(unittest.TestCase):
    def test_derives_average_power_from_energy_delta_and_real_time(self):
        timer = FakeTime()
        sampler = CumulativeCounterPowerSampler(
            FakeCounterSource(timer), minimum_interval_s=1.0,
            sleeper=timer.sleep)
        sampler.prepare()
        self.assertAlmostEqual(sampler(), 10.0)
        self.assertAlmostEqual(sampler(), 10.0)

    def test_collector_primes_counter_and_records_average_power(self):
        timer = FakeTime()
        sampler = CumulativeCounterPowerSampler(
            FakeCounterSource(timer, watts=32.0), minimum_interval_s=1.0,
            sleeper=timer.sleep)
        result = AdaptiveBaselineWindowCollector(
            sampler, AdaptiveWindowConfig(
                min_duration_s=3.0, max_duration_s=8.0,
                sample_interval_s=1.0, min_samples=4,
                stability_tail_samples=3, max_tail_cv_percent=1.0,
            ), clock=timer.clock, sleeper=timer.sleep,
        ).collect(window_id="counter-derived")
        self.assertEqual(result.acquisition_status, "locally_stable")
        self.assertTrue(all(abs(x.power_w - 32.0) < 1e-9
                            for x in result.window.observations))
        first = result.window.observations[0]
        self.assertIsNotNone(first.counter_start)
        self.assertIsNotNone(first.counter_end)
        self.assertEqual(first.counter_end.value_j - first.counter_start.value_j, 32.0)

    def test_counter_reset_is_not_clamped(self):
        class ResetSource:
            def __init__(self):
                self.readings = iter([
                    EnergyReading(5.0, 1.0, "fake", "pkg", "counter"),
                    EnergyReading(4.0, 2.0, "fake", "pkg", "counter"),
                ])

            def read(self):
                return next(self.readings)

        sampler = CumulativeCounterPowerSampler(ResetSource())
        sampler.prepare()
        with self.assertRaisesRegex(ValueError, "decreased"):
            sampler()


class AdaptiveCollectorTests(unittest.TestCase):
    def config(self, **overrides):
        values = dict(
            min_duration_s=3.0, max_duration_s=8.0,
            sample_interval_s=1.0, min_samples=4,
            stability_tail_samples=3, max_tail_cv_percent=2.0,
        )
        values.update(overrides)
        return AdaptiveWindowConfig(**values)

    def test_quiet_power_stops_after_minimum_not_at_maximum(self):
        timer = FakeTime()
        collector = AdaptiveBaselineWindowCollector(
            lambda: 25.0, self.config(), clock=timer.clock, sleeper=timer.sleep)
        result = collector.collect(window_id="pre")
        self.assertEqual(result.acquisition_status, "locally_stable")
        self.assertGreaterEqual(result.window.duration_s, 3.0)
        self.assertLess(result.window.duration_s, 8.0)
        self.assertEqual(result.samples, 4)

    def test_sampler_latency_is_subtracted_from_target_period(self):
        timer = FakeTime()

        def slow_sample():
            timer.now += 0.4
            return 25.0

        collector = AdaptiveBaselineWindowCollector(
            slow_sample, self.config(), clock=timer.clock, sleeper=timer.sleep)
        result = collector.collect(window_id="latency")
        timestamps = [sample.monotonic_s for sample in result.window.observations]
        self.assertAlmostEqual(timestamps[1] - timestamps[0], 1.0)
        self.assertEqual(result.acquisition_status, "locally_stable")

    def test_unstable_power_runs_to_hard_limit(self):
        timer = FakeTime()
        values = iter([10.0, 20.0] * 10)
        collector = AdaptiveBaselineWindowCollector(
            lambda: next(values), self.config(), clock=timer.clock, sleeper=timer.sleep)
        result = collector.collect(window_id="pre")
        self.assertEqual(result.acquisition_status, "max_duration_reached")
        self.assertAlmostEqual(result.window.duration_s, 8.0)
        self.assertIn("hard_maximum_duration_reached", result.reasons)

    def test_zero_mean_tail_is_not_declared_stable(self):
        timer = FakeTime()
        collector = AdaptiveBaselineWindowCollector(
            lambda: 0.0, self.config(), clock=timer.clock, sleeper=timer.sleep)
        result = collector.collect(window_id="pre")
        self.assertEqual(result.acquisition_status, "max_duration_reached")
        self.assertIn("tail_cv_not_stable_or_undefined", result.reasons)

    def test_bad_power_is_rejected(self):
        timer = FakeTime()
        collector = AdaptiveBaselineWindowCollector(
            lambda: float("nan"), self.config(), clock=timer.clock, sleeper=timer.sleep)
        result = collector.collect(window_id="bad")
        self.assertEqual(result.acquisition_status, "failed")
        self.assertEqual(result.samples, 0)
        self.assertIn("finite non-negative", result.failure)

    def test_sampler_failure_preserves_partial_observations(self):
        timer = FakeTime()
        samples = iter([12.0, 13.0])

        def sampler():
            try:
                return next(samples)
            except StopIteration:
                raise OSError("counter disconnected")

        result = AdaptiveBaselineWindowCollector(
            sampler, self.config(), clock=timer.clock, sleeper=timer.sleep,
        ).collect(window_id="partial")
        self.assertEqual(result.acquisition_status, "failed")
        self.assertEqual(result.window, None)
        self.assertEqual(tuple(x.power_w for x in result.observations), (12.0, 13.0))
        self.assertEqual(result.samples, 2)
        self.assertIn("counter disconnected", result.failure)

    def test_prepare_failure_returns_sampleless_failure(self):
        class BrokenSampler:
            def prepare(self):
                raise OSError("counter unavailable")

            def __call__(self):
                self.fail("sampler should not run after prepare failure")

        timer = FakeTime()
        result = AdaptiveBaselineWindowCollector(
            BrokenSampler(), self.config(), clock=timer.clock, sleeper=timer.sleep,
        ).collect(window_id="prepare-failure")
        self.assertEqual(result.acquisition_status, "failed")
        self.assertEqual(result.observations, ())
        self.assertIn("counter unavailable", result.failure)

    def test_invalid_configuration_rejected(self):
        with self.assertRaises(ValueError):
            self.config(max_duration_s=2.0)


if __name__ == "__main__":
    unittest.main()
