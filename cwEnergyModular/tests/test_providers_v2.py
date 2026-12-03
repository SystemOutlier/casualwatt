"""Contract tests for Fase E providers: PawnIO, NVML, AMD SMI, capability matrix.

All backends are fakes (duck-typed); no hardware, no vendor SDK. Verifies unit
conversion, counter identity, capability declaration, explicit unavailable state,
and that domains are distinct (no double counting).
"""
import unittest

from cwEnergyModular.architecture_v2 import (
    AmdSmiEnergySource, CapabilityDescriptor, NvidiaNVMLEnergySource,
    WindowsPawnIOEnergySource, build_capability_matrix,
)
from cwEnergyModular.architecture_v2.adapters import EnergySourceUnavailable


class _FakePawnIO:
    available = True
    last_error = None
    cpu_family = "intel-rapl"
    device_path = r"\\.\PawnIO"
    driver_path = r"\\.\PawnIO"

    def __init__(self, energy_j=250.0):
        self._energy = energy_j

    def read_cumulative_energy_j(self):
        return self._energy

    def close(self):
        pass


class _FakeGPUBackend:
    def __init__(self, *, available=True, energy_counter=True, value=1_500_000.0,
                 index=0, name="FakeGPU", uuid="GPU-abc"):
        self.available = available
        self.energy_counter = energy_counter
        self._value = value
        self.index = index
        self.name = name
        self._uuid = uuid
        self.energy_counter_reason = "" if energy_counter else "no energy counter"
        self.error = None

    def read_energy(self):
        if not (self.available and self.energy_counter):
            return None, None
        return self._value, None

    def shutdown(self):
        pass


class PawnIOAdapterTests(unittest.TestCase):
    def test_read_returns_cumulative_j(self):
        src = WindowsPawnIOEnergySource(_FakePawnIO(energy_j=250.0), clock=lambda: 5.0)
        reading = src.read()
        self.assertEqual(reading.value_j, 250.0)
        self.assertEqual(reading.method, "pawnio-counter")
        self.assertEqual(reading.domain, "cpu_package")
        self.assertEqual(reading.monotonic_s, 5.0)

    def test_unavailable_raises_explicit(self):
        src = WindowsPawnIOEnergySource(_FakePawnIO())
        src._backend.available = False
        src._backend.last_error = "access_denied"
        with self.assertRaises(EnergySourceUnavailable):
            src.read()

    def test_capability_declares_fallback(self):
        src = WindowsPawnIOEnergySource(_FakePawnIO())
        cap = src.capabilities()
        self.assertEqual(cap.method, "pawnio-counter")
        self.assertTrue(cap.available)
        self.assertIn("fallback", " ".join(cap.limits))


class NVMLAdapterTests(unittest.TestCase):
    def test_converts_mj_to_j(self):
        # NVML energy is millijoules (1e-3 J).
        backend = _FakeGPUBackend(value=1_500_000.0)  # 1.5e6 mJ = 1500 J
        src = NvidiaNVMLEnergySource(backend, clock=lambda: 7.0)
        reading = src.read()
        self.assertEqual(reading.value_j, 1500.0)
        self.assertEqual(reading.raw_unit, "mJ")
        self.assertEqual(reading.method, "nvml-energy")
        self.assertEqual(reading.domain, "gpu_board")

    def test_unavailable_when_no_energy_counter(self):
        backend = _FakeGPUBackend(energy_counter=False)
        src = NvidiaNVMLEnergySource(backend)
        self.assertFalse(src.available)
        with self.assertRaises(EnergySourceUnavailable):
            src.read()

    def test_counter_id_includes_index(self):
        backend = _FakeGPUBackend(index=1, name="FakeGPU-1")
        src = NvidiaNVMLEnergySource(backend)
        self.assertIn("index=1", src.counter_id)


class AmdSmiAdapterTests(unittest.TestCase):
    def test_converts_uj_to_j(self):
        # AMD SMI energy is microjoules (1e-6 J).
        backend = _FakeGPUBackend(value=2_000_000.0)  # 2e6 uJ = 2 J
        src = AmdSmiEnergySource(backend, clock=lambda: 3.0)
        reading = src.read()
        self.assertAlmostEqual(reading.value_j, 2.0, places=9)
        self.assertEqual(reading.raw_unit, "uJ")
        self.assertEqual(reading.method, "amdsmi-energy")


class CapabilityMatrixTests(unittest.TestCase):
    def test_matrix_from_providers(self):
        providers = {
            "emi": type("P", (), {"method": "emi-counter", "domain": "cpu_package", "available": True})(),
            "nvml": NvidiaNVMLEnergySource(_FakeGPUBackend()),
        }
        matrix = build_capability_matrix(providers)
        self.assertIn("emi", matrix)
        self.assertIn("nvml", matrix)
        self.assertTrue(matrix["nvml"].available)
        self.assertEqual(matrix["nvml"].domain, "gpu_board")

    def test_domains_are_distinct_no_double_counting(self):
        # CPU package and GPU board are different domains; a matrix must keep them
        # separate so totals never sum overlapping perimeters.
        providers = {
            "cpu": WindowsPawnIOEnergySource(_FakePawnIO()),
            "gpu": NvidiaNVMLEnergySource(_FakeGPUBackend()),
        }
        matrix = build_capability_matrix(providers)
        domains = {cap.domain for cap in matrix.values()}
        self.assertEqual(domains, {"cpu_package", "gpu_board"})

    def test_provider_error_reported_unavailable_not_dropped(self):
        class _Boom:
            method = "emi-counter"
            domain = "cpu_package"
            def capabilities(self):
                raise RuntimeError("driver probe failed")
        matrix = build_capability_matrix({"bad": _Boom()})
        self.assertFalse(matrix["bad"].available)
        self.assertIn("driver probe failed", matrix["bad"].reason)

    def test_capability_descriptor_requires_reason_when_unavailable(self):
        cap = CapabilityDescriptor(method="m", domain="d", available=False)
        self.assertEqual(cap.reason, "unavailable")


if __name__ == "__main__":
    unittest.main()