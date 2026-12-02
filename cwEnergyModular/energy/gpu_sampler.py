# -*- coding: utf-8 -*-
"""
Adapter concreto _DefaultGpuSampler — T3.3

Implementa GpuSamplerProtocol avvolgendo un monitor GPU condiviso
(_GPUMonitor o _AMDGPUMonitor) creato da EnergySession.

Non contiene logica di acquisizione diretta; delega al monitor sottostante
e normalizza unità, timestamp e identità nel formato del contratto.
"""

from __future__ import annotations

import math
import threading
import time
from typing import List, Optional, Tuple

from core.contracts.gpu_sampler import (
    EnergyReading,
    GpuIdentity,
    GpuProcessEnergyProtocol,
    GpuSamplerProtocol,
    PowerReading,
    PowerSample,
)

# Import locale per evitare cicli: il monitor concreto è passato per iniezione
# from energy.acquisition import _GPUMonitor, _AMDGPUMonitor  # solo per type hint


class _DefaultGpuSampler:
    """Adapter: monitor GPU condiviso -> GpuSamplerProtocol."""

    def __init__(
        self,
        monitor: object,  # _GPUMonitor | _AMDGPUMonitor (protocollo GpuMonitorProtocol)
        lock: Optional[threading.RLock] = None,
    ) -> None:
        self._monitor = monitor
        self._lock = lock or threading.RLock()
        self._energy_history: List[EnergyReading] = []
        self._power_samples: List[PowerSample] = []
        self._last_energy_read_ok = False
        self._last_power_read_ok = False

    # ---------------------------------------------------------------------
    # Proprietà dispositivo (letture atomiche, no lock necessario per flag)
    # ---------------------------------------------------------------------
    @property
    def available(self) -> bool:
        return getattr(self._monitor, "available", False)

    @property
    def energy_counter(self) -> bool:
        return getattr(self._monitor, "energy_counter", False)

    # Metadati opzionali letti dal consumer per la diagnostica di riga. Non
    # fanno parte del protocollo minimo: un sampler sintetico puo' ometterli.
    @property
    def backend(self) -> str:
        return getattr(self._monitor, "backend", "none")

    @property
    def index(self) -> int:
        return getattr(self._monitor, "index", 0) or 0

    @property
    def name(self) -> Optional[str]:
        return getattr(self._monitor, "name", None)

    @property
    def device_note(self) -> str:
        return getattr(self._monitor, "device_note", "") or ""

    @property
    def power_field(self) -> str:
        return getattr(self._monitor, "power_field", "") or ""

    @property
    def power_unit(self) -> str:
        return getattr(self._monitor, "power_unit", "") or ""

    @property
    def platform_context(self) -> str:
        return getattr(self._monitor, "platform_context", "") or ""

    @property
    def power_samples_exist(self) -> bool:
        # Presenza storica: almeno un campione registrato (anche invalido)
        with self._lock:
            return len(self._power_samples) > 0

    @property
    def energy_read_available(self) -> bool:
        # Ultima lettura energetica RIUSCITA con valore valido
        return self._last_energy_read_ok

    @property
    def power_available(self) -> bool:
        # Ultima lettura potenza RIUSCITA con valore valido
        return self._last_power_read_ok

    # ---------------------------------------------------------------------
    # Metodi obbligatori GpuSamplerProtocol
    # ---------------------------------------------------------------------
    def get_identity(self) -> GpuIdentity:
        """Restituisce identità dispositivo. Solleva RuntimeError se non accessibile."""
        if not self.available:
            raise RuntimeError("GPU non disponibile: impossibile ottenere identità")
        # Il backend del monitor usa i token nvml/amdsmi; il contratto
        # GpuIdentity usa invece i vendor nvidia/amd. Non passare il token del
        # backend alla factory: renderebbe invalida ogni identita' valida.
        backend = getattr(self._monitor, "backend", "unknown")
        vendor = {"nvml": "nvidia", "amdsmi": "amd"}.get(backend, backend)
        if vendor not in ("nvidia", "amd"):
            vendor = "unknown"
        # UUID grezzo dal backend
        raw_uuid: Optional[str] = None
        if backend == "nvml":
            get_uuid = getattr(self._monitor, "get_uuid", None)
            if callable(get_uuid):
                raw_uuid = get_uuid()
        elif backend == "amdsmi":
            get_amd_uuid = getattr(self._monitor, "get_amd_uuid", None)
            if callable(get_amd_uuid):
                raw_uuid = get_amd_uuid()
        # BDF (solo diagnostica)
        bdf: Optional[str] = None
        get_bdf = getattr(self._monitor, "get_bdf", None)
        if callable(get_bdf):
            bdf = get_bdf()
        # Indice e nome
        index = getattr(self._monitor, "index", 0) or 0
        name = getattr(self._monitor, "name", None)
        # Factory del contratto: normalizza e valida
        return GpuIdentity.create(
            vendor=vendor,
            raw_uuid=raw_uuid or "",
            bdf=bdf,
            index=index,
            name=name,
        )

    def read_energy(self) -> EnergyReading:
        """Legge contatore energetico cumulativo. Mai solleva eccezioni."""
        with self._lock:
            if not self.available or not self.energy_counter:
                self._last_energy_read_ok = False
                return EnergyReading(energy_mj=None, device_timestamp_ns=None, acquisition_timestamp_ns=0)
            try:
                mj, device_ts_ns = self._monitor.read_energy()
                if mj is None:
                    self._last_energy_read_ok = False
                    return EnergyReading(energy_mj=None, device_timestamp_ns=None, acquisition_timestamp_ns=0)
                energy_mj = float(mj)
                if not math.isfinite(energy_mj):
                    self._last_energy_read_ok = False
                    return EnergyReading(energy_mj=None, device_timestamp_ns=None, acquisition_timestamp_ns=0)
                acq_ts_ns = time.monotonic_ns()
                reading = EnergyReading(
                    energy_mj=energy_mj,
                    device_timestamp_ns=device_ts_ns,
                    acquisition_timestamp_ns=acq_ts_ns,
                )
                self._energy_history.append(reading)
                self._last_energy_read_ok = True
                return reading
            except Exception:
                self._last_energy_read_ok = False
                return EnergyReading(energy_mj=None, device_timestamp_ns=None, acquisition_timestamp_ns=0)

    def read_power(self) -> PowerReading:
        """Legge potenza istantanea e utilizzo GPU. Mai solleva eccezioni."""
        with self._lock:
            if not self.available:
                self._last_power_read_ok = False
                self._power_samples.append(
                    PowerSample(t=time.monotonic(), power_w=None, util_pct=None)
                )
                return PowerReading(power_w=None, util_pct=None)
            try:
                power_w, util_pct = self._monitor.read()
                t = time.monotonic()
                if power_w is None:
                    self._last_power_read_ok = False
                    self._power_samples.append(
                        PowerSample(t=t, power_w=None, util_pct=util_pct)
                    )
                    return PowerReading(power_w=None, util_pct=util_pct)
                power_w = float(power_w)
                if not math.isfinite(power_w):
                    self._last_power_read_ok = False
                    self._power_samples.append(
                        PowerSample(t=t, power_w=None, util_pct=util_pct)
                    )
                    return PowerReading(power_w=None, util_pct=util_pct)
                # Campione valido
                self._power_samples.append(
                    PowerSample(t=t, power_w=power_w, util_pct=util_pct)
                )
                self._last_power_read_ok = True
                return PowerReading(power_w=power_w, util_pct=util_pct)
            except Exception:
                self._last_power_read_ok = False
                self._power_samples.append(
                    PowerSample(t=time.monotonic(), power_w=None, util_pct=None)
                )
                return PowerReading(power_w=None, util_pct=None)

    def record_observation(
        self,
        *,
        power_w: Optional[float],
        util_pct: Optional[float],
        energy_mj: Optional[float],
        device_timestamp_ns: Optional[int],
        power_timestamp_s: Optional[float] = None,
        energy_acquisition_timestamp_ns: Optional[int] = None,
    ) -> None:
        """Registra letture gia' effettuate dal sampler di sessione.

        ``EnergySession._record_once`` continua a possedere la lettura legacy
        dei ``SystemSample``: questo ingresso evita una seconda coppia di
        chiamate NVML/AMD SMI, ma alimenta le due history pubbliche con la
        stessa osservazione. I campioni di potenza invalidi restano nella
        sequenza; le letture energetiche mancanti non entrano nella history
        delle letture riuscite.
        """
        with self._lock:
            timestamp = power_timestamp_s if power_timestamp_s is not None else time.monotonic()
            valid_power = power_w is not None and math.isfinite(float(power_w))
            self._power_samples.append(
                PowerSample(t=float(timestamp), power_w=power_w if valid_power else None,
                            util_pct=util_pct)
            )
            self._last_power_read_ok = valid_power
            if not self.available or not self.energy_counter or energy_mj is None:
                self._last_energy_read_ok = False
                return
            energy_mj = float(energy_mj)
            if not math.isfinite(energy_mj):
                self._last_energy_read_ok = False
                return
            acquisition_ns = (
                energy_acquisition_timestamp_ns
                if energy_acquisition_timestamp_ns is not None
                else time.monotonic_ns()
            )
            reading = EnergyReading(
                energy_mj=energy_mj,
                device_timestamp_ns=device_timestamp_ns,
                acquisition_timestamp_ns=int(acquisition_ns),
            )
            self._energy_history.append(reading)
            self._last_energy_read_ok = True

    def clear_history(self) -> None:
        """Ripulisce le history all'inizio di una nuova sessione di campionamento."""
        with self._lock:
            self._energy_history.clear()
            self._power_samples.clear()
            self._last_energy_read_ok = False
            self._last_power_read_ok = False

    def get_samples(self) -> List[PowerSample]:
        """Restituisce TUTTI i campioni accumulati (inclusi invalidi) in ordine temporale."""
        with self._lock:
            return list(self._power_samples)

    def get_energy_readings(self) -> Tuple[EnergyReading, ...]:
        """Restituisce copia immutabile delle letture energetiche storiche RIUSCITE."""
        with self._lock:
            return tuple(self._energy_history)

    def has_process_energy(self) -> bool:
        """True se il backend supporta attribuzione per processo."""
        # Solo NVML espone nvmlDeviceGetProcessUtilization
        return (
            self.available
            and getattr(self._monitor, "backend", "") == "nvml"
            and hasattr(self._monitor, "process_energy_j")
        )

    # ---------------------------------------------------------------------
    # Protocollo opzionale GpuProcessEnergyProtocol
    # ---------------------------------------------------------------------
    def get_process_energy(
        self, pid: int, window_start_ns: int, window_end_ns: int
    ) -> Tuple[Optional[float], str]:
        """Tenta attribuzione energia a processo. Delega al monitor."""
        if not self.has_process_energy():
            return None, "process-energy-unavailable"
        try:
            # Il monitor NVML usa secondi, non ns; converte e delega
            ws = window_start_ns / 1e9
            we = window_end_ns / 1e9
            energy_j = self._monitor.process_energy_j(ws, we, [pid])
            reason = getattr(self._monitor, "process_energy_reason", "unknown")
            return energy_j, reason
        except Exception as exc:
            return None, f"{type(exc).__name__}"

    # ---------------------------------------------------------------------
    # Gestione risorse: NON chiude il monitor (proprietà di EnergySession)
    # ---------------------------------------------------------------------
    def shutdown(self) -> None:
        """Rilascia risorse locali; NON chiude il monitor condiviso."""
        with self._lock:
            self._energy_history.clear()
            self._power_samples.clear()
            self._last_energy_read_ok = False
            self._last_power_read_ok = False