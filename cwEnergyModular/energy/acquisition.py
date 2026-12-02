# -*- coding: utf-8 -*-
"""
energy/acquisition.py ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Â ÃƒÂ¢Ã¢â€šÂ¬Ã¢â€žÂ¢ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã¢â‚¬Â¦Ãƒâ€šÃ‚Â¡ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â Acquisizione energetica CasualWatt (Fase 4).

Questo modulo contiene TUTTA la logica di acquisizione:
- EnergySession (thread di campionamento, contatori, calibrazione)
- _CPUJouleSource (backend EMI, PawnIO, RAPL, energy-file)
- _GPUMonitor / _AMDGPUMonitor (NVML, AMD SMI)
- Provider di produzione per i protocolli DI
- Singleton SESSION

Il calcolo per-riga (formule P1-P5, TTFT, GPU, baseline) sta in
energy/calculation.py e dipende dal protocollo AcquisitionProvider.
"""
from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple

import psutil

try:
    from config import (
        MONITOR_INTERVAL_S, OLLAMA_ROOT_NAMES, OLLAMA_RUNNER_NAMES,
    )
except Exception:
    MONITOR_INTERVAL_S = 0.5
    OLLAMA_ROOT_NAMES = ("ollama.exe", "ollama")
    OLLAMA_RUNNER_NAMES = (
        "llama-server.exe", "llama-server",
        "ollama_llama_server.exe", "ollama_llama_server",
    )

try:
    import baseline_statistics as _bs
    BaselineStatistics = _bs.BaselineStatistics
except Exception:
    BaselineStatistics = None

try:
    from core.contracts.energy_counter import EnergyCounterProtocol
    from core.contracts.gpu_monitor import GpuMonitorProtocol
    from core.contracts.gpu_sampler import GpuIdentity, GpuProcessEnergyProtocol, GpuSamplerProtocol
    from core.contracts.process_tree import ProcessTreeProtocol
    from core.contracts.sampler import SamplerProtocol
    from core.contracts.background_monitor import BackgroundMonitorProtocol
    from core.models.energy import EnergyReading, Baseline
except Exception:
    EnergyCounterProtocol = None
    GpuMonitorProtocol = None
    GpuIdentity = None
    GpuProcessEnergyProtocol = None
    GpuSamplerProtocol = None
    ProcessTreeProtocol = None
    SamplerProtocol = None
    BackgroundMonitorProtocol = None
    EnergyReading = None
    Baseline = None

MEASURED_METHODS = ("emi-counter", "pawnio-counter", "power-integration",
                    "librehardwaremonitor-energy", "energy-file", "rapl")

def _median_sampling_interval(points: List[tuple], t_start: float,
                              t_end: float) -> Optional[float]:
    ts = sorted(p[0] for p in points if t_start <= p[0] <= t_end)
    if len(ts) < 2:
        return None
    deltas = sorted(b - a for a, b in zip(ts, ts[1:]) if b > a)
    if not deltas:
        return None
    n = len(deltas)
    mid = n // 2
    med = deltas[mid] if n % 2 else 0.5 * (deltas[mid - 1] + deltas[mid])
    return round(med, 6)

# Module-level wrappers for worker_tree functions (backward compatibility with monkeypatching)
def read_process_table(process_iter: Optional[object] = None):
    from .worker_tree import read_process_table as _read_process_table
    return _read_process_table(process_iter)

def read_worker_cpu_times(procs, process_factory=None):
    from .worker_tree import read_worker_cpu_times as _read_worker_cpu_times
    return _read_worker_cpu_times(procs, process_factory)

def build_worker_tree(procs, root_names, runner_names=()):
    from .worker_tree import build_worker_tree as _build_worker_tree
    return _build_worker_tree(procs, root_names, runner_names)

def stray_runners(procs, tree, runner_names):
    from .worker_tree import stray_runners as _stray_runners
    return _stray_runners(procs, tree, runner_names)

def worker_cpu_delta(start, end):
    from .worker_tree import worker_cpu_delta as _worker_cpu_delta
    return _worker_cpu_delta(start, end)# ---------------------------------------------------------------------------
