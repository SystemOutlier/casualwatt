"""Tests for explicit, lazy platform adapter selection."""
import unittest

from cwEnergyModular.architecture_v2.adapters.factory import (
    UnsupportedEnergyPlatform,
    create_energy_source,
)
from cwEnergyModular.architecture_v2.adapters.linux_rapl import LinuxRAPLEnergySource
from cwEnergyModular.architecture_v2.adapters.windows_emi import WindowsEMIEnergySource


class FactoryTests(unittest.TestCase):
    def test_windows_uses_only_injected_emi_backend(self):
        backend = type("Backend", (), {"available": False, "last_error": "fake"})()
        source = create_energy_source(
            platform_name="Windows",
            windows_backend_factory=lambda: backend,
        )
        self.assertIsInstance(source, WindowsEMIEnergySource)
        self.assertIs(source._backend, backend)

    def test_linux_uses_only_injected_rapl_backend(self):
        backend = type("Backend", (), {"available": False, "notes": []})()
        source = create_energy_source(
            platform_name="Linux",
            linux_backend_factory=lambda: backend,
        )
        self.assertIsInstance(source, LinuxRAPLEnergySource)
        self.assertIs(source._backend, backend)

    def test_unknown_platform_fails_explicitly(self):
        with self.assertRaises(UnsupportedEnergyPlatform):
            create_energy_source(platform_name="Darwin")

    def test_factory_does_not_call_other_platform_factory(self):
        calls = []
        with self.assertRaises(UnsupportedEnergyPlatform):
            create_energy_source(
                platform_name="FreeBSD",
                windows_backend_factory=lambda: calls.append("windows"),
                linux_backend_factory=lambda: calls.append("linux"),
            )
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
