"""Contract tests for secondary providers (Fase E.2): hwmon, ADL, DCGM.

All backends are fakes; no hardware. Verifies power integration (hwmon), unit
conversion (ADL/DCGM), and explicit unavailable states.
"""
import unittest

from cwEnergyModular.architecture_v2 import (
    AmdAdlEnergySource, AmdgpuHwmonEnergySource, NvidiaDcgmEnergySource,
)
from cwEnergyModular.architecture_v2.adapters import EnergySourceUnavailable


class _FakeHwmon:
    def __init__(self, powers_uw):
        self.available = True
        self._powers = list(powers_uw)
        self.index = 0
        self.hwmon_path = "/sys/class/hwmon/hwmon0"
        self.error = None

    def read_power_uw(self):
        return self._powers.pop(0) if self._powers else None


class _FakeBoard:
    def __init__(self, value_mj, available=True):
        self.available = available
        self._value = value_mj
        self.index = 0
        self.name = "FakeGPU"
        self.error = None

    def read_energy_mj(self):
        return self._value


class HwmonTests(unittest.TestCase):
    def test_integrates_power_trapezoidal(self):
        # Power samples 100 W then 200 W over 2 s: integral = (100+200)/2 * 2 = 300 J.
        times = iter([0.0, 2.0])
        backend = _FakeHwmon([100e6, 200e6])  # microwatts
        src = AmdgpuHwmonEnergySource(backend, clock=lambda: next(times))
        first = src.read()
        self.assertEqual(first.value_j, 0.0)  # no previous sample yet
        second = src.read()
        self.assertAlmostEqual(second.value_j, 300.0, places=6)
        self.assertEqual(second.method, "amdgpu-power-integral")
        self.assertEqual(second.raw_unit, "uW")

    def test_unavailable_raises(self):
        backend = _FakeHwmon([100e6])
        backend.available = False
        src = AmdgpuHwmonEnergySource(backend)
        with self.assertRaises(EnergySourceUnavailable):
            src.read()

    def test_capability_declares_integral(self):
        backend = _FakeHwmon([100e6])
        src = AmdgpuHwmonEnergySource(backend)
        cap = src.capabilities()
        self.assertIn("integral", " ".join(cap.limits))


class AdlTests(unittest.TestCase):
    def test_converts_mj_to_j(self):
        src = AmdAdlEnergySource(_FakeBoard(1_500_000.0), clock=lambda: 5.0)
        reading = src.read()
        self.assertEqual(reading.value_j, 1500.0)
        self.assertEqual(reading.method, "adl-energy")
        self.assertEqual(reading.domain, "gpu_board")

    def test_unavailable_raises(self):
        src = AmdAdlEnergySource(_FakeBoard(0.0, available=False))
        with self.assertRaises(EnergySourceUnavailable):
            src.read()


class DcgmTests(unittest.TestCase):
    def test_converts_mj_to_j(self):
        src = NvidiaDcgmEnergySource(_FakeBoard(2_000_000.0), clock=lambda: 3.0)
        reading = src.read()
        self.assertEqual(reading.value_j, 2000.0)
        self.assertEqual(reading.method, "dcgm-energy")

    def test_unavailable_raises(self):
        src = NvidiaDcgmEnergySource(_FakeBoard(0.0, available=False))
        with self.assertRaises(EnergySourceUnavailable):
            src.read()


if __name__ == "__main__":
    unittest.main()