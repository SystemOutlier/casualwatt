"""Contract tests for the Linux powercap RAPL v2 adapter."""
import unittest

from cwEnergyModular.architecture_v2.adapters import (
    EnergySourceUnavailable,
    LinuxRAPLEnergySource,
)


class FakeRAPLBackend:
    available = True
    notes = []
    def __init__(self, value=0.0, diagnostic=None):
        self.value = value
        self.diagnostic = diagnostic or {
            "available": True, "method": "rapl", "path": "/fake/powercap",
            "zones": [{
                "name": "package-0", "path": "/fake/powercap/intel-rapl:0",
                "max_energy_uj": 262143328,
            }],
        }
        self.closed = False

    def diagnose(self):
        return self.diagnostic

    def read_cumulative_energy_j(self):
        return self.value

    def close(self):
        self.closed = True


class LinuxRAPLEnergySourceTests(unittest.TestCase):
    def test_maps_cumulative_j_and_discovered_zone_identity(self):
        backend = FakeRAPLBackend(value=18.75)
        source = LinuxRAPLEnergySource(
            backend, clock=lambda: 4.5,
            wall_clock=lambda: "2026-12-02T12:00:00Z",
        )
        reading = source.read()
        self.assertEqual(reading.value_j, 18.75)
        self.assertEqual(reading.monotonic_s, 4.5)
        self.assertEqual(reading.wall_time_utc, "2026-12-02T12:00:00Z")
        self.assertEqual(reading.method, "rapl")
        self.assertEqual(reading.domain, "cpu_package")
        self.assertIn("package-0", reading.counter_id)
        self.assertEqual(reading.backend_version, "rapl-powercap/2")
        self.assertIsNone(reading.raw_value)
        self.assertIsNone(reading.uncertainty_j)

    def test_zero_j_is_a_valid_counter_read(self):
        source = LinuxRAPLEnergySource(FakeRAPLBackend(0.0), clock=lambda: 1.0)
        self.assertEqual(source.read().value_j, 0.0)

    def test_unavailable_backend_raises_not_zero(self):
        backend = FakeRAPLBackend()
        backend.available = False
        backend.notes = ["powercap permission denied"]
        with self.assertRaisesRegex(EnergySourceUnavailable, "permission denied"):
            LinuxRAPLEnergySource(backend).read()

    def test_backend_read_failure_is_not_zero(self):
        backend = FakeRAPLBackend()
        backend.read_cumulative_energy_j = lambda: None
        with self.assertRaises(EnergySourceUnavailable):
            LinuxRAPLEnergySource(backend).read()

    def test_identity_required(self):
        backend = FakeRAPLBackend(diagnostic={"path": "/fake", "zones": []})
        with self.assertRaisesRegex(EnergySourceUnavailable, "identity unavailable"):
            LinuxRAPLEnergySource(backend).read()

    def test_close_delegates(self):
        backend = FakeRAPLBackend()
        LinuxRAPLEnergySource(backend).close()
        self.assertTrue(backend.closed)


if __name__ == "__main__":
    unittest.main()
