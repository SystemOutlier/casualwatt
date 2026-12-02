"""Adapter contract tests with a deterministic fake EMI backend."""
import unittest
from types import SimpleNamespace

from cwEnergyModular.architecture_v2.adapters.windows_emi import (
    EnergySourceUnavailable,
    WindowsEMIEnergySource,
)


class FakeBackend:
    available = True
    last_error = None
    device_path = r"\\?\emi\cpu0"
    metadata = SimpleNamespace(hardware_oem="OEM", hardware_model="CPU")
    pkg_channel = SimpleNamespace(name="Package0_PKG", unit=0)

    def __init__(self, domains):
        self.domains = domains
        self.closed = False

    def read_domains(self):
        return self.domains

    def close(self):
        self.closed = True


class WindowsEMISourceTests(unittest.TestCase):
    def test_maps_one_atomic_pkg_read_and_preserves_raw_pwh(self):
        backend = FakeBackend({"pkg": (12.5, 987654, 3472222222)})
        source = WindowsEMIEnergySource(
            backend, clock=lambda: 50.25,
            wall_clock=lambda: "2026-12-02T12:00:00Z",
        )
        reading = source.read()
        self.assertEqual(reading.value_j, 12.5)
        self.assertEqual(reading.raw_value, 3472222222)
        self.assertEqual(reading.raw_unit, "pWh")
        self.assertEqual(reading.monotonic_s, 50.25)
        self.assertEqual(reading.wall_time_utc, "2026-12-02T12:00:00Z")
        self.assertEqual(reading.method, "emi-counter")
        self.assertEqual(reading.domain, "cpu_package")
        self.assertIn("Package0_PKG", reading.counter_id)
        self.assertEqual(reading.backend_version, "emi-reader/2")
        self.assertIsNone(reading.uncertainty_j)

    def test_zero_energy_is_a_valid_reading_not_a_failure_sentinel(self):
        source = WindowsEMIEnergySource(
            FakeBackend({"pkg": (0.0, 100, 0)}), clock=lambda: 1.0)
        self.assertEqual(source.read().value_j, 0.0)

    def test_unavailable_backend_raises_instead_of_fabricating_zero(self):
        backend = FakeBackend(None)
        backend.available = False
        backend.last_error = "device not found"
        with self.assertRaisesRegex(EnergySourceUnavailable, "device not found"):
            WindowsEMIEnergySource(backend).read()

    def test_missing_pkg_domain_is_not_a_zero_observation(self):
        with self.assertRaises(EnergySourceUnavailable):
            WindowsEMIEnergySource(
                FakeBackend({"pp0": (4.0, 10, 1)})).read()

    def test_missing_device_identity_is_explicit(self):
        backend = FakeBackend({"pkg": (1.0, 10, 1)})
        backend.device_path = None
        self.assertEqual(
            WindowsEMIEnergySource(backend).counter_id,
            "emi:identity-unavailable")

    def test_close_delegates_to_backend(self):
        backend = FakeBackend({})
        WindowsEMIEnergySource(backend).close()
        self.assertTrue(backend.closed)


if __name__ == "__main__":
    unittest.main()
