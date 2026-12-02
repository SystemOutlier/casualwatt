# -*- coding: utf-8 -*-
"""T3.5: la classificazione GPU conserva la provenienza fino alla riga.

I test usano sampler e monitor sintetici: verificano il contratto software e
la tracciabilita' del dato, non l'accuratezza metrologica di NVML o AMD SMI.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.contracts.gpu_sampler import EnergyReading, GpuIdentity, PowerSample
from energy.acquisition import EnergySession, SystemSample, _DefaultGpuMonitor
from energy.calculation import CasualWattLocalEnergyProfiler, _select_gpu_method
from energy.gpu_sampler import _DefaultGpuSampler


T0 = 1000.0
NVIDIA_UUID = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
NVIDIA_UUID_ALT = "b1c2d3e4-f5a6-4b7c-9d8e-1f2a3b4c5d6e"
AMD_UUID = "c2d3e4f5-a6b7-4c8d-9e0f-2a3b4c5d6e7f"


def _identity(vendor="nvidia", uuid=NVIDIA_UUID):
    return GpuIdentity.create(vendor, uuid, index=0, name="Synthetic GPU")


def _reading(energy_mj, timestamp, device_timestamp=None):
    return EnergyReading(
        energy_mj=energy_mj,
        device_timestamp_ns=device_timestamp,
        acquisition_timestamp_ns=int(timestamp * 1e9),
    )


def _power_samples(start=T0, end=T0 + 2.0, power_w=100.0):
    count = int(round(end - start))
    return [PowerSample(start + i, power_w, 50.0) for i in range(count + 1)]


class _Sampler:
    def __init__(self, readings, powers, *, vendor="nvidia", available=True,
                 energy_counter=True):
        self._readings = tuple(readings)
        self._powers = list(powers)
        self.available = available
        self.energy_counter = energy_counter
        self.power_samples_exist = bool(powers)
        self.backend = "nvml" if vendor == "nvidia" else "amdsmi"
        self.index = 0
        self.name = "Synthetic GPU"
        self.device_note = ""
        self.power_field = "power_draw" if vendor == "nvidia" else "socket_power"
        self.power_unit = "W"
        self.platform_context = "gpu_bm_linux" if vendor == "amd" else ""
        self._identity = _identity(vendor, NVIDIA_UUID if vendor == "nvidia" else AMD_UUID)

    def get_identity(self):
        if not self.available:
            raise RuntimeError("GPU non disponibile")
        return self._identity

    def get_energy_readings(self):
        return self._readings

    def get_samples(self):
        return list(self._powers)

    def has_process_energy(self):
        return False


class _Provider:
    """Minimo provider di calcolo: il GPU path pubblico e' l'unico sotto test."""

    def __init__(self, sampler, *, idle_gpu_w=20.0, calibrated_id=None):
        self.gpu_sampler = sampler
        self._gpu = SimpleNamespace(available=sampler.available, index=0, name="Synthetic GPU")
        self.idle_gpu_power_w = idle_gpu_w
        self.gpu_idle_identity = calibrated_id
        self.gpu_process_energy = None
        self.idle_power_w = 0.0
        self.idle_provenance = "calibrated"
        self.source_method = "power-integration"
        self.interval_s = 1.0
        self.cpu_time_resolution_s = None
        self.igpu_unavailable_reason = ""
        self._samples = [
            SystemSample(
                t=T0 + i, wall=0.0, package_energy_j=0.0,
                cpu_busy_seconds=0.0, cpu_percent=0.0, ollama_pids=(),
                gpu_power_w=100.0, gpu_util_pct=50.0,
            ) for i in range(3)
        ]

    def samples_between(self, start, end):
        return [sample for sample in self._samples if start <= sample.t <= end]

    def package_energy_exact_between(self, start, end, exclude_windows=None):
        return 0.0

    def read_igpu_energy_j(self, start, end, exclude_windows=None):
        return None


def _profile(sampler, *, idle_gpu_w=20.0, calibrated_id=None, exclusions=None):
    provider = _Provider(sampler, idle_gpu_w=idle_gpu_w, calibrated_id=calibrated_id)
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    return profiler.profile_window(
        T0, T0 + 2.0, ollama_pids=[123], exclude_windows=exclusions
    )


def test_nvml_standard_usa_il_contatore_e_dichiara_ut_zero():
    """Letture ai bordi producono nvml-energy, non un integrale o una stima."""
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=_identity())
    assert result.gpu_attribution_method.startswith("nvml-energy ")
    assert result.gpu_board_energy_j == pytest.approx(200.0)
    assert result.gpu_energy_attributed_j == pytest.approx(160.0)
    assert result.gpu_idle_provenance == "calibrated"
    assert any("U_t=0.000000s" in note for note in result.notes)


def test_amdsmi_standard_conserva_vendor_e_contesto():
    """La stessa classificazione standard usa amdsmi-energy e il contesto AMD."""
    sampler = _Sampler(
        [_reading(0.0, T0, 10), _reading(200_000.0, T0 + 2.0, 20)],
        _power_samples(), vendor="amd",
    )
    result = _profile(sampler, calibrated_id=_identity("amd", AMD_UUID))
    assert result.gpu_attribution_method.startswith("amdsmi-energy ")
    assert "platform=gpu_bm_linux" in result.gpu_attribution_method
    assert result.gpu_board_energy_j == pytest.approx(200.0)


def test_amdsmi_timestamp_fermo_non_viene_promosso_a_contatore():
    """Un timestamp AMD numerico fermo invalida il delta e dichiara il fallback."""
    sampler = _Sampler(
        [_reading(0.0, T0, 10), _reading(200_000.0, T0 + 2.0, 10)],
        _power_samples(), vendor="amd",
    )
    result = _profile(sampler, calibrated_id=_identity("amd", AMD_UUID))
    assert result.gpu_attribution_method.startswith("amdsmi-power-integral ")
    assert any("device_timestamp_not_advanced" in note for note in result.notes)


def test_amdsmi_timestamp_non_finito_resta_diagnostico():
    """Timestamp hardware assente o non finito non cambia la classe temporale S07."""
    for device_timestamp in (None, float("nan"), float("inf")):
        sampler = _Sampler(
            [_reading(0.0, T0, device_timestamp),
             _reading(200_000.0, T0 + 2.0, device_timestamp)],
            _power_samples(), vendor="amd",
        )
        result = _profile(sampler, calibrated_id=_identity("amd", AMD_UUID))
        assert result.gpu_attribution_method.startswith("amdsmi-energy ")


def test_amdsmi_delta_zero_con_timestamp_avanzato_e_standard():
    """Zero joule con timestamp hardware avanzato e' una misura standard legittima."""
    sampler = _Sampler(
        [_reading(500.0, T0, 10), _reading(500.0, T0 + 2.0, 20)],
        _power_samples(), vendor="amd",
    )
    result = _profile(sampler, calibrated_id=_identity("amd", AMD_UUID))
    assert result.gpu_attribution_method.startswith("amdsmi-energy ")
    assert result.gpu_board_energy_j == pytest.approx(0.0)