# Sorgente energia package CPU
# ---------------------------------------------------------------------------
class _CPUJouleSource:
    EMI_SAMPLE_INTERVAL_S = 0.05

    def __init__(self) -> None:
        self.method = "unavailable"
        self._emi = None
        self._pawnio = None
        self._rapl = None
        self._power_base_j: float = 0.0
        self._notes: List[str] = []
        self._emi_thread: Optional[threading.Thread] = None
        self._emi_stop = threading.Event()
        self._emi_lock = threading.Lock()
        self._emi_samples: List[tuple] = []
        self._emi_pp1_samples: List[tuple] = []
        self._pp1_read_reason: Optional[str] = None
        self._local_disabled_msg = (
            "Local CPU energy measurement is available on Windows (EMI energy "
            "meter or the PawnIO MSR counter) and Linux (RAPL via "
            "/sys/class/powercap/)."
        )

        if self._try_power_counter():
            pass
        elif platform_system() == "Windows" and self._try_emi():
            pass
        elif platform_system() == "Windows" and self._try_pawnio():
            pass
        elif platform_system() == "Linux":
            self._activate_rapl_backend()
        else:
            self.method = "unavailable"
            self._notes.append(self._local_disabled_msg)
            if platform_system() == "Windows":
                self._notes.append(
                    "catena Windows esaurita: EMI non disponibile e il "
                    "contatore MSR via PawnIO non utilizzabile"
                )

    def _try_emi(self) -> bool:
        try:
            from energy.emi_backend import EMICounterBackend, METHOD_LABEL
            backend = EMICounterBackend()
            if backend.available:
                self._emi = backend
                self.method = METHOD_LABEL
                self._notes.extend(backend.notes)
                self._notes.append(
                    "metodo principale 'emi-counter': contatore package "
                    "cumulativo (pWh) letto via IOCTL"
                )
                return True
            self._notes.extend(backend.notes)
            self._notes.append(
                "EMI non disponibile: si prova il contatore MSR via PawnIO"
            )
        except Exception as exc:
            self._notes.append(f"EMI non disponibile ({type(exc).__name__})")
        return False

    def _try_pawnio(self) -> bool:
        try:
            from energy.pawnio_backend import PawnIOMSRBackend, METHOD_LABEL
            backend = PawnIOMSRBackend()
            self._notes.extend(backend.notes)
            if not backend.available:
                self._notes.append(f"PawnIO non disponibile: {backend.reason}")
                return False
            self._pawnio = backend
            self.method = METHOD_LABEL
            self._notes.append(
                "fallback 'pawnio-counter': contatore MSR del package letto "
                "dal driver PawnIO (non si somma a EMI: stesso registro)"
            )
            return True
        except Exception as exc:
            self._notes.append(f"PawnIO non disponibile ({type(exc).__name__}: {exc})")
            return False

    def _activate_rapl_backend(self) -> bool:
        try:
            from energy.rapl_backend import RAPLBackend
            self._rapl = RAPLBackend()
            if self._rapl.available:
                self.method = "rapl"
                self._notes.extend(self._rapl.notes)
                return True
            else:
                self.method = "unavailable"
                self._notes.extend(self._rapl.notes)
                return False
        except ImportError as exc:
            self.method = "unavailable"
            self._notes.append(f"RAPL backend non importabile: {exc}")
            return False
        except Exception as exc:
            self.method = "unavailable"
            self._notes.append(f"RAPL inizializzazione fallita: {exc}")
            return False

    def _counter_backend(self):
        return self._emi if self._emi is not None else self._pawnio

    def _emi_loop(self) -> None:
        while not self._emi_stop.is_set():
            t = time.monotonic()
            cum = None
            cum_raw = None
            pp1 = None
            try:
                backend = self._counter_backend()
                if backend is not None:
                    domains = backend.read_domains() if hasattr(backend, "read_domains") else None
                    if domains is not None:
                        pkg = domains.get("pkg")
                        if pkg is not None:
                            cum = pkg[0]
                            cum_raw = pkg[2]
                        d_pp1 = domains.get("pp1")
                        if d_pp1 is not None:
                            pp1 = (d_pp1[0], d_pp1[1])
                    else:
                        cum = backend.read_cumulative_energy_j()
                        counts = getattr(backend, "cumulative_counts", None)
                        cum_raw = counts if counts is not None else None
            except Exception:
                cum = None
                pp1 = None
            self._accept_emi_sample(t, cum, cum_raw, pp1)
            self._emi_stop.wait(self.EMI_SAMPLE_INTERVAL_S)

    def _accept_emi_sample(self, t: float, cum: Optional[float],
                           cum_raw: Optional[float] = None,
                           pp1: Optional[tuple] = None) -> None:
        if cum is not None:
            with self._emi_lock:
                if self._emi_samples and cum < self._emi_samples[-1][1]:
                    self._emi_samples.clear()
                self._emi_samples.append((t, cum, cum_raw))
                if len(self._emi_samples) > 4000:
                    del self._emi_samples[:2000]
        if pp1 is not None:
            with self._emi_lock:
                if (self._emi_pp1_samples and pp1[0] < self._emi_pp1_samples[-1][1]):
                    self._emi_pp1_samples.clear()
                self._emi_pp1_samples.append((t, pp1[0], pp1[1]))
                if len(self._emi_pp1_samples) > 4000:
                    del self._emi_pp1_samples[:2000]

    def _start_emi_sampling(self) -> None:
        if self._emi_thread is not None and self._emi_thread.is_alive():
            return
        self._emi_stop.clear()
        self._emi_thread = threading.Thread(
            target=self._emi_loop, name="cw-emi-sampler", daemon=True
        )
        self._emi_thread.start()

    def stop_emi_sampling(self) -> None:
        th = self._emi_thread
        if th is None:
            return
        self._emi_stop.set()
        th.join(timeout=5.0)
        self._emi_thread = None

    def _emi_cum_at(self, buf: List[tuple], t: float) -> Optional[float]:
        if not buf:
            return None
        if t <= buf[0][0]:
            return buf[0][1] if buf[0][0] - t <= 1.0 else None
        if t >= buf[-1][0]:
            return buf[-1][1] if t - buf[-1][0] <= 1.0 else None
        import bisect
        ts = [p[0] for p in buf]
        i = bisect.bisect_left(ts, t)
        t0, e0 = buf[i - 1][0], buf[i - 1][1]
        t1, e1 = buf[i][0], buf[i][1]
        if t1 == t0:
            return e1
        return e0 + (e1 - e0) * (t - t0) / (t1 - t0)

    def _emi_field_at(self, buf: List[tuple], t: float, idx: int) -> Optional[float]:
        if not buf or len(buf[0]) <= idx or len(buf[-1]) <= idx:
            return None
        if t <= buf[0][0]:
            return float(buf[0][idx]) if buf[0][0] - t <= 1.0 else None
        if t >= buf[-1][0]:
            return float(buf[-1][idx]) if t - buf[-1][0] <= 1.0 else None
        import bisect
        ts = [p[0] for p in buf]
        i = bisect.bisect_left(ts, t)
        t0, v0 = buf[i - 1][0], buf[i - 1][idx]
        t1, v1 = buf[i][0], buf[i][idx]
        if t1 == t0:
            return float(v1)
        return v0 + (v1 - v0) * (t - t0) / (t1 - t0)

    @staticmethod
    def _observed_interval_s(points: List[tuple], t_start: float, t_end: float) -> Optional[float]:
        return _median_sampling_interval(points, t_start, t_end)

    def version_label(self) -> str:
        if self.method == "emi-counter":
            from energy import emi_backend
            return emi_backend.BACKEND_VERSION
        if self.method == "pawnio-counter":
            from energy import pawnio_backend
            lib = getattr(self._pawnio, "lib_version", "") or "?"
            return f"{pawnio_backend.BACKEND_VERSION}, PawnIOLib {lib}"
        if self.method == "rapl":
            import platform
            return f"linux-rapl (kernel {platform.release()})"
        return ""

    def _emi_pp1_frozen(self, buf: List[tuple], t_start: float, t_end: float) -> bool:
        inside = [p for p in buf if t_start <= p[0] <= t_end and len(p) > 2]
        if len(inside) < 2:
            return False
        return len({p[2] for p in inside}) == 1

    def emi_window_energy_j(self, t_start: float, t_end: float,
                            exclude_windows: Optional[List[tuple]] = None,
                            domain: str = "pkg") -> Optional[float]:
        if domain == "pp1":
            self._pp1_read_reason = None
        if self.method not in ("emi-counter", "pawnio-counter"):
            return None
        if domain == "pkg":
            with self._emi_lock:
                buf = list(self._emi_samples)
        elif domain == "pp1":
            if self.method != "emi-counter":
                self._pp1_read_reason = (
                    f"dominio PP1 non letto da {self.method!r}: il backend "
                    "campiona il solo registro del package"
                )
                return None
            with self._emi_lock:
                buf = list(self._emi_pp1_samples)
        else:
            self._pp1_read_reason = (
                f"dominio {domain!r} non campionato dal sampler EMI "
                "(solo pkg e pp1)"
            )
            return None
        if len(buf) < 2:
            if domain == "pp1":
                self._pp1_read_reason = (
                    "nessun campione PP1 nel buffer (dominio non esposto "
                    "dal driver o letture fallite)"
                )
            return None
        if domain == "pp1" and self._emi_pp1_frozen(buf, t_start, t_end):
            self._pp1_read_reason = (
                "registro PP1 fermo nella finestra: il timestamp del dominio "
                "non avanza, quindi il valore sarebbe vecchio, non zero"
            )
            return None
        segments = [(max(t_start, a), min(t_end, b)) for a, b in
                    _free_subintervals((t_start, t_end),
                                       sorted(exclude_windows or []))]
        total = 0.0
        for (a, b) in segments:
            ca, cb = self._emi_cum_at(buf, a), self._emi_cum_at(buf, b)
            if ca is None or cb is None or cb < ca:
                if domain == "pp1" and self._pp1_read_reason is None:
                    self._pp1_read_reason = (
                        "buffer PP1 non copre la finestra richiesta "
                        "(nessuna estrapolazione del cumulativo)"
                    )
                return None
            total += cb - ca
        return round(max(total, 0.0), 6)

    def _try_power_counter(self) -> bool:
        try:
            import os
            path = os.environ.get("CW_ENERGY_FILE", "").strip().strip('"')
            if not path or not os.path.isfile(path):
                return False
            v = self._read_energy_file(path)
            if v is None:
                return False
            self._power_path = path
            self.method = "energy-file"
            self._notes.append(f"[DEV/TEST/{platform_system()}] contatore energia da file {path}")
            return True
        except Exception:
            return False

    @staticmethod
    def _read_energy_file(path: str) -> Optional[float]:
        try:
            with open(path, "r", encoding="ascii") as fh:
                raw = fh.read().strip()
            val = float(raw.split()[0]) if raw else None
            return val
        except Exception:
            return None

    def _file_value(self) -> Optional[float]:
        v = getattr(self, "_power_path", None)
        if not v:
            return None
        return self._read_energy_file(v)

    @property
    def last_read_error(self) -> Optional[str]:
        return getattr(self, "_last_read_error", None)

    @property
    def pp1_read_reason(self) -> Optional[str]:
        return getattr(self, "_pp1_read_reason", None)

    def _record_read_error(self, exc: BaseException, ctx: str) -> None:
        msg = f"{ctx}: {type(exc).__name__}: {exc}"
        self._last_read_error = msg
        print(f"[CasualWatt][energia] {msg}", file=sys.stderr, flush=True)

    def read_package_j(self, busy_seconds_total: float) -> Optional[float]:
        if self.method == "emi-counter":
            return self._emi.read_cumulative_energy_j() if self._emi else None
        if self.method == "pawnio-counter":
            return self._pawnio.read_cumulative_energy_j() if self._pawnio else None
        if self.method == "rapl":
            if self._rapl is not None:
                return self._rapl.read_cumulative_energy_j()
            return None
        if self.method == "energy-file":
            fv = self._file_value()
            if fv is None:
                return None
            base = self._power_base_j or 0.0
            return max(fv - base, 0.0) if fv >= base else fv
        return None

    def read_power_j(self) -> Optional[float]:
        try:
            if self.method == "emi-counter":
                return self._emi.read_cumulative_energy_j() if self._emi else None
            if self.method == "pawnio-counter":
                return (self._pawnio.read_cumulative_energy_j() if self._pawnio else None)
            if self.method == "rapl":
                if self._rapl is not None:
                    return self._rapl.read_cumulative_energy_j()
                return None
            if self.method == "energy-file":
                fv = self._file_value()
                if fv is None:
                    return None
                base = self._power_base_j or 0.0
                return max(fv - base, 0.0) if fv >= base else fv
        except Exception as exc:
            self._record_read_error(exc, "lettura contatore energia fallita")
            return None
        return None

    def read_idle_window_j(self, duration_s: float) -> Optional[tuple]:
        duration_s = max(float(duration_s), 0.5)
        if self.method == "rapl" and self._rapl is not None:
            return self._rapl.read_idle_window_j(duration_s)
        e_start = self.read_power_j()
        err_after_counter = getattr(self, "_last_read_error", None)
        t0 = time.monotonic()
        if e_start is not None:
            time.sleep(duration_s)
            e_end = self.read_power_j()
            dt = max(time.monotonic() - t0, 1e-6)
            if e_end is not None and e_end >= e_start:
                _mode = (self.method if self.method in ("emi-counter", "pawnio-counter") else "energy-counter")
                return (e_end - e_start, dt, _mode)
        if err_after_counter:
            self._last_read_error = err_after_counter
        return None

    @property
    def notes(self) -> List[str]:
        return list(self._notes)
def platform_system() -> str:
    import platform
    return platform.system()

# ---------------------------------------------------------------------------
# Campione e sessione
# ---------------------------------------------------------------------------
@dataclass
class SystemSample:
    t: float
    wall: float
    package_energy_j: Optional[float]
    cpu_busy_seconds: float
    cpu_percent: float
    ollama_pids: tuple = ()
    ollama_io_bytes: int = 0
    ollama_cpu_seconds: float = 0.0
    nic_bytes: int = 0
    gpu_power_w: Optional[float] = None
    gpu_util_pct: Optional[float] = None
    gpu_energy_mj: Optional[float] = None
    gpu_energy_ts_ns: Optional[int] = None

def _free_subintervals(seg: tuple, excl: List[tuple]) -> List[tuple]:
    free = [seg]
    for (xa, xb) in excl:
        nxt: List[tuple] = []
        for (fa, fb) in free:
            if xb <= fa or xa >= fb:
                nxt.append((fa, fb))
                continue
            if xa > fa:
                nxt.append((fa, min(xa, fb)))
            if xb < fb:
                nxt.append((max(xb, fa), fb))
        free = nxt
    return [(a, b) for a, b in free if b - a > 1e-9]

# ---------------------------------------------------------------------------
# Provider di produzione dell'"albero dei processi
# ---------------------------------------------------------------------------
class _ProcessTreeProvider:
    def read_process_table(self, process_iter: Optional[object] = None):
        from energy.energy_session import read_process_table
        return read_process_table(process_iter)

    def build_worker_tree(self, procs, root_names, runner_names=()):
        from energy.energy_session import build_worker_tree
        return build_worker_tree(procs, root_names, runner_names)

    def stray_runners(self, procs, tree, runner_names):
        from energy.energy_session import stray_runners
        return stray_runners(procs, tree, runner_names)

    def read_worker_cpu_times(self, procs, process_factory=None):
        from energy.energy_session import read_worker_cpu_times
        return read_worker_cpu_times(procs, process_factory)

    def worker_cpu_delta(self, start, end):
        from energy.energy_session import worker_cpu_delta
        return worker_cpu_delta(start, end)


# ---------------------------------------------------------------------------
# Provider di produzione del sampler di sessione
# ---------------------------------------------------------------------------
class _DefaultSampler:
    def __init__(self, session: "EnergySession") -> None:
        self._session = session

    @property
    def running(self) -> bool:
        return self._session._running

    def start(self) -> None:
        self._session._sampler_start()

    def stop(self) -> None:
        self._session._sampler_stop()

    def close(self) -> None:
        self._session._sampler_stop()

    def samples_between(self, t_start: float, t_end: float):
        return self._session._samples_between(t_start, t_end)

