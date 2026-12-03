"""Numerical equivalence tests (Fase H.1) for the v2 measurement service.

Verifies that, for the same counter boundaries and the same baseline, the v2
``MeasurementService`` produces gross/baseline/incremental/attribution values
consistent with the legacy formulas (F.0-F.17):

    E_gross       = value_end - value_start
    E_baseline    = P_idle * dt
    E_incremental = E_gross - E_baseline   (signed, never clamped)
    E_attributed  = share * E_incremental, share = workload_cpu_s / system_busy_cpu_s

Note: the v2 baseline (session-matched pre/post, ADR-005) is by design different
from the legacy (median of 3 pre windows). Equivalence is checked on the *shape*
of the calculation given a supplied baseline, not on the baseline protocol.
"""
import unittest

from cwEnergyModular.architecture_v2 import (
    BaselineSnapshot, EnergyReading, MeasurementRequest, MeasurementService,
    MeasurementStatus, WorkloadUsage,
)


class _Source:
    def __init__(self, start_j, end_j, t0=0.0, t1=10.0):
        self._readings = iter((
            EnergyReading(start_j, t0, "emi-counter", "cpu_package", "pkg0"),
            EnergyReading(end_j, t1, "emi-counter", "cpu_package", "pkg0"),
        ))

    def read(self):
        return next(self._readings)


class _Baseline:
    def __init__(self, power_w, stability="stable"):
        self._power = power_w
        self._stability = stability

    def current(self, *, session_id, method, domain):
        return BaselineSnapshot(self._power, method, domain, session_id,
                                "profile-eq", stability=self._stability)


class _Observer:
    def __init__(self, workload_cpu, system_busy):
        self._w = workload_cpu
        self._b = system_busy

    def begin(self, workload_id):
        return workload_id

    def finish(self, observation):
        return WorkloadUsage(self._w, self._b)


def _request():
    return MeasurementRequest("wl-eq", "emi-counter", "cpu_package", "session-eq",
                              result_id="result-eq", run_id="run-eq")


def _run(start_j, end_j, baseline_w, usage=(2.0, 4.0), stability="stable", t0=0.0, t1=10.0):
    svc = MeasurementService(_Source(start_j, end_j, t0, t1),
                             _Baseline(baseline_w, stability), _Observer(*usage))
    return svc.execute(_request(), workload=lambda: None)


class EquivalenceTests(unittest.TestCase):
    def test_gross_baseline_incremental_attribution(self):
        # start=100 J, end=160 J, dt=10 s, P_idle=2 W, usage share=0.5.
        # gross=60, baseline=20, incremental=40, attributed=20.
        result = _run(100.0, 160.0, 2.0)
        self.assertEqual(result.status, MeasurementStatus.COMPLETE)
        self.assertEqual(result.gross_energy.joules, 60.0)
        self.assertEqual(result.baseline_energy.joules, 20.0)
        self.assertEqual(result.incremental_energy.joules, 40.0)
        self.assertEqual(result.attribution.share, 0.5)
        self.assertEqual(result.attribution.energy.joules, 20.0)

    def test_incremental_negative_preserved_not_clamped(self):
        # gross=10, baseline=2*10=20 -> incremental=-10 (signed, F.0).
        result = _run(100.0, 110.0, 2.0)
        self.assertEqual(result.gross_energy.joules, 10.0)
        self.assertEqual(result.incremental_energy.joules, -10.0)
        self.assertLess(result.incremental_energy.joules, 0.0)

    def test_unstable_baseline_not_subtracted(self):
        result = _run(100.0, 160.0, 2.0, stability="unstable")
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertIsNone(result.incremental_energy)
        self.assertIsNone(result.baseline_energy)
        self.assertIn("baseline_not_stable", result.reasons)

    def test_attribution_none_when_usage_denominator_zero(self):
        result = _run(100.0, 160.0, 2.0, usage=(2.0, 0.0))
        self.assertIsNone(result.attribution)
        self.assertIn("cpu_time_share_unavailable_or_zero_denominator", result.reasons)

    def test_no_baseline_gives_incomplete(self):
        svc = MeasurementService(_Source(100.0, 160.0),
                                 _NoBaseline(), _Observer(2.0, 4.0))
        result = svc.execute(_request(), workload=lambda: None)
        self.assertEqual(result.status, MeasurementStatus.INCOMPLETE)
        self.assertIsNone(result.incremental_energy)
        self.assertIn("baseline_unavailable_incremental_not_computed", result.reasons)

    def test_uncertainty_quadrature(self):
        # gross_u = hypot(u_start, u_end); baseline_u = u_w * dt; incremental_u =
        # hypot(gross_u, baseline_u). F.4 quadrature on independent inputs.
        svc = MeasurementService(_SourceWithU(100.0, 160.0, 0.1, 0.1),
                                 _BaselineWithU(2.0, 0.5), _Observer(2.0, 4.0))
        result = svc.execute(_request(), workload=lambda: None)
        import math
        gross_u = math.hypot(0.1, 0.1)
        self.assertAlmostEqual(result.gross_energy.uncertainty_j, gross_u, places=9)
        self.assertAlmostEqual(result.baseline_energy.uncertainty_j, 0.5 * 10.0, places=9)
        self.assertAlmostEqual(result.incremental_energy.uncertainty_j,
                               math.hypot(gross_u, 0.5 * 10.0), places=9)


class _NoBaseline:
    def current(self, *, session_id, method, domain):
        return None


class _SourceWithU:
    def __init__(self, start_j, end_j, u0, u1):
        self._readings = iter((
            EnergyReading(start_j, 0.0, "emi-counter", "cpu_package", "pkg0", uncertainty_j=u0),
            EnergyReading(end_j, 10.0, "emi-counter", "cpu_package", "pkg0", uncertainty_j=u1),
        ))

    def read(self):
        return next(self._readings)


class _BaselineWithU:
    def __init__(self, power_w, u_w):
        self._p = power_w
        self._u = u_w

    def current(self, *, session_id, method, domain):
        return BaselineSnapshot(self._p, method, domain, session_id, "profile-u",
                                uncertainty_w=self._u, stability="stable")


if __name__ == "__main__":
    unittest.main()