def test_il_ramo_pubblico_non_richiede_il_monitor_privato():
    """Il consumer T3.5 deve funzionare con il solo AcquisitionProvider pubblico."""
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    provider = _Provider(sampler, calibrated_id=_identity())
    del provider._gpu
    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = provider
    result = profiler.profile_window(T0, T0 + 2.0, ollama_pids=[123])
    assert result.gpu_attribution_method.startswith("nvml-energy ")


def test_approximate_e_distinto_e_ut_finisce_nelle_note():
    """Un delta che copre mezzo secondo fuori finestra per lato e' approximate."""
    sampler = _Sampler(
        [_reading(0.0, T0 - 0.5), _reading(300_000.0, T0 + 2.5)],
        _power_samples(start=T0 - 0.5, end=T0 + 2.5),
    )
    result = _profile(sampler, calibrated_id=_identity())
    assert result.gpu_attribution_method.startswith("nvml-energy-approximate ")
    assert result.gpu_board_energy_j == pytest.approx(300.0)
    # La baseline segue lo stesso intervallo del delta: 20 W x 3 s.
    assert result.gpu_energy_attributed_j == pytest.approx(240.0)
    assert any("U_t=1.000000s" in note for note in result.notes)


def test_delta_negativo_con_potenza_valida_usa_integrale_riconoscibile():
    """Il reset non diventa energia negativa: il fallback dichiara power-integral."""
    sampler = _Sampler(
        [_reading(200_000.0, T0), _reading(100_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=_identity())
    assert result.gpu_attribution_method.startswith("nvml-power-integral ")
    assert result.gpu_board_energy_j == pytest.approx(200.0)
    assert any("negative_delta" in note for note in result.notes)


def test_letture_non_racchiudenti_non_sono_standard():
    """Una coppia interna alla finestra non puo' essere promossa a contatore standard."""
    sampler = _Sampler(
        [_reading(0.0, T0 + 0.2), _reading(180_000.0, T0 + 1.8)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=_identity())
    assert result.gpu_attribution_method.startswith("nvml-power-integral ")
    assert any("readings_not_enclosing" in note for note in result.notes)


def test_contatore_invalido_senza_potenza_e_unavailable_non_zero_misurato():
    """Senza contatore valido ne' integrale valido non si produce un numero GPU."""
    sampler = _Sampler(
        [_reading(200_000.0, T0), _reading(100_000.0, T0 + 2.0)], []
    )
    result = _profile(sampler, calibrated_id=_identity())
    assert result.gpu_attribution_method.startswith("unavailable")
    assert result.gpu_board_energy_j == 0.0
    assert result.gpu_energy_attributed_j == 0.0


def test_esclusione_interna_impedisce_il_delta_e_usa_la_finestra_netta():
    """Il contatore non sottrae il judge: con esclusione interna si integra la potenza."""
    powers = [
        PowerSample(T0 + offset, 100.0, 50.0)
        for offset in (0.0, 0.4, 0.6, 1.0, 1.4, 1.6, 2.0)
    ]
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], powers
    )
    result = _profile(
        sampler, calibrated_id=_identity(), exclusions=[(T0 + 0.5, T0 + 1.0)]
    )
    assert result.gpu_attribution_method.startswith("nvml-power-integral ")
    assert result.gpu_board_energy_j == pytest.approx(150.0)
    assert result.gpu_energy_attributed_j == pytest.approx(120.0)


def test_esclusione_esterna_non_cambia_la_classificazione_del_contatore():
    """Una esclusione fuori finestra viene ritagliata e non declassa il contatore."""
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=_identity(), exclusions=[(900.0, 900.5)])
    assert result.gpu_attribution_method.startswith("nvml-energy ")