# ---------------------------------------------------------------------------
# Provider di produzione del monitor del background
# ---------------------------------------------------------------------------
class _DefaultBackgroundMonitor:
    def __init__(self) -> None:
        import background_monitor as bgm
        self._monitor = bgm.BackgroundMonitor()

    @property
    def block_verdicts(self) -> List[Dict]:
        return self._monitor.block_verdicts

    def sample_pre(self) -> Dict:
        return self._monitor.sample_pre()

    def sample_post(self) -> Dict:
        return self._monitor.sample_post()

    def evaluate_local(self, pre_sig: Dict, post_sig: Dict, cpu_tolerance_pct: float = 5.0, power_tolerance_w: Optional[float] = None) -> Tuple[str, List[str]]:
        return self._monitor.evaluate_local(pre_sig, post_sig, cpu_tolerance_pct, power_tolerance_w)

    def evaluate_global(self, cpu_tolerance_pct: float = 5.0, power_tolerance_w: Optional[float] = None) -> Tuple[str, List[str]]:
        return self._monitor.evaluate_global(cpu_tolerance_pct, power_tolerance_w)

    def record_block_verdict(self, block_id: str, local_verdict: str, local_diff: List[str], global_verdict: str, global_diff: List[str], overhead_s: float = 0.0) -> None:
        self._monitor.record_block_verdict(block_id, local_verdict, local_diff, global_verdict, global_diff, overhead_s)

    def to_notes_string(self) -> str:
        return self._monitor.to_notes_string()

    def reset(self) -> None:
        self._monitor.reference_signature = None
        self._monitor.samples.clear()
        self._monitor.block_verdicts.clear()
        self._monitor.errors.clear()

# ---------------------------------------------------------------------------
# Provider di produzione del contatore energetico
# ---------------------------------------------------------------------------
class _DefaultEnergyCounter:
    def __init__(self) -> None:
        self._source = _CPUJouleSource()

    def read_cumulative_energy_j(self) -> Optional[float]:
        return self._source.read_power_j()

    def read_idle_window_j(self, duration_s: float) -> Optional[Tuple[float, float, str]]:
        return self._source.read_idle_window_j(duration_s)

    def read_package_j(self, busy_seconds_total: float) -> Optional[float]:
        return self._source.read_package_j(busy_seconds_total)

    def read_power_j(self) -> Optional[float]:
        return self._source.read_power_j()

    def emi_window_energy_j(self, t_start: float, t_end: float, exclude_windows: Optional[List[Tuple[float, float]]]) -> Optional[float]:
        return self._source.emi_window_energy_j(t_start, t_end, exclude_windows)

    def close(self) -> None:
        pass

    @property
    def available(self) -> bool:
        return self._source.method != "unavailable"

    @property
    def method(self) -> str:
        return self._source.method

    @property
    def notes(self) -> List[str]:
        return self._source.notes

    @property
    def pp1_read_reason(self) -> Optional[str]:
        return self._source.pp1_read_reason

    @property
    def last_read_error(self) -> Optional[str]:
        return self._source.last_read_error

    def is_external(self) -> bool:
        return self._source.method == "energy-file"

    def get_raw_unit(self) -> str:
        if self._source.method in ("emi-counter", "pawnio-counter"):
            return "pWh"
        if self._source.method == "rapl":
            return "uJ"
        if self._source.method == "energy-file":
            return "J"
        return "unknown"

    def get_domain(self) -> str:
        return "pkg"

    def _start_emi_sampling(self) -> None:
        self._source._start_emi_sampling()

    @property
    def _power_base_j(self) -> float:
        return self._source._power_base_j

    @_power_base_j.setter
    def _power_base_j(self, value: float) -> None:
        self._source._power_base_j = value

# ---------------------------------------------------------------------------
# Provider di produzione del monitor GPU
# ---------------------------------------------------------------------------
class _DefaultGpuMonitor:
    def __init__(
        self, index: Optional[int] = None, monitor: Optional[object] = None
    ) -> None:
        # Dependency injection: se monitor fornito, usa quello (condiviso);
        # altrimenti crea il proprio (backward compatibility).
        self._monitor = monitor if monitor is not None else _open_gpu_monitor(index)

    @property
    def available(self) -> bool:
        return self._monitor.available

    @property
    def energy_counter(self) -> bool:
        return self._monitor.energy_counter

    @property
    def energy_counter_reason(self) -> str:
        """Conserva la causa dichiarata dal backend quando il contatore manca."""
        return getattr(self._monitor, "energy_counter_reason", "") or ""

    @property
    def backend(self) -> str:
        return self._monitor.backend if self._monitor.available else "none"

    @property
    def index(self) -> Optional[int]:
        return self._monitor.index

    @property
    def device_selection(self) -> Optional[object]:
        return self._monitor.device_selection

    @property
    def name(self) -> Optional[str]:
        return self._monitor.name

    @property
    def error(self) -> Optional[str]:
        return self._monitor.error

    def read(self) -> Tuple[Optional[float], Optional[float]]:
        return self._monitor.read()

    def read_energy(self) -> Tuple[Optional[float], Optional[float]]:
        return self._monitor.read_energy()

    def shutdown(self) -> None:
            # Idempotente: delega al monitor sottostante se non già chiuso
            if not getattr(self, "_shutdown_done", False):
                try:
                    self._monitor.shutdown()
                except Exception:
                    pass
                self._shutdown_done = True

    def get_uuid(self) -> Optional[str]:
        return self._monitor.get_uuid()

    def get_amd_uuid(self) -> Optional[str]:
        return self._monitor.get_amd_uuid()

    def get_bdf(self) -> Optional[str]:
        return self._monitor.get_bdf()
