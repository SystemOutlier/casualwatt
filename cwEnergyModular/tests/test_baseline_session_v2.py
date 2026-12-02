"""State and chronology tests for the pre/workload/post baseline coordinator."""
import unittest

from cwEnergyModular.architecture_v2.acquisition import (
    AdaptiveBaselineWindowCollector,
    AdaptiveWindowConfig,
)
from cwEnergyModular.architecture_v2.baseline import (
    BaselineProtocolConfig,
    SessionBaselineAnalyzer,
)
from cwEnergyModular.architecture_v2.baseline_session import (
    BaselineSessionState,
    BaselineSessionWorkflow,
)


class VirtualClock:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def make_workflow(clock):
    collector = AdaptiveBaselineWindowCollector(
        lambda: 10.0,
        AdaptiveWindowConfig(
            min_duration_s=3.0, max_duration_s=6.0,
            sample_interval_s=1.0, min_samples=4,
            stability_tail_samples=3, max_tail_cv_percent=1.0,
        ),
        clock=clock.clock, sleeper=clock.sleep,
    )
    analyzer = SessionBaselineAnalyzer(BaselineProtocolConfig(
        protocol_version="session-baseline-v2",
        min_samples_per_window=4,
        min_window_duration_s=3.0,
        max_cv_percent=2.0,
        max_pre_post_drift_percent=5.0,
        relative_drift_floor_w=1.0,
    ))
    return BaselineSessionWorkflow(
        session_id="run-001", profile_id="cpu-idle-v1",
        method="test-counter", domain="cpu_package",
        collector=collector, analyzer=analyzer,
    )


class BaselineSessionWorkflowTests(unittest.TestCase):
    def test_failed_windows_are_retained_without_baseline_analysis(self):
        clock = VirtualClock()

        samples = iter([10.0])

        def disconnected_counter():
            try:
                return next(samples)
            except StopIteration:
                raise OSError("counter disconnected")

        collector = AdaptiveBaselineWindowCollector(
            disconnected_counter,
            AdaptiveWindowConfig(
                min_duration_s=3.0, max_duration_s=6.0,
                sample_interval_s=1.0, min_samples=4,
                stability_tail_samples=3, max_tail_cv_percent=1.0,
            ),
            clock=clock.clock, sleeper=clock.sleep,
        )
        workflow = BaselineSessionWorkflow(
            session_id="run-failed", profile_id="cpu-idle-v1",
            method="test-counter", domain="cpu_package", collector=collector,
            analyzer=SessionBaselineAnalyzer(BaselineProtocolConfig(
                protocol_version="session-baseline-v2",
                min_samples_per_window=4, min_window_duration_s=3.0,
                max_cv_percent=2.0, max_pre_post_drift_percent=5.0,
                relative_drift_floor_w=1.0,
            )),
        )
        pre = workflow.begin()
        self.assertEqual(pre.acquisition_status, "failed")
        clock.sleep(1.0)
        result = workflow.finish()
        self.assertEqual(result.post_acquisition.acquisition_status, "failed")
        self.assertIsNone(result.analysis)
        self.assertEqual(result.pre_acquisition.failure, "OSError: counter disconnected")
        self.assertEqual(result.post_acquisition.failure, "OSError: counter disconnected")
        self.assertEqual(tuple(x.power_w for x in result.pre_acquisition.observations), (10.0,))

    def test_pre_workload_then_post_workload_produces_stable_snapshot(self):
        clock = VirtualClock()
        workflow = make_workflow(clock)
        pre = workflow.begin()
        self.assertEqual(workflow.state, BaselineSessionState.PRE_CAPTURED)
        self.assertEqual(pre.window.window_id, "run-001:pre")

        # Represents caller-owned workload duration between the two captures.
        clock.sleep(2.0)
        result = workflow.finish()
        self.assertEqual(workflow.state, BaselineSessionState.COMPLETE)
        self.assertEqual(result.post_acquisition.window.window_id, "run-001:post")
        self.assertGreaterEqual(
            result.post_acquisition.window.start_monotonic_s,
            result.pre_acquisition.window.end_monotonic_s,
        )
        self.assertEqual(result.analysis.snapshot.stability, "stable")
        self.assertEqual(result.analysis.snapshot.session_id, "run-001")

    def test_finish_before_begin_is_rejected(self):
        workflow = make_workflow(VirtualClock())
        with self.assertRaises(RuntimeError):
            workflow.finish()

    def test_begin_is_single_use(self):
        workflow = make_workflow(VirtualClock())
        workflow.begin()
        with self.assertRaises(RuntimeError):
            workflow.begin()

    def test_finish_is_single_use(self):
        clock = VirtualClock()
        workflow = make_workflow(clock)
        workflow.begin()
        clock.sleep(1.0)
        workflow.finish()
        with self.assertRaises(RuntimeError):
            workflow.finish()


if __name__ == "__main__":
    unittest.main()