def test_gpu_non_disponibile_dichiara_unavailable_e_identita_non_verificabile():
    """Un device assente non viene trasformato in una misura a zero joule."""
    sampler = _Sampler([], [], available=False)
    result = _profile(sampler)
    assert result.gpu_available is False
    assert result.gpu_attribution_method.startswith("unavailable")
    assert result.gpu_idle_provenance == "identity-unavailable"


@pytest.mark.parametrize("idle", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_baseline_non_valida_e_dichiarata_invalid_baseline(idle):
    """UUID coincidenti non bastano: idle assente, non finita o non positiva e' invalid-baseline."""
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, idle_gpu_w=idle, calibrated_id=_identity())
    assert result.gpu_idle_provenance == "invalid-baseline"
    assert result.gpu_energy_attributed_j == pytest.approx(200.0)


def test_baseline_con_device_cambiato_non_viene_sottratta():
    """UUID validi ma diversi producono device-changed, non calibrated."""
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=_identity(uuid=NVIDIA_UUID_ALT))
    assert result.gpu_idle_provenance == "device-changed"
    assert result.gpu_energy_attributed_j == pytest.approx(200.0)


def test_baseline_senza_identita_non_viene_sottratta_e_non_usa_missing():
    """Identita' assente o UUID non valido resta identity-unavailable, mai missing."""
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=None)
    assert result.gpu_idle_provenance == "identity-unavailable"
    assert result.gpu_idle_provenance != "missing"
    assert result.gpu_energy_attributed_j == pytest.approx(200.0)