# ---------------------------------------------------------------------------
# GPU NVIDIA (NVML)
# ---------------------------------------------------------------------------
class _GPUMonitor:
    backend = "nvml"

    def __init__(self, index: Optional[int] = None) -> None:
        self.available = False
        self.handle = None
        self.index: Optional[int] = None
        self.name: Optional[str] = None
        self.error: Optional[str] = None
        self.device_count = 0
        self.device_selection = "non dichiarato"
        self.device_note = ""
        self.power_unit = "unknown"
        self._uuid: Optional[str] = None
        self._bus_id: Optional[str] = None
        self.energy_counter = False
        self.energy_counter_reason = ""
        self.process_energy_reason = None
        self._last_window_board_active_j: Optional[float] = None
        richiesta, self.device_selection, errore_selezione = _gpu_indice_richiesto(index)
        self.error = errore_selezione or None
        try:
            import pynvml
            pynvml.nvmlInit()
            self.device_count = int(pynvml.nvmlDeviceGetCount())
            if errore_selezione:
                pass
            elif self.device_count <= 0:
                self.error = "nessuna GPU NVML"
            else:
                scelta, errore, nota = _selezione_device(richiesta, self.device_count, "nvml")
                self.device_note = nota
                if errore:
                    self.error = errore
                else:
                    self.index = scelta
                    self.handle = pynvml.nvmlDeviceGetHandleByIndex(scelta)
                    self.name = pynvml.nvmlDeviceGetName(self.handle)
                    if isinstance(self.name, bytes):
                        self.name = self.name.decode("utf-8", "replace")
                    try:
                        uuid_raw = pynvml.nvmlDeviceGetUUID(self.handle)
                        self._uuid = (uuid_raw.decode("utf-8", "replace") if isinstance(uuid_raw, bytes) else str(uuid_raw) if uuid_raw else None)
                    except Exception:
                        self._uuid = None
                    try:
                        bus_raw = pynvml.nvmlDeviceGetPCIeBusID(self.handle)
                        self._bus_id = (bus_raw.decode("utf-8", "replace") if isinstance(bus_raw, bytes) else str(bus_raw) if bus_raw else None)
                    except Exception:
                        self._bus_id = None
                    self.available = True
        except Exception as exc:
            self.error = f"{type(exc).__name__}"
        self.energy_counter = False
        self.energy_counter_reason = ""
        self.process_energy_reason = None
        self._probe_energy_counter()

    def get_uuid(self) -> Optional[str]:
        return self._uuid

    def get_bdf(self) -> Optional[str]:
        return self._bus_id

    def _probe_energy_counter(self) -> None:
        if not self.available:
            self.energy_counter_reason = "GPU non disponibile"
            return
        try:
            import pynvml
            fn = getattr(pynvml, "nvmlDeviceGetTotalEnergyConsumption", None)
            if fn is None:
                self.energy_counter_reason = "pynvml senza nvmlDeviceGetTotalEnergyConsumption"
                return
            fn(self.handle)
            self.energy_counter = True
        except Exception as exc:
            self.energy_counter_reason = f"{type(exc).__name__}"

    def read_energy(self):
        if not (self.available and self.energy_counter):
            return None, None
        try:
            import pynvml
            return (float(pynvml.nvmlDeviceGetTotalEnergyConsumption(self.handle)), None)
        except Exception:
            return None, None

    def read(self):
        if not self.available:
            return None, None
        try:
            import pynvml
            mw = pynvml.nvmlDeviceGetPowerUsage(self.handle)
            util = pynvml.nvmlDeviceGetUtilizationRates(self.handle)
            self.power_unit = "W"
            return float(mw) / 1000.0, float(util.gpu)
        except Exception:
            try:
                import pynvml
                mw = pynvml.nvmlDeviceGetPowerUsage(self.handle)
                self.power_unit = "W"
                return float(mw) / 1000.0, None
            except Exception:
                return None, None

    def shutdown(self) -> None:
        try:
            import pynvml
            pynvml.nvmlShutdown()
        except Exception:
            pass

    def process_energy_j(self, t_start: float, t_end: float, pids: Optional[List[int]] = None) -> Optional[float]:
        self.process_energy_reason = None
        if not self.available:
            self.process_energy_reason = "monitor NVML non disponibile"
            return None
        if not pids:
            self.process_energy_reason = "nessun PID dichiarato: l'albero del motore non e' leggibile"
            return None
        try:
            import pynvml
            fn = getattr(pynvml, "nvmlDeviceGetProcessUtilization", None)
            if fn is None:
                self.process_energy_reason = "pynvml senza nvmlDeviceGetProcessUtilization"
                return None
            samples = fn(self.handle, int(time.time_ns() // 1000) - 10_000_000) or []
            matched = [s for s in samples if getattr(s, "pid", None) in pids]
            if not matched:
                self.process_energy_reason = "nessun PID Ollama nei campioni di utilizzo NVML"
                return None
            span_ms = max((t_end - t_start) * 1000.0, 1e-6)
            busy_ms = 0.0
            for s in matched:
                u = getattr(s, "utilization", None) or {}
                sm = u.get("gpu", 0) or 0
                st = getattr(s, "time_range", None)
                dur = (st.end - st.start) / 1e6 if st else 0.0
                busy_ms += dur * float(sm) / 100.0
            if busy_ms <= 0:
                se_una_durata = any(getattr(s, "time_range", None) for s in matched)
                self.process_energy_reason = ("smUtil = 0 nei record dei PID dichiarati" if se_una_durata else "i campioni NVML dei PID dichiarati non espongono una durata per processo (il binding da pid, timeStamp, smUtil, memUtil, encUtil): la quota di finestra non e' calcolabile da questi campi")
                return None
            frac = min(busy_ms / span_ms, 1.0)
            board_active = getattr(self, "_last_window_board_active_j", None)
            if board_active is None:
                self.process_energy_reason = "energia board attiva della finestra non registrata: _last_window_board_active_j non viene assegnato da nessun percorso, quindi la quota per processo non ha un numerico da scalare"
                return None
            return round(board_active * frac, 6)
        except Exception as exc:
            self.process_energy_reason = f"nvmlDeviceGetProcessUtilization ha fallito ({type(exc).__name__})"
            return None

# ---------------------------------------------------------------------------
# GPU AMD (AMD SMI)
# ---------------------------------------------------------------------------
class _AMDGPUMonitor:
    backend = "amdsmi"

    def __init__(self, index: Optional[int] = None) -> None:
        self.available = False
        self.handle = None
        self.index: Optional[int] = None
        self.name: Optional[str] = None
        self.error: Optional[str] = None
        self.device_count = 0
        self.device_selection = "non dichiarato"
        self.device_note = ""
        self.power_field = ""
        self.power_unit = "unknown"
        self.platform_context = "unknown"
        self.energy_counter = False
        self.energy_counter_reason = ""
        self._resolution_uj = 0.0
        self._amd_uuid: Optional[str] = None
        self._bdf: Optional[str] = None
        richiesta, self.device_selection, errore_selezione = _gpu_indice_richiesto(index)
        self.error = errore_selezione or None
        try:
            import amdsmi
            amdsmi.amdsmi_init()
            handles = list(amdsmi.amdsmi_get_processor_handles() or [])
            self.device_count = len(handles)
            if errore_selezione:
                pass
            elif not handles:
                self.error = "nessuna GPU AMD SMI"
            else:
                scelta, errore, nota = _selezione_device(richiesta, len(handles), "amdsmi")
                self.device_note = nota
                if errore:
                    self.error = errore
                else:
                    self.handle = handles[scelta]
                    self.index = scelta
                    try:
                        info = amdsmi.amdsmi_get_gpu_asic_info(self.handle) or {}
                        self.name = info.get("market_name") or None
                    except Exception:
                        self.name = None
                    try:
                        uuid_raw = amdsmi.amdsmi_get_gpu_device_uuid(self.handle)
                        self._amd_uuid = (uuid_raw.decode("utf-8", "replace") if isinstance(uuid_raw, bytes) else str(uuid_raw) if uuid_raw else None)
                    except Exception:
                        self._amd_uuid = None
                    try:
                        bdf_raw = amdsmi.amdsmi_get_gpu_device_bdf(self.handle)
                        self._bdf = (bdf_raw.decode("utf-8", "replace") if isinstance(bdf_raw, bytes) else str(bdf_raw) if bdf_raw else None)
                    except Exception:
                        self._bdf = None
                    self.available = True
        except Exception as exc:
            self.error = f"{type(exc).__name__}"
        if self.available:
            self.platform_context = ("gpu_bm_linux" if sys.platform.startswith("linux") else "non-linux")
        self._probe_energy_counter()

    def get_amd_uuid(self) -> Optional[str]:
        return self._amd_uuid

    def get_bdf(self) -> Optional[str]:
        return self._bdf

    def _probe_energy_counter(self) -> None:
        if not self.available:
            self.energy_counter_reason = "GPU non disponibile"
            return
        try:
            import amdsmi
            ec = amdsmi.amdsmi_get_energy_count(self.handle) or {}
            res = float(ec.get("counter_resolution") or 0.0)
            if res <= 0.0 or ec.get("energy_accumulator") is None:
                self.energy_counter_reason = "risoluzione del contatore nulla"
                return
            self._resolution_uj = res
            self.energy_counter = True
        except Exception as exc:
            self.energy_counter_reason = f"{type(exc).__name__}"

    def read_energy(self):
        if not (self.available and self.energy_counter):
            return None, None
        try:
            import amdsmi
            ec = amdsmi.amdsmi_get_energy_count(self.handle) or {}
            acc = float(ec.get("energy_accumulator"))
            ts = ec.get("timestamp")
            return (acc * self._resolution_uj / 1000.0, int(ts) if ts is not None else None)
        except Exception:
            return None, None

    def read(self):
        if not self.available:
            return None, None
        try:
            import amdsmi
            info = amdsmi.amdsmi_get_power_info(self.handle) or {}
            power_w = None
            for key in ("socket_power", "current_socket_power",
                        "average_socket_power"):
                val = info.get(key)
                if val is not None:
                    power_w = float(val)
                    self.power_field = key
                    self.power_unit = "W"    # unita' dichiarata dalla doc
                    break
            try:
                act = amdsmi.amdsmi_get_gpu_activity(self.handle) or {}
                util = float(act.get("gfx_activity"))
            except Exception:
                util = None
            return power_w, util
        except Exception:
            return None, None

    def shutdown(self) -> None:
        try:
            import amdsmi
            amdsmi.amdsmi_shut_down()
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Selezione device GPU
# ---------------------------------------------------------------------------
def _gpu_indice_richiesto(indice: Optional[int] = None
                          ) -> Tuple[Optional[int], str, str]:
    """Indice GPU richiesto: (indice, provenienza, errore).

    Argomento esplicito, poi ``CW_GPU_INDEX``, poi nessuno. "Nessuno" non
    significa "scheda 0": significa che la selezione non e' stata dichiarata, e
    il chiamante lo scrive nella riga. La provenienza torna insieme all'indice
    perche' un numero di device senza dire come e' stato scelto non e'
    tracciabile. Un ``CW_GPU_INDEX`` che non e' un intero e' un errore, non un
    "non dichiarato": la richiesta c'era e non si e' capita.
    """
    if indice is not None:
        return int(indice), "argomento", ""
    import os

    raw = (os.getenv("CW_GPU_INDEX", "") or "").strip().strip('"')
    if not raw:
        return None, "non dichiarato", ""
    try:
        return int(raw), "CW_GPU_INDEX", ""
    except ValueError:
        return None, f"CW_GPU_INDEX={raw!r}", (
            f"CW_GPU_INDEX non numerico ({raw!r}): nessun device aperto")


def _selezione_device(richiesta: Optional[int], count: int, backend: str
                      ) -> Tuple[Optional[int], str, str]:
    """Quale dei device che il backend vede aprire: (indice, errore, nota).

    Nessun fallback silenzioso: un indice richiesto e non presente e' un errore
    dichiarato e NON apre la scheda 0, perche' misurare l'energia di un'altra
    scheda e scrivere la riga come se fosse quella richiesta e' lo stesso errore
    di un canale sbagliato presentato come valido. Con un solo device l'indice 0
    non e' un'assunzione; con piu' di uno e nessuna selezione dichiarata lo e',
    quindi la nota lo dice alla riga.
    """
    if richiesta is None:
        nota = (f"{count} GPU {backend}: aperto l'indice 0 perche' la selezione "
                "del device non e' dichiarata (CW_GPU_INDEX)"
                if count > 1 else "")
        return 0, "", nota
    if richiesta < 0 or richiesta >= count:
        return None, (f"indice GPU richiesto {richiesta} fuori intervallo: "
                      f"{backend} vede {count} device"), ""
    return richiesta, "", ""

def _open_gpu_monitor(index: Optional[int] = None):
    nv = _GPUMonitor(index=index)
    if nv.available:
        return nv
    amd = _AMDGPUMonitor(index=index)
    if amd.available:
        return amd
    nv.error = (f"NVML: {nv.error or 'non disponibile'}; AMD SMI: {amd.error or amd.energy_counter_reason or 'non disponibile'}")
    return nv

# ---- D14: quale canale rende la riga NON misurata ---------------------------
EXTERNAL_COUNTER_METHODS = ("energy-file",)

def is_external_counter(method: Optional[str]) -> bool:
    return (method or "").strip() in EXTERNAL_COUNTER_METHODS
class _GpuSamplerWindowView:
    """Vista del sampler che espone la coppia di bordi di una finestra.

    Il consumer di riga T3.5 usa volutamente le ultime due letture della
    history. Il settling, invece, interroga finestre retrospettive distinte:
    senza questa vista le letture successive alla finestra renderebbero la
    coppia non racchiudente anche quando i bordi corretti sono presenti.
    """

    def __init__(self, sampler: object, window_start: float, window_end: float) -> None:
        self._sampler = sampler
        self._window_start = window_start
        self._window_end = window_end

    def __getattr__(self, name: str) -> object:
        return getattr(self._sampler, name)

    @staticmethod
    def _time_s(reading: object) -> Optional[float]:
        try:
            return float(reading.acquisition_timestamp_ns) / 1e9
        except (AttributeError, TypeError, ValueError, OverflowError):
            return None

    def get_energy_readings(self) -> Tuple[object, ...]:
        readings = tuple(self._sampler.get_energy_readings())
        before = [
            reading for reading in readings
            if (self._time_s(reading) is not None
                and self._time_s(reading) <= self._window_start)
        ]
        after = [
            reading for reading in readings
            if (self._time_s(reading) is not None
                and self._time_s(reading) >= self._window_end)
        ]
        if before and after:
            return (before[-1], after[0])
        # Senza una coppia racchiudente il selettore deve dichiarare il
        # fallback; la history originale conserva la diagnostica.
        return readings


# ---------------------------------------------------------------------------
# EnergySession: singleton di sessione
# ---------------------------------------------------------------------------
@dataclass
class EnergySession:
    interval_s: float = MONITOR_INTERVAL_S
    on_progress: Optional[object] = None
    cpu_counter: Optional["EnergyCounterProtocol"] = None
    gpu_monitor: Optional["GpuMonitorProtocol"] = None
    process_tree: Optional["ProcessTreeProtocol"] = None
    sampler: Optional["SamplerProtocol"] = None
    background_monitor: Optional["BackgroundMonitorProtocol"] = None

    def __post_init__(self) -> None:
        self._lock = threading.RLock()
        self._samples: List[SystemSample] = []
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._running = False
        self._source = (self.cpu_counter if self.cpu_counter is not None else _DefaultEnergyCounter())
        self._proc = psutil.Process()
        self._t0_wall = time.time()
        self._cpu_t0 = self._system_busy_seconds()
        # Monitor GPU condiviso: una sola istanza per sessione
        shared_gpu_monitor = (
            self.gpu_monitor
            if self.gpu_monitor is not None
            else _open_gpu_monitor(None)
        )
        self._gpu = _DefaultGpuMonitor(monitor=shared_gpu_monitor)
        # Nuovo adapter per GpuSamplerProtocol (T3.3)
        from energy.gpu_sampler import _DefaultGpuSampler
        self._gpu_sampler = _DefaultGpuSampler(monitor=shared_gpu_monitor, lock=self._lock)
        self._tree = (self.process_tree if self.process_tree is not None else _ProcessTreeProvider())
        self._sampler = (self.sampler if self.sampler is not None else _DefaultSampler(self))
        self._background_monitor = (self.background_monitor if self.background_monitor is not None else _DefaultBackgroundMonitor())
        self.idle_power_w: Optional[float] = None
        self.idle_provenance: Optional[str] = None
        self.idle_calibration_mode: Optional[str] = None
        self.calibrated_at: Optional[float] = None
        self.idle_gpu_power_w: Optional[float] = None
        self.gpu_idle_calibrated_at: Optional[float] = None
        self.last_settle_gpu_status: Optional[str] = None
        self.last_settle_gpu_reason: str = ""
        self.last_settle_gpu_chain: Optional[str] = None
        self.last_error: Optional[str] = None
        self._igpu_none_reason: Optional[str] = None
        self.baseline_stats = None

    @staticmethod
    def _system_busy_seconds() -> float:
        try:
            per_core = psutil.cpu_times(percpu=True)
            total = 0.0
            idle = 0.0
            for c in per_core:
                total += sum(v for v in c if isinstance(v, (int, float)))
                idle += float(getattr(c, "idle", 0.0) or 0.0)
            return max(total - idle, 0.0)
        except Exception:
            return 0.0

    @staticmethod
    def _nic_bytes() -> int:
        try:
            counters = psutil.net_io_counters()
            return int(counters.bytes_sent + counters.bytes_recv)
        except Exception:
            return 0

    def find_worker_tree(self) -> List[WorkerProc]:
        table = self._tree.read_process_table()
        return self._tree.build_worker_tree(table, OLLAMA_ROOT_NAMES, OLLAMA_RUNNER_NAMES)

    def find_stray_runner_procs(self, tree: Optional[List[WorkerProc]] = None) -> List[WorkerProc]:
        table = self._tree.read_process_table()
        current = tree if tree is not None else self._tree.build_worker_tree(table, OLLAMA_ROOT_NAMES, OLLAMA_RUNNER_NAMES)
        return self._tree.stray_runners(table, current, OLLAMA_RUNNER_NAMES)

    def find_ollama_procs(self) -> List[int]:
        return [w.pid for w in self.find_worker_tree()]

    @staticmethod
    def _wall_utc(t_wall: float) -> str:
        return datetime.fromtimestamp(float(t_wall), tz=timezone.utc).isoformat(timespec="milliseconds")

    def read_counter_edge(self) -> Dict[str, object]:
        t_wall = time.time()
        t_mono = time.monotonic()
        counter = None
        err = ""
        try:
            backend = getattr(self._source, "_emi", None)
            if backend is not None:
                domains = (backend.read_domains() if hasattr(backend, "read_domains") else None)
                if domains is None:
                    err = "read_domains() -> None"
                else:
                    pkg = domains["pkg"]
                    pp1 = domains.get("pp1")
                    counter = {"pkg_j": float(pkg[0]), "pkg_pwh": pkg[2], "ts_100ns": pkg[1], "pp1_j": (float(pp1[0]) if pp1 is not None else None)}
            else:
                pbackend = getattr(self._source, "_pawnio", None)
                if pbackend is None:
                    err = "contatore non aperto (ne' EMI ne' PawnIO)"
                else:
                    j = pbackend.read_cumulative_energy_j()
                    if j is None:
                        err = "lettura del contatore PawnIO fallita"
                    else:
                        counter = {"pkg_j": float(j), "pkg_counts": int(pbackend.cumulative_counts), "ts_100ns": None, "pp1_j": None}
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
        return {"counter": counter, "counter_error": err, "t_wall": t_wall, "t_mono": t_mono, "t_wall_utc": self._wall_utc(t_wall)}

    def read_measurement_edge(self, include_counter: bool = True) -> Dict[str, object]:
        t_before = time.monotonic()
        if include_counter:
            cnt = self.read_counter_edge()
        else:
            t_wall = time.time()
            cnt = {"counter": None, "counter_error": "non richiesto (include_counter=False)", "t_wall": t_wall, "t_mono": t_before, "t_wall_utc": self._wall_utc(t_wall)}
        t_cpu_before = time.monotonic()
        tree = self.find_worker_tree()
        worker = self._tree.read_worker_cpu_times(tree)
        busy = self._system_busy_seconds()
        t_after = time.monotonic()
        return {"tree": tree, "worker": worker, "busy": busy, "counter": cnt["counter"], "counter_error": cnt["counter_error"], "t_wall": cnt["t_wall"], "t_wall_utc": cnt["t_wall_utc"], "t_counter_mono": cnt["t_mono"], "t_before": t_before, "t_cpu_mid": (t_cpu_before + t_after) / 2.0, "t_after": t_after, "edge_spread_s": t_after - t_before}

    def read_cpu_edge(self) -> Dict[str, object]:
        edge = self.read_measurement_edge(include_counter=False)
        return {"tree": edge["tree"], "worker": edge["worker"], "busy": edge["busy"]}

    def read_ttft_edge(self, t_first_token: float) -> Dict[str, object]:
        edge = self.read_measurement_edge()
        edge["t_ttft_mono"] = float(t_first_token)
        return edge

    @classmethod
    def _ollama_tree_stats(cls, pids: List[int]) -> Dict[str, float]:
        io_bytes = 0
        cpu_secs = 0.0
        seen = set()
        stack = list(pids)
        while stack:
            pid = stack.pop()
            if pid in seen:
                continue
            seen.add(pid)
            try:
                pr = psutil.Process(pid)
                with pr.oneshot():
                    try:
                        c = pr.io_counters()
                        io_bytes += int(c.read_bytes + c.write_bytes)
                    except (AttributeError, psutil.AccessDenied):
                        pass
                    ct = pr.cpu_times()
                    cpu_secs += float(ct.user + ct.system)
                    stack += [c.pid for c in pr.children(recursive=False)]
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
            except Exception:
                continue
        return {"io_bytes": io_bytes, "cpu_seconds": cpu_secs, "n": len(seen)}

    def _loop(self) -> None:
        interval = self.interval_s
        while not self._stop.is_set():
            try:
                self.record_once()
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
            self._stop.wait(interval)

    def record_once(self) -> Optional[SystemSample]:
        with self._lock:
            if not self._running:
                return None
            return self._record_once()

    def _record_once(self) -> SystemSample:
        t = time.monotonic()
        busy = self._system_busy_seconds()
        pids = self.find_ollama_procs()
        stats = self._ollama_tree_stats(pids) if pids else {"io_bytes": 0, "cpu_seconds": 0.0, "n": 0}
        pkg = self._source.read_package_j(busy - self._cpu_t0)
        gpu_w, gpu_u = self._gpu.read()
        gpu_mj, gpu_ts = self._gpu.read_energy()
        # Alimenta il contratto pubblico con le STESSE letture gia' scritte nel
        # SystemSample: nessuna seconda chiamata al backend GPU. Se un test o
        # un consumatore ha sostituito il monitor legacy, riallinea l'adapter
        # prima di registrare per non mescolare identita' e campioni di device
        # diversi.
        gpu_sampler = getattr(self, "_gpu_sampler", None)
        if gpu_sampler is not None:
            current_monitor = getattr(self._gpu, "_monitor", self._gpu)
            if getattr(gpu_sampler, "_monitor", current_monitor) is not current_monitor:
                from energy.gpu_sampler import _DefaultGpuSampler
                gpu_sampler = _DefaultGpuSampler(monitor=current_monitor, lock=self._lock)
                self._gpu_sampler = gpu_sampler
            record_observation = getattr(gpu_sampler, "record_observation", None)
            if callable(record_observation):
                record_observation(
                    power_w=gpu_w,
                    util_pct=gpu_u,
                    energy_mj=gpu_mj,
                    device_timestamp_ns=gpu_ts,
                    power_timestamp_s=time.monotonic(),
                    energy_acquisition_timestamp_ns=time.monotonic_ns(),
                )
        try:
            cpu_pct = psutil.cpu_percent(interval=None)
        except Exception:
            cpu_pct = 0.0
        sample = SystemSample(t=t, wall=time.time(), package_energy_j=pkg, cpu_busy_seconds=max(busy - self._cpu_t0, 0.0), cpu_percent=cpu_pct, ollama_pids=tuple(pids), ollama_io_bytes=int(stats["io_bytes"]), ollama_cpu_seconds=float(stats["cpu_seconds"]), nic_bytes=self._nic_bytes(), gpu_power_w=gpu_w, gpu_util_pct=gpu_u, gpu_energy_mj=gpu_mj, gpu_energy_ts_ns=gpu_ts)
        with self._lock:
            self._samples.append(sample)
            if len(self._samples) > 20_000:
                del self._samples[:2_000]
        return sample

    def start(self) -> None:
        self._sampler.start()

    def _sampler_start(self) -> None:
        with self._lock:
            if self._running:
                return
            if self._source.method in ("emi-counter", "pawnio-counter"):
                self._source._start_emi_sampling()
            self._stop.clear()
            pb = self._source.read_power_j()
            if pb is not None:
                self._source._power_base_j = pb
            self._cpu_t0 = self._system_busy_seconds()
            self._samples.clear()
            clear_gpu_history = getattr(self._gpu_sampler, "clear_history", None)
            if callable(clear_gpu_history):
                clear_gpu_history()
            self._thread = threading.Thread(target=self._loop, name="cw-energy-sampler", daemon=True)
            self._running = True
        self._thread.start()

    def stop(self) -> None:
        self._sampler.stop()

    def _sampler_stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._stop.set()
            self._running = False
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None

    def close(self) -> None:
        self._sampler.close()
        self._close_resources()

    def _close_resources(self) -> None:
        src = self._source
        try:
            src.stop_emi_sampling()
        except Exception:
            pass
        if getattr(src, "_emi", None) is not None:
            try:
                src._emi.close()
            except Exception:
                pass
            src._emi = None
        if getattr(src, "_pawnio", None) is not None:
            try:
                src._pawnio.close()
            except Exception:
                pass
            src._pawnio = None
        self._gpu.shutdown()

    @property
    def running(self) -> bool:
        return self._sampler.running

    @property
    def source_method(self) -> str:
        return self._source.method

    def window_counter_provenance(self, t_start: float, t_end: float, domain: str = "pkg") -> dict:
        src = self._source
        if isinstance(src, _DefaultEnergyCounter):
            src = src._source
        out = {"raw_start": None, "raw_end": None, "raw_unit": "", "domain": "", "sampling_interval_observed_s": None, "backend_version": src.version_label()}
        if src.method in ("emi-counter", "pawnio-counter"):
            with src._emi_lock:
                buf = list(src._emi_samples if domain == "pkg" else src._emi_pp1_samples)
            if len(buf) >= 2:
                out["domain"] = "PKG" if domain == "pkg" else "PP1"
                out["sampling_interval_observed_s"] = _median_sampling_interval(buf, t_start, t_end)
                if domain == "pkg":
                    if src.method == "emi-counter":
                        out["raw_unit"] = "pWh"
                    else:
                        q = getattr(src._pawnio, "quantum_j", None)
                        out["raw_unit"] = (f"counts (32-bit MSR, quantum {q:.9g} J)" if q else "counts (32-bit MSR)")
                    out["raw_start"] = src._emi_field_at(buf, t_start, 2)
                    out["raw_end"] = src._emi_field_at(buf, t_end, 2)
        elif src.method == "rapl":
            with self._lock:
                pts = [(s.t, s.package_energy_j) for s in self._samples if t_start <= s.t <= t_end and s.package_energy_j is not None]
            out["domain"] = "PKG"
            out["sampling_interval_observed_s"] = _median_sampling_interval(pts, t_start, t_end)
            if pts:
                out["raw_unit"] = "uJ (unwrapped)"
                out["raw_start"] = round(pts[0][1] * 1e6, 3)
                out["raw_end"] = round(pts[-1][1] * 1e6, 3)
        return out

    def package_energy_exact_between(self, t_start: float, t_end: float, exclude_windows: Optional[List[tuple]] = None) -> Optional[float]:
        m = self._source.method
        if m in ("emi-counter", "pawnio-counter"):
            e_buf = self._source.emi_window_energy_j(t_start, t_end, exclude_windows)
            if e_buf is not None:
                return e_buf
        if m in ("emi-counter", "pawnio-counter", "energy-file", "rapl"):
            with self._lock:
                inside = [s for s in self._samples if t_start <= s.t <= t_end and s.package_energy_j is not None]
            if len(inside) < 2:
                return None
            base = inside[-1].package_energy_j - inside[0].package_energy_j
            if exclude_windows:
                removed = 0.0
                for (xa, xb) in exclude_windows:
                    seg = [s for s in inside if xa <= s.t <= xb]
                    if len(seg) >= 2:
                        removed += (seg[-1].package_energy_j - seg[0].package_energy_j)
                base = base - removed
            return round(base, 6)
        return None

    def read_igpu_energy_j(self, t_start: float, t_end: float, exclude_windows: Optional[List[tuple]] = None) -> Optional[float]:
        if self._source.method == "emi-counter":
            v = self._source.emi_window_energy_j(t_start, t_end, exclude_windows, domain="pp1")
            self._igpu_none_reason = None if v is not None else self._source.pp1_read_reason
            return v
        self._igpu_none_reason = "metodo " + str(self._source.method) + ": il dominio PP1 esiste solo nel record EMI"
        return None

    @property
    def source_notes(self) -> List[str]:
        return self._source.notes

    @property
    def igpu_unavailable_reason(self) -> Optional[str]:
        return getattr(self, "_igpu_none_reason", None)

    def latest(self) -> Optional[SystemSample]:
        with self._lock:
            return self._samples[-1] if self._samples else None

    def samples_between(self, t_start: float, t_end: float) -> List[SystemSample]:
        return self._sampler.samples_between(t_start, t_end)

    def _samples_between(self, t_start: float, t_end: float) -> List[SystemSample]:
        with self._lock:
            inside = [s for s in self._samples if t_start <= s.t <= t_end]
            before = next((s for s in reversed(self._samples) if s.t < t_start), None)
            after = next((s for s in self._samples if s.t > t_end), None)
        out = list(inside)
        if before is not None and (not inside or inside[0].t - t_start > self.interval_s * 1.5):
            out.insert(0, self._interpolate(before, inside[0] if inside else after, t_start))
        if after is not None and (not inside or t_end - inside[-1].t > self.interval_s * 1.5):
            out.append(self._interpolate(inside[-1] if inside else before, after, t_end))
        return [s for s in out if s is not None]

    @staticmethod
    def _interpolate(a: Optional[SystemSample], b: Optional[SystemSample], t: float):
        if a is None or b is None or b.t == a.t:
            return a if (a and abs(a.t - t) < 0.4) else (b if (b and abs(b.t - t) < 0.4) else None)
        frac = (t - a.t) / (b.t - a.t)
        def num(x, y):
            if x is None or y is None:
                return None
            return x + (y - x) * frac
        return SystemSample(t=t, wall=a.wall + (b.wall - a.wall) * frac, package_energy_j=num(a.package_energy_j, b.package_energy_j), cpu_busy_seconds=num(a.cpu_busy_seconds, b.cpu_busy_seconds), cpu_percent=num(a.cpu_percent, b.cpu_percent), ollama_pids=b.ollama_pids or a.ollama_pids, ollama_io_bytes=int(num(float(a.ollama_io_bytes), float(b.ollama_io_bytes)) or 0), ollama_cpu_seconds=float(num(a.ollama_cpu_seconds, b.ollama_cpu_seconds) or 0.0), nic_bytes=int(num(float(a.nic_bytes), float(b.nic_bytes)) or 0), gpu_power_w=num(a.gpu_power_w, b.gpu_power_w), gpu_util_pct=num(a.gpu_util_pct, b.gpu_util_pct), gpu_energy_mj=num(a.gpu_energy_mj, b.gpu_energy_mj), gpu_energy_ts_ns=a.gpu_energy_ts_ns)

    def _gpu_sampler_for_window(self, samples: List[SystemSample]) -> object:
        """Restituisce il sampler pubblico allineato al monitor corrente.

        Le fixture legacy e i consumatori che sostituiscono ``_gpu`` non
        alimentano necessariamente il nuovo adapter. Solo in assenza di
        history pubbliche si travasano i ``SystemSample`` gia' disponibili:
        non viene effettuata alcuna nuova lettura hardware.
        """
        gpu = getattr(self, "_gpu", None)
        monitor = getattr(gpu, "_monitor", gpu)
        sampler = getattr(self, "_gpu_sampler", None)
        if sampler is None or getattr(sampler, "_monitor", monitor) is not monitor:
            from energy.gpu_sampler import _DefaultGpuSampler
            sampler = _DefaultGpuSampler(monitor=monitor, lock=self._lock)
            self._gpu_sampler = sampler
        try:
            has_history = bool(sampler.get_energy_readings() or sampler.get_samples())
        except Exception:
            has_history = False
        record = getattr(sampler, "record_observation", None)
        if not has_history and callable(record):
            # Per il settling servono anche i bordi delle finestre precedenti:
            # il travaso dalla sola finestra corrente perderebbe proprio quelle
            # letture e trasformerebbe ogni controllo successivo in fallback.
            source_samples = list(getattr(self, "_samples", None) or samples)
            for sample in source_samples:
                record(
                    power_w=getattr(sample, "gpu_power_w", None),
                    util_pct=getattr(sample, "gpu_util_pct", None),
                    energy_mj=getattr(sample, "gpu_energy_mj", None),
                    device_timestamp_ns=getattr(sample, "gpu_energy_ts_ns", None),
                    power_timestamp_s=float(sample.t),
                    energy_acquisition_timestamp_ns=int(float(sample.t) * 1e9),
                )
        return sampler

    @staticmethod
    def _gpu_window_reason(reason: str, backend: str) -> str:
        """Mantiene riconoscibili le cause legacy senza nascondere il token."""
        if "device_timestamp_not_advanced" in reason:
            return (f"timestamp del contatore {backend} fermo: lettura non "
                    "avanzata, non una finestra a energia zero")
        if "negative_delta" in reason:
            return (f"contatore {backend} decrescente sulla finestra: reset o "
                    "avvolgimento, non si clampa a zero")
        if "readings_not_ordered" in reason:
            return "timestamp delle letture GPU non crescenti: finestra non valida"
        if "non_monotonic_timestamps" in reason:
            return "timestamp dei campioni GPU non monotoni: finestra non valida"
        if (not reason or any(flag in reason for flag in (
            "no_valid_samples", "insufficient_samples", "insufficient_points",
            "no_integrated_segment", "power_samples_unavailable",
            "readings_not_enclosing", "counter_unavailable", "insufficient_readings",
        ))):
            return "nessun campione GPU leggibile nella finestra"
        return reason

    def _gpu_power_window(self, t_start: float, t_end: float) -> Tuple[Optional[float], str, str]:
        gpu = getattr(self, "_gpu", None)
        if gpu is None or not getattr(gpu, "available", False):
            return None, "", "canale GPU assente"
        backend = str(getattr(gpu, "backend", "") or "")
        samples = self.samples_between(t_start, t_end)
        sampler = self._gpu_sampler_for_window(samples)
        from energy.calculation import _select_gpu_method
        view = _GpuSamplerWindowView(sampler, t_start, t_end)
        try:
            method, value, span, note = _select_gpu_method(view, t_start, t_end)
        except Exception as exc:
            return None, "", f"selezione GPU non eseguibile: {type(exc).__name__}"

        # Il settling legacy dichiara non osservabili reset e timestamp fermi
        # invece di sostituirli con un integrale. Conserviamo quel contratto;
        # il profiler di riga, invece, usa il fallback riconoscibile T3.5.
        if any(flag in note for flag in (
            "negative_delta", "device_timestamp_not_advanced", "readings_not_ordered",
        )):
            return None, "", self._gpu_window_reason(note, backend)
        # Le fixture NVML storiche espongono talvolta un timestamp finto anche
        # se NVML reale non lo fornisce: il settling conserva il controllo
        # legacy su qualunque backend, senza usarlo come durata.
        readings = tuple(view.get_energy_readings())
        if len(readings) >= 2:
            ts0 = getattr(readings[-2], "device_timestamp_ns", None)
            ts1 = getattr(readings[-1], "device_timestamp_ns", None)
            try:
                if ts0 is not None and ts1 is not None and float(ts1) <= float(ts0):
                    return None, "", self._gpu_window_reason(
                        "device_timestamp_not_advanced", backend
                    )
            except (TypeError, ValueError, OverflowError):
                pass
        if method == "unavailable" or value is None:
            return None, "", self._gpu_window_reason(note, backend)
        if method.endswith("-energy") or method.endswith("-energy-approximate"):
            if len(readings) < 2:
                return None, "", "nessuna coppia di letture GPU nella finestra"
            try:
                actual_span = (
                    float(readings[-1].acquisition_timestamp_ns)
                    - float(readings[-2].acquisition_timestamp_ns)
                ) / 1e9
            except (AttributeError, TypeError, ValueError, OverflowError):
                actual_span = 0.0
            if actual_span <= 0.0:
                return None, "", "timestamp delle letture GPU non crescenti: finestra non valida"
            # Per il contatore la media e' delta / span reale dei bordi, non
            # delta / durata nominale: approximate resta esplicito nel token.
            return value / actual_span, method, note if "approximate" in method else ""
        if span <= 0.0:
            return None, "", "integrale GPU senza durata valida"
        # Il token conserva la natura dell'integrale; la causa del fallback
        # non e' un errore di settling e non deve mascherare "non stabili".
        return value / span, method, ""

    def settle_idle(self, window_s: float = 10.0, tolerance_w: float = 0.5, timeout_s: float = 120.0, step_s: float = 1.0, *, clock: Optional[Callable[[], float]] = None, sleep: Optional[Callable[[float], None]] = None) -> Optional[float]:
        _clock = clock or time.monotonic
        _sleep = sleep or time.sleep
        gpu = getattr(self, "_gpu", None)
        gpu_present = gpu is not None and bool(getattr(gpu, "available", False))
        self.last_settle_gpu_status = "not-observed" if gpu_present else "channel-absent"
        self.last_settle_gpu_reason = "" if gpu_present else "canale GPU assente"
        self.last_settle_gpu_chain = None
        gpu_reason = "" if gpu_present else "canale GPU assente"
        t0 = _clock()
        while True:
            now = _clock()
            elapsed = now - t0
            pair_ready = elapsed >= 2.0 * window_s
            current: Optional[float] = None
            previous: Optional[float] = None
            if pair_ready:
                e_cur = self.package_energy_exact_between(now - window_s, now)
                e_prev = self.package_energy_exact_between(now - 2.0 * window_s, now - window_s)
                current = (float(e_cur) / window_s if e_cur is not None and window_s > 0 else None)
                previous = (float(e_prev) / window_s if e_prev is not None and window_s > 0 else None)
            cpu_stable = (pair_ready and current is not None and previous is not None and abs(current - previous) < tolerance_w)
            gpu_stable = False
            gpu_cur: Optional[float] = None
            gpu_prev: Optional[float] = None
            if gpu_present:
                gpu_cur, chain_cur, gpu_reason_cur = self._gpu_power_window(now - window_s, now)
                if gpu_cur is not None and chain_cur:
                    self.last_settle_gpu_chain = chain_cur
                if gpu_reason_cur:
                    gpu_reason = gpu_reason_cur
                if pair_ready:
                    gpu_prev, chain_prev, gpu_reason_prev = self._gpu_power_window(now - 2.0 * window_s, now - window_s)
                    if (gpu_prev is not None and chain_prev and self.last_settle_gpu_chain is None):
                        self.last_settle_gpu_chain = chain_prev
                    if gpu_reason_prev and not gpu_reason_cur:
                        gpu_reason = gpu_reason_prev
                    if gpu_cur is not None and gpu_prev is not None:
                        gpu_stable = (abs(gpu_cur - gpu_prev) < tolerance_w)
            if cpu_stable and (gpu_stable if gpu_present else True):
                if gpu_present and gpu_stable:
                    self.last_settle_gpu_status = "stable"
                    self.last_settle_gpu_reason = ""
                return round(elapsed, 3)
            if elapsed >= timeout_s:
                if gpu_present:
                    self.last_settle_gpu_status = ("stable" if gpu_stable else "not-observed")
                    self.last_settle_gpu_reason = ("" if gpu_stable else (gpu_reason or "finestre GPU non stabili fino al tetto"))
                return None
            _sleep(max(min(step_s, timeout_s - elapsed), 0.0))

    def calibrate_idle(self, seconds: Optional[float] = None, *, extended: bool = False) -> float:
        import config as _cfg
        mode = "extended" if extended else "standard"
        mode_spec = _cfg.IDLE_CALIBRATION_MODES[mode]
        duration_s = _cfg.idle_calibration_window_s(seconds)
        n_reps = mode_spec["repetitions"]
        cv_threshold = mode_spec["cv_max_pct"]
        self.idle_power_w = None
        self.idle_provenance = None
        self.idle_calibration_mode = None
        self.calibrated_at = None
        self.baseline_stats = None
        self._idle_reps = []
        self._idle_samples_count = 0
        was_running = self._running
        if not was_running:
            self.start()
        if self._source.method not in ("rapl", "emi-counter", "pawnio-counter"):
            cause = "; ".join(self._source.notes[-3:]) or f"metodo='{self._source.method}'"
            raise RuntimeError("calibrazione idle fallita: nessun contatore di energia/potenza package disponibile. Causa: " + cause + ". Su Windows: esegui 'py diagnostics.py' (device EMI o contatore MSR via PawnIO). Su Linux: verifica che /sys/class/powercap/intel-rapl/ esista e sia leggibile (richiede root o gruppo 'power').")
        try:
            time.sleep(_cfg.IDLE_CALIBRATION_PREPARATION_S)
            means: List[float] = []
            durations: List[float] = []
            mode_used = None
            if self.on_progress:
                self.on_progress(f"Finestra idle: {duration_s:.0f} s x {n_reps} ripetizioni (totale stimato ~{duration_s * n_reps + 5:.0f} s). NON generare carico...")
            for rep in range(n_reps):
                if self.on_progress:
                    self.on_progress(f"Calibrazione idle: ripetizione {rep + 1}/{n_reps} in corso ({duration_s:.0f} s)... tieni il PC a riposo")
                window = self._source.read_idle_window_j(duration_s)
                if window is None:
                    cause = self._source.last_read_error or (f"metodo attivo: '{self._source.method}' (nessun backend a contatore reale)")
                    raise RuntimeError("calibrazione idle fallita: nessun contatore di energia package leggibile. Causa ripetizione {rep + 1}/{n_reps}: {cause}. Esegui 'py diagnostics.py' per il report completo (device EMI).")
                delta_j, dt, mode_used = window
                if delta_j < 0:
                    raise RuntimeError(f"calibrazione idle fallita: contatore decrescente (delta={delta_j:.3f} J)")
                p_rep = delta_j / max(dt, 1e-6)
                means.append(p_rep)
                durations.append(dt)
                if self.on_progress:
                    self.on_progress(f"Ripetizione {rep + 1}/{n_reps} completata: P_media = {p_rep:.2f} W su finestra di {dt:.1f} s")
            power_w = sorted(means)[len(means) // 2]
            self._idle_mode = mode_used
            self._idle_reps = means
            self._idle_samples_count = len(means)
        finally:
            if not was_running:
                self.stop()
        if BaselineStatistics is not None:
            power_windows = list(zip(means, durations))
            self.baseline_stats = BaselineStatistics.from_power_windows(power_windows, cv_max_pct=cv_threshold)
            if self.baseline_stats.window_count >= 2:
                cv = self.baseline_stats.cv_pct
                if cv > cv_threshold:
                    raise RuntimeError(f"calibrazione idle rifiutata: CV={cv:.1f}% > {cv_threshold}% (variabilita' elevata). Considera calibrazione estesa (extended=True) o verifica il carico di fondo.")
        self.idle_power_w = round(power_w, 3)
        self.idle_provenance = "calibrated"
        self.idle_calibration_mode = mode
        self.calibrated_at = time.time()
        return self.idle_power_w

    def calibrate_gpu_idle(self, seconds: Optional[float] = None, *, clock: Optional[Callable[[], float]] = None, sleep: Optional[Callable[[float], None]] = None) -> float:
        import config as _cfg
        import os as _os
        duration_s = float(seconds or _cfg.IDLE_CALIBRATION_SECONDS)
        try:
            floor_s = float(_os.getenv("CW_GPU_IDLE_WINDOW_S", "30"))
        except (TypeError, ValueError):
            floor_s = 30.0
        duration_s = max(duration_s, floor_s)
        gpu = getattr(self, "_gpu", None)
        if gpu is None or not getattr(gpu, "available", False):
            cause = str(getattr(gpu, "error", "") or "monitor GPU assente")
            raise RuntimeError(
                "calibrazione idle GPU non eseguita: nessun monitor GPU "
                f"disponibile. Causa: {cause}. La baseline resta non "
                "calibrata e la riga la dichiara con "
                "gpu_idle_provenance='identity-unavailable'.")
        if not getattr(gpu, "energy_counter", False):
            cause = str(getattr(gpu, "energy_counter_reason", "") or "ragione non dichiarata")
            raise RuntimeError(
                "calibrazione idle GPU non eseguita: il contatore cumulativo "
                f"non risponde ({cause}). Una potenza istantanea letta una "
                "volta non e' la media di una finestra da "
                f"{duration_s:.0f} s: il valore non si inventa. La riga la "
                "dichiara con gpu_idle_provenance='invalid-baseline'.")
        _clock = clock or time.monotonic
        _sleep = sleep or time.sleep
        backend = str(getattr(gpu, "backend", "") or "")
        index = getattr(gpu, "index", None)
        selection = str(getattr(gpu, "device_selection", "") or "")
        device = f"{backend}:{index}"
        if self.on_progress:
            self.on_progress(f"Baseline idle GPU {gpu.name or ''} (device {device}, selezione: {selection or 'non dichiarata'}): {duration_s:.0f} s x 3 ripetizioni, scheda a riposo, nessuna inferenza in corso...")
        reps: List[float] = []
        for rep in range(3):
            mj0, ts0 = gpu.read_energy()
            t0 = _clock()
            _sleep(duration_s)
            mj1, ts1 = gpu.read_energy()
            dt = max(_clock() - t0, 1e-6)
            if mj0 is None or mj1 is None:
                raise RuntimeError(f"calibrazione idle GPU fallita: contatore cumulativo illeggibile nella ripetizione {rep + 1}/3 (device {device}).")
            if ts0 is not None and ts1 is not None and ts1 <= ts0:
                raise RuntimeError(f"calibrazione idle GPU fallita: timestamp del contatore fermo nella ripetizione {rep + 1}/3 (ts={ts1}). La lettura non e' avanzata: non e' una finestra da zero.")
            d_mj = float(mj1) - float(mj0)
            if d_mj < 0.0:
                raise RuntimeError(f"calibrazione idle GPU fallita: contatore decrescente nella ripetizione {rep + 1}/3 (delta={d_mj:.1f} mJ): reset o avvolgimento, non si clampa a zero.")
            p_rep = (d_mj / 1000.0) / dt
            reps.append(p_rep)
            if self.on_progress:
                self.on_progress(f"Ripetizione GPU {rep + 1}/3 completata: P_media = {p_rep:.2f} W su {dt:.1f} s" + (" (delta nullo con timestamp che avanza: zero legittimo, non lettura mancante)" if d_mj == 0.0 else ""))
        power_w = sorted(reps)[len(reps) // 2]
        identity_before = self._gpu_identity()
        identity_after = self._gpu_identity()
        if (identity_before is not None and identity_after is not None and identity_before == identity_after):
            self._gpu_idle_identity = identity_before
            self._gpu_idle_reps = reps
            self._gpu_idle_window_s = duration_s
            self._gpu_idle_mode = backend
            self._gpu_idle_device = device
            self._gpu_idle_selection = selection
            self.gpu_idle_calibrated_at = time.time()
            self.idle_gpu_power_w = round(power_w, 3)
            return self.idle_gpu_power_w
        self._gpu_idle_identity = None
        self.idle_gpu_power_w = None
        raise RuntimeError("calibrazione idle GPU non conservata: l'identita' hardware e' cambiata o non disponibile durante la calibrazione (prima={identity_before}, dopo={identity_after}). La baseline non e' riutilizzabile e quella precedente e' invalidata.")

    def _gpu_identity(self) -> Optional[Tuple[str, str, str]]:
        gpu = getattr(self, "_gpu", None)
        if gpu is None or not getattr(gpu, "available", False):
            return None
        backend = str(getattr(gpu, "backend", "") or "")
        get_uuid = getattr(gpu, "get_uuid", None)
        if callable(get_uuid):
            try:
                uuid = get_uuid()
                if uuid:
                    return ("nvidia", "uuid", str(uuid))
            except Exception:
                pass
        get_amd_uuid = getattr(gpu, "get_amd_uuid", None)
        if callable(get_amd_uuid):
            try:
                uuid = get_amd_uuid()
                if uuid:
                    return ("amd", "uuid", str(uuid))
            except Exception:
                pass
        if backend == "amdsmi":
            get_bdf = getattr(gpu, "get_bdf", None)
            if callable(get_bdf):
                try:
                    bdf = get_bdf()
                    if bdf:
                        return ("amd", "bdf", str(bdf))
                except Exception:
                    pass
        return None

    def shutdown(self) -> None:
        """Chiude le risorse della sessione: monitor GPU condiviso, thread EMI, sampler.

        Idempotente: può essere chiamato più volte senza effetti collaterali.
        """
        # Ferma thread di campionamento se attivo
        if getattr(self, "_running", False):
            self._stop.set()
            if self._thread is not None:
                self._thread.join(timeout=2.0)
        # Ferma thread EMI se attivo
        if getattr(self, "_emi_thread", None) is not None:
            self._emi_stop.set()
            self._emi_thread.join(timeout=2.0)
        # Chiude monitor GPU condiviso (una sola volta)
        if not getattr(self, "_gpu_shutdown_done", False):
            gpu = getattr(self, "_gpu", None)
            if gpu is not None:
                try:
                    gpu.shutdown()
                except Exception:
                    pass
            self._gpu_shutdown_done = True
        # Chiude sampler GPU (solo history locale, non il monitor)
        gpu_sampler = getattr(self, "_gpu_sampler", None)
        if gpu_sampler is not None:
            try:
                gpu_sampler.shutdown()
            except Exception:
                pass
        # Chiude background monitor
        bg = getattr(self, "_background_monitor", None)
        if bg is not None:
            try:
                bg.shutdown()
            except Exception:
                pass

            # Adapter per usare EnergySession come AcquisitionProvider
class _EnergySessionAsProvider:
    """Adapter: EnergySession -> AcquisitionProvider."""

    def __init__(self, session_getter) -> None:
        self._session_getter = session_getter

    def _session(self):
        return self._session_getter()

    def samples_between(self, t_start: float, t_end: float) -> List[SystemSample]:
        return self._session().samples_between(t_start, t_end)

    def package_energy_exact_between(self, t_start: float, t_end: float, exclude_windows: Optional[List[tuple]] = None) -> Optional[float]:
        return self._session().package_energy_exact_between(t_start, t_end, exclude_windows)

    def read_measurement_edge(self, include_counter: bool = True) -> Dict[str, object]:
        return self._session().read_measurement_edge(include_counter)

    def read_counter_edge(self) -> Dict[str, object]:
        return self._session().read_counter_edge()

    def read_ttft_edge(self, t_first_token: float) -> Dict[str, object]:
        return self._session().read_ttft_edge(t_first_token)

    def calibrate_idle(self, window_s: float) -> float:
        return self._session().calibrate_idle(window_s)

    def settle_idle(self, window_s: float = 10.0, tolerance_w: float = 0.5) -> Tuple[float, str, str]:
        return self._session().settle_idle(window_s, tolerance_w)

    def read_igpu_energy_j(self, t_start: float, t_end: float) -> Optional[float]:
        return self._session().read_igpu_energy_j(t_start, t_end)

    def igpu_unavailable_reason(self) -> Optional[str]:
        return self._session().igpu_unavailable_reason

    def gpu_identity(self) -> Optional[Tuple[str, str, str]]:
        return self._session()._gpu_identity()

    @property
    def idle_power_w(self) -> float:
        return self._session().idle_power_w or 0.0

    @property
    def idle_provenance(self) -> Optional[str]:
        return self._session().idle_provenance

    @property
    def source_method(self) -> str:
        return self._session().source_method

    @property
    def interval_s(self) -> float:
        return self._session().interval_s

    @property
    def idle_gpu_power_w(self) -> Optional[float]:
        return self._session().idle_gpu_power_w

    @property
    def gpu_idle_identity(self) -> Optional[GpuIdentity]:
        """Converte la tupla legacy in GpuIdentity (nuovo tipo pubblico)."""
        legacy = getattr(self._session(), "_gpu_idle_identity", None)
        if legacy is None:
            return None
        vendor, id_type, value = legacy
        if id_type == "uuid":
            return GpuIdentity.create(vendor, value)
        elif id_type == "bdf":
            # Opzione A: BDF solo diagnostica, non chiave identità
            return GpuIdentity.create(vendor, "", bdf=value)
        return None

    @property
    def gpu_sampler(self) -> Optional[GpuSamplerProtocol]:
        """Espone il sampler GPU (anche se available=False, purché inizializzato)."""
        return getattr(self._session(), "_gpu_sampler", None)

    @property
    def gpu_process_energy(self) -> Optional[GpuProcessEnergyProtocol]:
        """Espone il protocollo per energia per processo se supportato."""
        sampler = getattr(self._session(), "_gpu_sampler", None)
        if sampler is not None and sampler.has_process_energy():
            return sampler  # _DefaultGpuSampler implementa GpuProcessEnergyProtocol
        return None

    def window_counter_provenance(self, t_start: float, t_end: float, domain: str = "pkg") -> dict:
        # Contratto originale di EnergySession: dict con raw_start, raw_end,
        # raw_unit, domain, sampling_interval_observed_s, backend_version.
        # Il calcolo vi accede con .get(...) dentro un try/except: restituire
        # una tupla qui significherebbe un AttributeError silenzioso e la
        # perdita della provenienza del contatore su ogni riga.
        return self._session().window_counter_provenance(t_start, t_end, domain)

    @property
    def cpu_time_resolution_s(self) -> Optional[float]:
        return getattr(self._session(), "cpu_time_resolution_s", None)

    @property
    def _gpu(self):
        return getattr(self._session(), "_gpu", None)


# Module-level wrapper for _ollama_tree_stats (backward compatibility)
def _ollama_tree_stats(pids: List[int]) -> Dict[str, float]:
    return EnergySession._ollama_tree_stats(pids)


# Singleton di sessione
SESSION = EnergySession()
