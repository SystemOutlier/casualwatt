# -*- coding: utf-8 -*-
"""
energy/energy_session.py â€” Re-export per compatibilitÃ  (Fase 4).

Tutta la logica di acquisizione e' stata spostata in energy/acquisition.py.
Questo modulo re-esporta i simboli pubblici per non rompere il codice esistente.
"""
from __future__ import annotations

import time

import psutil

# Import opzionale: BaselineStatistics e' disponibile solo se il modulo
# e' stato creato; senza di esso la sessione funziona come prima.
# Si usa l'import assoluto perche' cwEnergyModular/ non ha __init__.py
# e l'import relativo da energy/ non e' affidabile in tutti i contesti.
try:
    import baseline_statistics as _bs
    BaselineStatistics = _bs.BaselineStatistics
except Exception:  # pragma: no cover - contesto di test standalone
    BaselineStatistics = None  # type: ignore

from .acquisition import (
    _EnergySessionAsProvider,
    EXTERNAL_COUNTER_METHODS,
    MEASURED_METHODS,
    SystemSample,
    EnergySession,
    SESSION,
    platform_system,
    is_external_counter,
    _CPUJouleSource,
    _ProcessTreeProvider,
    _DefaultSampler,
    _DefaultBackgroundMonitor,
    _DefaultEnergyCounter,
    _DefaultGpuMonitor,
    _GPUMonitor,
    _AMDGPUMonitor,
    _open_gpu_monitor,
    _gpu_indice_richiesto,
    _selezione_device,
    _free_subintervals,
    _median_sampling_interval,
    read_process_table,
    read_worker_cpu_times,
    build_worker_tree,
    stray_runners,
    worker_cpu_delta,
    _ollama_tree_stats,
)

# Re-export per compatibilitÃ  con codice esistente
__all__ = [
    "MEASURED_METHODS",
    "SystemSample",
    "EnergySession",
    "SESSION",
    "platform_system",
    "is_external_counter",
    "_CPUJouleSource",
    "_ProcessTreeProvider",
    "_DefaultSampler",
    "_DefaultBackgroundMonitor",
    "_DefaultEnergyCounter",
    "_DefaultGpuMonitor",
    "_GPUMonitor",
    "_AMDGPUMonitor",
    "_open_gpu_monitor",
    "_gpu_indice_richiesto",
    "_selezione_device",
    "_free_subintervals",
    "_median_sampling_interval",
    "read_process_table",
    "read_worker_cpu_times",
    "build_worker_tree",
    "stray_runners",
    "worker_cpu_delta",
    "_ollama_tree_stats",
    "EXTERNAL_COUNTER_METHODS",
    "_EnergySessionAsProvider",
    "BaselineStatistics",
]