def test_select_gpu_method_senza_sampler_e_unavailable():
    """Anche il selettore pubblico distingue sampler assente da energia zero."""
    method, energy, span, reason = _select_gpu_method(None, T0, T0 + 2.0)
    assert method == "unavailable"
    assert energy is None
    assert span == 0.0
    assert reason == "gpu_unavailable"


class _CountingMonitor:
    def __init__(self, backend="nvml"):
        self.available = True
        self.energy_counter = True
        self.backend = backend
        self.index = 0
        self.name = "Counting GPU"
        self.device_note = ""
        self.power_reads = 0
        self.energy_reads = 0

    def read(self):
        self.power_reads += 1
        return 50.0, 25.0

    def read_energy(self):
        self.energy_reads += 1
        return float(self.energy_reads * 1000), None

    def get_uuid(self):
        return NVIDIA_UUID

    def get_amd_uuid(self):
        return AMD_UUID

    def get_bdf(self):
        return None

    def shutdown(self):
        pass


def test_wrapper_conserva_la_ragione_del_contatore_assente():
    """La calibrazione deve ricevere la causa del backend, non una ragione generica."""
    monitor = _CountingMonitor()
    monitor.energy_counter = False
    monitor.energy_counter_reason = "risoluzione del contatore nulla"
    wrapped = _DefaultGpuMonitor(monitor=monitor)
    assert wrapped.energy_counter_reason == "risoluzione del contatore nulla"


def test_record_once_alimenta_le_history_senza_duplicare_le_letture(monkeypatch):
    """Un SystemSample e una lettura pubblica devono derivare dalla stessa chiamata hardware."""
    monitor = _CountingMonitor()
    source = SimpleNamespace(method="energy-file", read_package_j=lambda _: 0.0)
    session = EnergySession(cpu_counter=source, gpu_monitor=monitor)
    session._cpu_t0 = 0.0
    session.find_ollama_procs = lambda: []
    session._nic_bytes = lambda: 0
    monkeypatch.setattr("energy.acquisition.psutil.cpu_percent", lambda interval=None: 0.0)

    session._record_once()
    session._record_once()

    assert monitor.power_reads == 2
    assert monitor.energy_reads == 2
    assert len(session._gpu_sampler.get_samples()) == 2
    assert len(session._gpu_sampler.get_energy_readings()) == 2
    assert session._gpu_sampler.get_energy_readings()[-1].energy_mj == 2000.0


def test_sampler_converte_backend_in_vendor_per_identita_valida():
    """Il token backend nvml/amdsmi non deve invalidare il vendor del contratto."""
    nvml = _DefaultGpuSampler(_CountingMonitor("nvml"))
    amd = _DefaultGpuSampler(_CountingMonitor("amdsmi"))
    assert nvml.get_identity().vendor == "nvidia"
    assert nvml.get_identity().uuid_valid is True
    assert amd.get_identity().vendor == "amd"
    assert amd.get_identity().uuid_valid is True


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_adapter_non_registra_energia_non_finita(value):
    """Una lettura non finita non e' una lettura riuscita e non entra nella history."""
    monitor = _CountingMonitor()
    monitor.read_energy = lambda: (value, None)
    sampler = _DefaultGpuSampler(monitor)

    result = sampler.read_energy()

    assert result.energy_mj is None
    assert result.acquisition_timestamp_ns == 0
    assert sampler.energy_read_available is False
    assert sampler.get_energy_readings() == ()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_adapter_conserva_potenza_non_finita_come_campione_invalido(value):
    """La discontinuita' resta nella storia, ma power_available non puo' diventare vero."""
    monitor = _CountingMonitor()
    monitor.read = lambda: (value, 25.0)
    sampler = _DefaultGpuSampler(monitor)

    result = sampler.read_power()

    assert result.power_w is None
    assert len(sampler.get_samples()) == 1
    assert sampler.get_samples()[0].power_w is None
    assert sampler.power_available is False


def test_osservazione_condivisa_non_promuove_valori_non_finiti():
    """Il percorso che evita la doppia lettura hardware applica la stessa validita' delle letture dirette."""
    sampler = _DefaultGpuSampler(_CountingMonitor())
    sampler.record_observation(
        power_w=float("nan"), util_pct=25.0,
        energy_mj=float("inf"), device_timestamp_ns=None,
        power_timestamp_s=T0, energy_acquisition_timestamp_ns=int(T0 * 1e9),
    )

    assert sampler.power_available is False
    assert sampler.energy_read_available is False
    assert sampler.get_samples()[0].power_w is None
    assert sampler.get_energy_readings() == ()


def test_adapter_assorbe_eccezioni_e_preserva_la_discontinuita():
    """Errori hardware diventano letture invalide, senza propagazione e senza history energetica finta."""
    monitor = _CountingMonitor()

    def fail_energy():
        raise RuntimeError("lettura energetica fallita")

    def fail_power():
        raise RuntimeError("lettura potenza fallita")

    monitor.read_energy = fail_energy
    monitor.read = fail_power
    sampler = _DefaultGpuSampler(monitor)

    assert sampler.read_energy().energy_mj is None
    assert sampler.read_power().power_w is None
    assert sampler.energy_read_available is False
    assert sampler.power_available is False
    assert sampler.get_energy_readings() == ()
    assert len(sampler.get_samples()) == 1
    assert sampler.get_samples()[0].power_w is None


@pytest.mark.parametrize("readings", [[], [_reading(0.0, T0)]])
def test_history_energetica_breve_usa_il_fallback_non_il_contatore(readings):
    """Zero o una lettura cumulativa non costituiscono un delta e non producono standard."""
    sampler = _Sampler(readings, _power_samples())
    result = _profile(sampler, calibrated_id=_identity())

    assert result.gpu_attribution_method.startswith("nvml-power-integral ")
    assert result.gpu_board_energy_j == pytest.approx(200.0)
    assert result.gpu_energy_attributed_j == pytest.approx(160.0)


def test_esclusione_totale_non_produce_una_finestra_netta_inventata():
    """Se le esclusioni coprono tutta la finestra, il consumer restituisce unavailable."""
    sampler = _Sampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(
        sampler, calibrated_id=_identity(), exclusions=[(T0, T0 + 2.0)]
    )

    assert result.gpu_attribution_method.startswith("unavailable")
    assert any("no_net_window" in note for note in result.notes)
    assert result.gpu_board_energy_j == 0.0
    assert result.gpu_energy_attributed_j == 0.0


def test_processo_gpu_riuscito_resta_informativo_e_non_somma():
    """Un valore per processo non modifica board e attribuzione whole-device."""
    class _ProcessSampler(_Sampler):
        def has_process_energy(self):
            return True

        def get_process_energy(self, pid, window_start_ns, window_end_ns):
            return 12.0, "synthetic"

    sampler = _ProcessSampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=_identity())

    assert result.gpu_process_energy_j == 12.0
    assert result.gpu_board_energy_j == pytest.approx(200.0)
    assert result.gpu_energy_attributed_j == pytest.approx(160.0)


def test_processo_gpu_in_eccezione_non_blocca_whole_device():
    """Un errore nell'attribuzione opzionale lascia integra la misura whole-device."""
    class _FailingProcessSampler(_Sampler):
        def has_process_energy(self):
            return True

        def get_process_energy(self, pid, window_start_ns, window_end_ns):
            raise RuntimeError("processo non leggibile")

    sampler = _FailingProcessSampler(
        [_reading(0.0, T0), _reading(200_000.0, T0 + 2.0)], _power_samples()
    )
    result = _profile(sampler, calibrated_id=_identity())

    assert result.gpu_process_energy_j is None
    assert result.gpu_board_energy_j == pytest.approx(200.0)
    assert any("RuntimeError" in note for note in result.notes)
