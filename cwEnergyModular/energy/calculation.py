# -*- coding: utf-8 -*-
"""
energy/calculation.py — Profilo energetico causale per inferenza LOCALE.

Formule implementate (sezione 2 della specifica, nessuna invenzione):

    E_attiva = E_package - P_idle * dt
    E_ollama = E_attiva * s
    s        = dt_cpu_ollama / dt_cpu_busy

con:
* s              : quota del tempo CPU BUSY di SISTEMA, NON quota sulla
                   capacita'. Il denominatore e' il tempo non-idle di tutti i
                   core nella stessa finestra, non N_eff * dt: sottrarre la
                   baseline e poi moltiplicare per una quota sulla capacita'
                   toglierebbe l'idle due volte, perche' P_idle * dt e' gia'
                   stato sottratto e N_eff * dt include i core inattivi.
                   La formula s = d_ollama / d_busy e' l'unica usata; una
                   quota sulla capacita' non e' implementata e non va usata.
* E_ollama       : STIMA di attribuzione, non una misura per processo. Il
                   contatore package conosce il dominio (PKG), non il
                   processo: E_ollama ripartisce una quantita' derivata con
                   una quota di tempo CPU, e l'equivalenza tempo <-> energia
                   resta un'assunzione dichiarata (protocollo v4, P4.10).
* E_package      : energia package CPU nella finestra della richiesta.
                   METODO PRINCIPALE SU WINDOWS 11 (dal 23/10): "emi-counter"
                   -> contatore package EMI CUMULATIVO (pWh, ioctl documentato
                   sul device del canale energia Intel), letto ai bordi esatti
                   della finestra dal buffer a 0,05 s; nessuna integrazione
                   perche' la grandezza e' gia' energia.
                   Su Windows senza device EMI la misurazione locale e'
                   indisponibile: LibreHardwareMonitor e il suo percorso
                   "power-integration" sono usciti dall'implementazione il
                   27/10/2026 (D18, metodo provato e superato). NIENTE RAPL/
                   perf_event_open/turbostat su Windows, NIENTE stime TDP,
                   NIENTE moltiplicatori arbitrari. Su Linux: contatore RAPL
                   ("rapl"). Su piattaforme non supportate la misurazione
                   locale CPU e' disabilitata con messaggio esplicito
                   (GUI/Ollama/cloud/CSV restano utilizzabili).
* P_idle         : potenza idle calibrata (SESSION.calibrate_idle, contatore
                   EMI su Windows o RAPL su Linux, >=30 s x 3 ripetizioni,
                   mediana);
* dt_cpu_ollama  : secondi CPU (user+system) dell'albero del motore nella
                   finestra;
* dt_cpu_busy    : secondi CPU busy NON-idle di TUTTO il sistema nella
                   stessa finestra. E' il denominatore di s.

La baseline idle e' salvata separatamente in ``baseline_energy_j`` e NON entra
in ``local_energy_j`` ne' in ``end_to_end_energy_j`` (sezioni 12.1/12.3).

GPU:
* NVIDIA dedicata -> catena dichiarata ``nvml-energy`` -> ``nvml-power-
  integral`` -> ``unavailable``. Il contatore cumulativo
  (``nvmlDeviceGetTotalEnergyConsumption``, millijoule, "since the last
  reset": doc NVIDIA verificata il 28-10-2026) si usa per DELTA fra i bordi
  della finestra; se la sonda all'apertura dice che il device non lo espone,
  o il delta e' negativo (reset del driver), o la finestra ha sottofinestre
  escluse che il contatore non sa sottrarre, si integra la POTENZA
  (``nvml-power-integral``) e lo si dichiara in ``gpu_attribution_method``,
  che comincia sempre con il token del percorso usato. In entrambi i casi
  si sottrae la potenza GPU a idle calibrata sullo STESSO intervallo
  (confine: whole-device). La stessa catena vale per le GPU AMD via AMD SMI,
  con prefisso ``amdsmi`` (``amdsmi_get_energy_count``: accumulator x
  counter_resolution in microjoule, doc ROCm verificata il 28-10-2026), ed
  e' il FALLBACK: si usa solo se NVML non risponde, mai in parallelo. Su AMD
  il timestamp del contatore (1 ns) distingue una lettura ferma da uno zero
  legittimo; un delta negativo e' un reset o un avvolgimento e si copre con
  l'integrale, senza clamparlo a zero.
  L'utilizzo medio e' solo campo diagnostico
  (gpu_utilization_share), NON un moltiplicatore: la potenza GPU riflette
  gia' il carico, quindi moltiplicare per lo share conteggierebbe il
  carico due volte. Attribuzione per processo (nvmlDeviceGetProcess-
  Utilization) esposta in gpu_process_energy_j quando disponibile,
  altrimenti N/A con nota;
* iGPU Intel/AMD integrata -> NON viene aggiunta alcuna quota separata a
  local_energy_j quando la sorgente CPU e' il package: l'energia della
  grafica integrata e' GIÀ inclusa nel contatore package. Il dominio PP1
  del record EMI viene letto come campo INFORMATIVO igpu_energy_j, mai
  sommato. La vecchia euristica IGPU_POWER_SHARE e' deprecata e non usata.

Coerenza finestra (correzioni A1/B1): E_package e baseline coprono SEMPRE
lo stesso intervallo [t_start, t_end] ridotto delle sottofinestre escluse:
la baseline e' P_idle * dt_effettiva, mai scalata su una porzione diversa
dell'integrale. Con backend attivo l'energia package e' letta ESATTAMENTE
a t_start/t_end dal contatore cumulativo campionato a 0,05 s (lock del
sampler); il percorso sui campioni interpolati resta solo come
fallback dichiarato nelle note.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

import psutil

from core.contracts.acquisition import AcquisitionProvider
from core.contracts.gpu_sampler import (
    BOUNDARY_TOLERANCE_S,
    MAX_BOUNDARY_DRIFT_S,
    MAX_BOUNDARY_INTERP_S,
    MAX_GAP_S,
    MIN_COVERAGE_RATIO,
    EnergyReading,
    ExclusionWindow,
    GpuIdentity,
    IntegrationResult,
    PowerSample,
    ValidSegment,
)
from energy.acquisition import SESSION, _EnergySessionAsProvider, SystemSample, is_external_counter


# ---------------------------------------------------------------------------
# GPU: classificazione temporale e selezione della provenienza (T3.5)
# ---------------------------------------------------------------------------
# Queste funzioni lavorano esclusivamente sui tipi pubblici del sampler. In
# particolare acquisition_timestamp_ns e' il tempo locale monotono della
# lettura; device_timestamp_ns resta diagnostico e non determina la durata.


def _validate_window(window_start: float, window_end: float) -> None:
    """Rifiuta finestre non finite o prive di durata positiva."""
    if not (math.isfinite(window_start) and math.isfinite(window_end)):
        raise ValueError("window bounds must be finite")
    if window_end <= window_start:
        raise ValueError("window_end must be greater than window_start")


def _classify_energy_readings(
    readings: Sequence[EnergyReading],
    window_start: float,
    window_end: float,
) -> Tuple[str, Optional[float], Optional[float], float]:
    """Classifica l'ultima coppia di letture rispetto alla finestra richiesta.

    ``standard`` richiede che le letture racchiudano la finestra entro 100 ms;
    ``approximate`` ammette una deriva massima di 2 s e restituisce ``U_t``.
    Una coppia non ordinata, non racchiudente, con energia mancante/non finita
    o con delta negativo e' ``invalid``: il chiamante deve dichiarare il
    fallback, mai presentare il delta come una misura standard.
    """
    _validate_window(window_start, window_end)
    if len(readings) < 2:
        return "invalid", None, None, 0.0
    first, last = readings[-2], readings[-1]
    try:
        t_start = float(first.acquisition_timestamp_ns) / 1e9
        t_end = float(last.acquisition_timestamp_ns) / 1e9
        e_start = float(first.energy_mj)
        e_end = float(last.energy_mj)
    except (TypeError, ValueError, OverflowError):
        return "invalid", None, None, 0.0
    if not all(math.isfinite(v) for v in (t_start, t_end, e_start, e_end)):
        return "invalid", None, None, 0.0
    if t_end <= t_start or e_end < e_start:
        return "invalid", None, None, 0.0

    start_standard = window_start - BOUNDARY_TOLERANCE_S <= t_start <= window_start
    end_standard = window_end <= t_end <= window_end + BOUNDARY_TOLERANCE_S
    if start_standard and end_standard:
        return "standard", t_start, t_end, 0.0

    start_approx = window_start - MAX_BOUNDARY_DRIFT_S <= t_start <= window_start
    end_approx = window_end <= t_end <= window_end + MAX_BOUNDARY_DRIFT_S
    if start_approx and end_approx:
        u_t = (window_start - t_start) + (t_end - window_end)
        return "approximate", t_start, t_end, u_t
    return "invalid", None, None, 0.0


def _energy_history_invalid_reason(readings: Sequence[EnergyReading]) -> str:
    """Spiega perche' l'ultima coppia non puo' alimentare il contatore."""
    if len(readings) < 2:
        return "insufficient_readings"
    first, last = readings[-2], readings[-1]
    try:
        t0 = float(first.acquisition_timestamp_ns) / 1e9
        t1 = float(last.acquisition_timestamp_ns) / 1e9
        e0 = float(first.energy_mj)
        e1 = float(last.energy_mj)
    except (TypeError, ValueError, OverflowError):
        return "invalid_energy"
    if not all(math.isfinite(v) for v in (t0, t1, e0, e1)):
        return "invalid_energy"
    if t1 <= t0:
        return "readings_not_ordered"
    if e1 < e0:
        return "negative_delta"
    return "readings_not_enclosing"


def _check_energy_delta_available_for_window(
    sampler: object,
    window_start: float,
    window_end: float,
) -> Tuple[bool, Optional[float], str, bool, float, float]:
    """Restituisce disponibilita', delta in joule, nota, approximate, ``U_t`` e span."""
    _validate_window(window_start, window_end)
    if sampler is None or not getattr(sampler, "available", False):
        return False, None, "gpu_unavailable", False, 0.0, 0.0
    if not getattr(sampler, "energy_counter", False):
        return False, None, "counter_unavailable", False, 0.0, 0.0
    try:
        readings = tuple(sampler.get_energy_readings())
    except Exception as exc:
        return False, None, f"energy_history_unavailable:{type(exc).__name__}", False, 0.0, 0.0
    classification, t0, t1, u_t = _classify_energy_readings(
        readings, window_start, window_end
    )
    if classification == "invalid" or t0 is None or t1 is None:
        return False, None, _energy_history_invalid_reason(readings), False, 0.0, 0.0
    first, last = readings[-2], readings[-1]
    # AMD SMI espone un timestamp hardware di avanzamento. Un timestamp
    # numerico fermo o regressivo invalida il delta (non e' una finestra da
    # zero); timestamp assenti o non finiti restano diagnostici, come S07.
    if _sampler_vendor(sampler) == "amd":
        try:
            device_t0 = float(first.device_timestamp_ns)
            device_t1 = float(last.device_timestamp_ns)
        except (TypeError, ValueError, OverflowError):
            device_t0 = device_t1 = math.nan
        if (math.isfinite(device_t0) and math.isfinite(device_t1)
                and device_t1 <= device_t0):
            return False, None, "device_timestamp_not_advanced", False, 0.0, 0.0
    delta_j = (float(last.energy_mj) - float(first.energy_mj)) / 1000.0
    approximate = classification == "approximate"
    note = "approximate" if approximate else ""
    if abs(delta_j) < 1e-12:
        note = "zero_delta_approximate" if approximate else "zero_delta"
    return True, delta_j, note, approximate, u_t, t1 - t0


def _coerce_exclusion_windows(
    exclude_windows: Optional[Sequence[object]],
) -> List[ExclusionWindow]:
    """Accetta il formato pubblico e le tuple legacy ``(start, end)``."""
    result: List[ExclusionWindow] = []
    for item in exclude_windows or ():
        if isinstance(item, ExclusionWindow):
            result.append(item)
            continue
        try:
            start, end = item[0], item[1]
            reason = item[2] if len(item) > 2 else "excluded"
            reasons = tuple(reason) if isinstance(reason, (list, tuple, set)) else (str(reason),)
            result.append(ExclusionWindow(float(start), float(end), reasons))
        except (TypeError, ValueError, IndexError):
            continue
    return result


def _clip_and_merge_exclusions(
    exclude_windows: Optional[Sequence[object]],
    window_start: float,
    window_end: float,
) -> List[ExclusionWindow]:
    """Ritaglia e fonde le esclusioni senza contare due volte le sovrapposizioni."""
    clipped: List[ExclusionWindow] = []
    for exclusion in _coerce_exclusion_windows(exclude_windows):
        start = max(exclusion.start_s, window_start)
        end = min(exclusion.end_s, window_end)
        if start < end:
            clipped.append(ExclusionWindow(start, end, exclusion.reasons))
    merged: List[ExclusionWindow] = []
    for current in sorted(clipped, key=lambda item: (item.start_s, item.end_s)):
        if merged and current.start_s <= merged[-1].end_s:
            previous = merged[-1]
            reasons = previous.reasons + tuple(
                reason for reason in current.reasons if reason not in previous.reasons
            )
            merged[-1] = ExclusionWindow(
                previous.start_s, max(previous.end_s, current.end_s), reasons
            )
        else:
            merged.append(current)
    return merged


def _valid_gpu_segments(samples: Sequence[PowerSample]) -> List[ValidSegment]:
    """Spezza la storia su campioni invalidi, timestamp non crescenti e gap."""
    segments: List[ValidSegment] = []
    start: Optional[int] = None
    for index, sample in enumerate(samples):
        usable = (
            sample.power_w is not None
            and math.isfinite(sample.power_w)
            and sample.power_w >= 0.0
            and math.isfinite(sample.t)
        )
        if not usable:
            if start is not None:
                segments.append(ValidSegment(start, index - 1, samples[start].t, samples[index - 1].t))
                start = None
            continue
        if start is None:
            start = index
            continue
        previous = samples[index - 1]
        if sample.t <= previous.t or sample.t - previous.t > MAX_GAP_S:
            segments.append(ValidSegment(start, index - 1, samples[start].t, samples[index - 1].t))
            start = index
    if start is not None:
        segments.append(ValidSegment(start, len(samples) - 1, samples[start].t, samples[-1].t))
    return segments


def _find_exclusion_at(
    exclusions: Sequence[ExclusionWindow], timestamp: float
) -> Optional[ExclusionWindow]:
    for exclusion in exclusions:
        if exclusion.start_s == timestamp or exclusion.end_s == timestamp:
            return exclusion
    return None


def _interpolate_gpu_power_at_boundary(
    samples: Sequence[PowerSample],
    segment: ValidSegment,
    timestamp: float,
    exclusions: Sequence[ExclusionWindow],
    current_exclusion: Optional[ExclusionWindow],
) -> Tuple[Optional[float], bool]:
    """Interpola solo fra campioni validi vicini, senza attraversare altre esclusioni."""
    before: Optional[PowerSample] = None
    after: Optional[PowerSample] = None
    for index in range(segment.start_idx, segment.end_idx + 1):
        sample = samples[index]
        if sample.power_w is None or not math.isfinite(sample.power_w) or sample.power_w < 0:
            continue
        if current_exclusion is not None and current_exclusion.start_s <= sample.t <= current_exclusion.end_s:
            continue
        if sample.t == timestamp:
            return float(sample.power_w), True
        if sample.t < timestamp and (before is None or sample.t > before.t):
            before = sample
        elif sample.t > timestamp and (after is None or sample.t < after.t):
            after = sample
    if before is None or after is None:
        return None, False
    if timestamp - before.t > MAX_BOUNDARY_INTERP_S or after.t - timestamp > MAX_BOUNDARY_INTERP_S:
        return None, False
    for exclusion in exclusions:
        if exclusion is current_exclusion:
            continue
        if not (after.t <= exclusion.start_s or before.t >= exclusion.end_s):
            return None, False
    span = after.t - before.t
    if span <= 0:
        return None, False
    fraction = (timestamp - before.t) / span
    return before.power_w + fraction * (after.power_w - before.power_w), True


@dataclass
class _GpuIntegrationPoints:
    points: List[Tuple[float, float]] = field(default_factory=list)
    used_indices: Set[int] = field(default_factory=set)
    boundary_interpolations: int = 0
    boundary_exact_samples: int = 0
    actual_span_s: float = 0.0
    valid: bool = False
    reason: str = ""


def _build_gpu_integration_points(
    samples: Sequence[PowerSample],
    segment: ValidSegment,
    seg_start: float,
    seg_end: float,
    exclusions: Sequence[ExclusionWindow],
    current_exclusion: Optional[ExclusionWindow],
) -> _GpuIntegrationPoints:
    inner = [
        index for index in range(segment.start_idx, segment.end_idx + 1)
        if seg_start <= samples[index].t <= seg_end
        and samples[index].power_w is not None
        and math.isfinite(samples[index].power_w)
        and samples[index].power_w >= 0.0
    ]
    if not inner:
        return _GpuIntegrationPoints(reason="no_valid_samples")
    if len(inner) < 2:
        return _GpuIntegrationPoints(reason="insufficient_points")

    points: List[Tuple[float, float]] = []
    used: Set[int] = set()
    interpolations = 0
    exact = 0
    first, last = samples[inner[0]], samples[inner[-1]]
    if first.t == seg_start:
        points.append((first.t, float(first.power_w)))
        used.add(inner[0])
        exact += 1
    else:
        power, ok = _interpolate_gpu_power_at_boundary(
            samples, segment, seg_start, exclusions, current_exclusion
        )
        if ok:
            points.append((seg_start, float(power)))
            interpolations += 1
        else:
            points.append((first.t, float(first.power_w)))
            used.add(inner[0])
    for index in inner[1:-1]:
        points.append((samples[index].t, float(samples[index].power_w)))
        used.add(index)
    if last.t == seg_end:
        points.append((last.t, float(last.power_w)))
        used.add(inner[-1])
        exact += 1
    else:
        power, ok = _interpolate_gpu_power_at_boundary(
            samples, segment, seg_end, exclusions, current_exclusion
        )
        if ok:
            points.append((seg_end, float(power)))
            interpolations += 1
        else:
            points.append((last.t, float(last.power_w)))
            used.add(inner[-1])

    deduplicated: List[Tuple[float, float]] = []
    for point in sorted(points, key=lambda item: item[0]):
        if deduplicated and deduplicated[-1][0] == point[0]:
            continue
        deduplicated.append(point)
    span = deduplicated[-1][0] - deduplicated[0][0] if len(deduplicated) >= 2 else 0.0
    return _GpuIntegrationPoints(
        points=deduplicated,
        used_indices=used,
        boundary_interpolations=interpolations,
        boundary_exact_samples=exact,
        actual_span_s=span,
        valid=len(deduplicated) >= 2 and span > 0.0,
        reason="" if len(deduplicated) >= 2 and span > 0.0 else "insufficient_points",
    )


def _integrate_gpu_points(points: Sequence[Tuple[float, float]]) -> float:
    energy = 0.0
    for (t0, p0), (t1, p1) in zip(points, points[1:]):
        if t1 > t0:
            energy += 0.5 * (p0 + p1) * (t1 - t0)
    return energy


def _try_power_integration(
    samples: Sequence[PowerSample],
    exclude_windows: Optional[Sequence[object]],
    window_start: float,
    window_end: float,
) -> IntegrationResult:
    """Integra la potenza sulla finestra netta e conserva la diagnostica."""
    _validate_window(window_start, window_end)
    samples = list(samples)
    exclusions = _clip_and_merge_exclusions(exclude_windows, window_start, window_end)
    history_valid = sum(
        sample.power_w is not None and math.isfinite(sample.power_w) and sample.power_w >= 0.0
        for sample in samples
    )
    window_valid = sum(
        sample.power_w is not None and math.isfinite(sample.power_w) and sample.power_w >= 0.0
        and window_start <= sample.t <= window_end for sample in samples
    )
    net_valid = sum(
        sample.power_w is not None and math.isfinite(sample.power_w) and sample.power_w >= 0.0
        and window_start <= sample.t <= window_end
        and not any(ex.start_s <= sample.t <= ex.end_s for ex in exclusions)
        for sample in samples
    )
    in_exclusions = sum(
        sample.power_w is not None and math.isfinite(sample.power_w) and sample.power_w >= 0.0
        and any(ex.start_s <= sample.t <= ex.end_s for ex in exclusions)
        for sample in samples
    )
    net_span = window_end - window_start - sum(ex.end_s - ex.start_s for ex in exclusions)
    base = dict(
        history_valid_samples=history_valid,
        window_valid_samples=window_valid,
        net_valid_samples=net_valid,
        samples_in_exclusions=in_exclusions,
    )
    if net_span <= 0.0:
        return IntegrationResult(0.0, 0.0, False, "no_net_window", **base)
    if len(samples) < 2:
        return IntegrationResult(0.0, 0.0, False, "insufficient_samples", **base)
    if any(not math.isfinite(sample.t) for sample in samples) or any(
        samples[index].t <= samples[index - 1].t for index in range(1, len(samples))
    ):
        return IntegrationResult(0.0, 0.0, False, "non_monotonic_timestamps", **base)
    segments = _valid_gpu_segments(samples)
    if not segments:
        return IntegrationResult(0.0, 0.0, False, "no_valid_samples", **base)

    boundaries = [window_start]
    for exclusion in exclusions:
        boundaries.extend((exclusion.start_s, exclusion.end_s))
    boundaries.append(window_end)
    integration_segments = [
        (boundaries[index], boundaries[index + 1])
        for index in range(0, len(boundaries) - 1, 2)
        if boundaries[index + 1] > boundaries[index]
    ]
    total_energy = 0.0
    total_span = 0.0
    integrated = 0
    interpolations = 0
    exact = 0
    used: Set[int] = set()
    for seg_start, seg_end in integration_segments:
        covering = [
            segment for segment in segments
            if segment.start_t <= seg_end and segment.end_t >= seg_start
        ]
        if not covering:
            continue
        # Un segmento valido non attraversa gap/invalidi: usare il primo
        # candidato evita di concatenare implicitamente segmenti separati.
        segment = covering[0]
        current = _find_exclusion_at(exclusions, seg_start) or _find_exclusion_at(exclusions, seg_end)
        points = _build_gpu_integration_points(
            samples, segment, seg_start, seg_end, exclusions, current
        )
        if not points.valid:
            continue
        energy = _integrate_gpu_points(points.points)
        if not math.isfinite(energy) or energy < 0.0:
            continue
        total_energy += energy
        total_span += points.actual_span_s
        integrated += 1
        interpolations += points.boundary_interpolations
        exact += points.boundary_exact_samples
        used.update(points.used_indices)
    coverage = total_span / net_span if net_span > 0.0 else 0.0
    result = IntegrationResult(
        energy_j=total_energy,
        span_s=total_span,
        valid=integrated > 0 and coverage >= MIN_COVERAGE_RATIO,
        reason="" if integrated > 0 and coverage >= MIN_COVERAGE_RATIO else (
            "no_integrated_segment" if integrated == 0 else "coverage_insufficient"
        ),
        coverage_ratio=coverage,
        segments_integrated=integrated,
        samples_used_unique=len(used),
        boundary_interpolations=interpolations,
        boundary_exact_samples=exact,
        **base,
    )
    return result


def _sampler_identity(sampler: object) -> Optional[GpuIdentity]:
    try:
        identity = sampler.get_identity()
    except Exception:
        return None
    return identity if isinstance(identity, GpuIdentity) else None


def _sampler_vendor(sampler: object, identity: Optional[GpuIdentity] = None) -> Optional[str]:
    identity = identity if identity is not None else _sampler_identity(sampler)
    if identity is not None and identity.vendor in ("nvidia", "amd"):
        return identity.vendor
    backend = getattr(sampler, "backend", "")
    return {"nvml": "nvidia", "amdsmi": "amd"}.get(backend)


def _select_gpu_method(
    sampler: object,
    window_start: float,
    window_end: float,
    exclude_windows: Optional[Sequence[object]] = None,
) -> Tuple[str, Optional[float], float, str]:
    """Seleziona il token senza mai confondere contatore, integrale e assenza."""
    _validate_window(window_start, window_end)
    if sampler is None or not getattr(sampler, "available", False):
        return "unavailable", None, 0.0, "gpu_unavailable"
    identity = _sampler_identity(sampler)
    vendor = _sampler_vendor(sampler, identity)
    if vendor is None:
        return "unavailable", None, 0.0, "identity_unavailable"
    clipped = _clip_and_merge_exclusions(exclude_windows, window_start, window_end)
    available, delta_j, energy_note, approximate, u_t, energy_span = (
        _check_energy_delta_available_for_window(
            sampler, window_start, window_end
        )
    )
    if available and not clipped:
        base = "nvml-energy" if vendor == "nvidia" else "amdsmi-energy"
        method = base + ("-approximate" if approximate else "")
        note = energy_note
        if approximate:
            note = f"{note};U_t={u_t:.6f}s" if note else f"U_t={u_t:.6f}s"
        else:
            note = f"{note};U_t=0.000000s" if note else "U_t=0.000000s"
        # Delta e span provengono dalla stessa storia: una lettura aggiunta
        # durante il calcolo non puo' cambiare l'intervallo della baseline.
        return method, delta_j, energy_span, note

    integration = _try_power_integration(
        sampler.get_samples(), clipped, window_start, window_end
    ) if getattr(sampler, "power_samples_exist", False) else IntegrationResult(
        0.0, 0.0, False, "power_samples_unavailable"
    )
    if integration.valid:
        method = "nvml-power-integral" if vendor == "nvidia" else "amdsmi-power-integral"
        note_parts = [part for part in (energy_note, "power_integration") if part]
        return method, integration.energy_j, integration.span_s, ";".join(note_parts)
    reason = integration.reason or "no_method_available"
    note = ";".join(part for part in (energy_note, reason) if part)
    return "unavailable", None, 0.0, note or "no_method_available"


@dataclass
class LocalEnergyResult:
    duration_s: float = 0.0
    # Durata della finestra TTFT (primo token), quando disponibile. None quando
    # il runner non ha registrato il bordo (stream disattivato o primo token
    # assente): in quel caso la riga non ha una separazione di fase e il campo
    # active_energy_j e' l'unico numero disponibile.
    ttft_s: Optional[float] = None
    ttft_available: bool = False
    # v4-TTFT (requisito di implementazione della v4, non congelato nel
    # protocollo: li' P6.4 e' la simulazione Monte Carlo): QUOTE package e
    # attiva sulle due sottofinestre, quando il bordo
    # TTFT e' disponibile e il contatore risponde. NON sono due misure: sono la
    # ripartizione proporzionale del valore di riga -- il package con
    # s = e_ttft/(e_ttft+e_gen) letto sulle due sottofinestre, la baseline con
    # la frazione di tempo monotono -- quindi la somma delle due quote e' la
    # riga per costruzione e una delle due sub-attive puo' uscire negativa
    # quando i due scalari non concordano. None quando la separazione non e'
    # calcolabile (bordo mancante o fuori finestra, contatore assente su una
    # sub, una sub negativa, somma non positiva).
    package_energy_ttft_j: Optional[float] = None
    package_energy_generation_j: Optional[float] = None
    baseline_energy_ttft_j: Optional[float] = None
    baseline_energy_generation_j: Optional[float] = None
    active_energy_ttft_j: Optional[float] = None
    active_energy_generation_j: Optional[float] = None
    package_energy_j: float = 0.0
    # Valore GREZZO del contatore sulla finestra, senza il clamp a zero di
    # package_energy_j. Un contatore cumulativo non produce incrementi negativi
    # in condizioni normali; se succede, il numero che lo dichiara e' questo.
    package_energy_raw_j: Optional[float] = None
    idle_power_w: float = 0.0
    baseline_energy_j: float = 0.0
    active_energy_j: float = 0.0
    # E_package - baseline CON SEGNO. Negativo significa "la finestra ha
    # consumato meno della baseline": e' un dato, non un errore da azzerare.
    active_energy_raw_j: float = 0.0
    # True solo se la sottrazione ha senso: raw >= 0, P_idle calibrata,
    # package effettivamente letto e contatore non invalidato. Con
    # active_valid=False, active_energy_j resta osservabile ma non e' una
    # quantita' utilizzabile per l'attribuzione.
    active_valid: bool = False
    ollama_active_energy_j: float = 0.0
    cpu_time_share: float = 0.0
    # Quota GREZZA d_ollama/d_busy, senza clamp a [0,1]; None quando il
    # denominatore e' nullo. E' il numero che dice se il clamp ha nascosto
    # qualcosa.
    cpu_time_share_raw: Optional[float] = None
    # "" oppure il primo token anomalo per gravita':
    # "d_busy=0" | "d_busy>capacita'" | "d_ollama>d_busy".
    share_anomaly: str = ""
    gpu_available: bool = False
    gpu_device_index: Optional[int] = None
    gpu_board_energy_j: float = 0.0
    gpu_energy_attributed_j: float = 0.0
    gpu_energy_attributed_raw_j: float = 0.0
    gpu_utilization_share: float = 0.0
    # attribuzione per processo NVIDIA (N/A se NVML non la espone)
    gpu_process_energy_j: Optional[float] = None
    # Punto 2: provenienza della potenza idle GPU usata nello scorporo
    # ("calibrated" | "identity-unavailable" | "invalid-baseline" | "device-changed");
    # "" se la GPU dedicata non e' stata misurata.
    gpu_idle_provenance: str = ""
    igpu_energy_j: Optional[float] = None   # informativo, MAI sommato
    package_window_source: str = ""         # exact-counter | samples-fallback |
                                             # counter-invalid | unavailable
    idle_provenance: Optional[str] = None   # calibrated|session|uncalibrated
    measurement_boundary: str = ""
    cpu_attribution_method: str = ""
    gpu_attribution_method: str = ""
    # canale che ha prodotto package_energy_j di questa riga (emi-counter |
    # rapl | energy-file | unavailable): identico a SESSION.source_method al
    # momento della misura, salvato PER RIGA. I token storici
    # "power-integration"/"librehardwaremonitor*" restano validi per le righe
    # gia' archiviate in experiment_results/, non sono piu' prodotti.
    energy_calculation_method: str = ""
    # True solo quando il numero della riga viene da un contatore ESTERNO alla
    # catena (energy-file via CW_ENERGY_FILE). Booleano e non un'etichetta:
    # escludere i contatori esterni da un'analisi deve essere un filtro, non
    # un confronto fra stringhe.
    external_counter: bool = False
    # ---- provenienza del contatore (contratto alt_lhm §3) ----------------
    # Valori GREZZI agli estremi della finestra, nell'unita' nativa del canale:
    # pWh per EMI, uJ per RAPL. Un campo vuoto dichiara l'assenza; un numero
    # inventato no.
    raw_start: Optional[float] = None
    raw_end: Optional[float] = None
    raw_unit: str = ""
    # Dominio del contatore: PKG per l'energia package, PP1 per l'iGPU.
    domain: str = ""
    # Cadenza REALE (mediana dei delta) del buffer nella finestra, non quella
    # richiesta in config (0,5 s) ne' quella dichiarata dal sampler (0,05 s):
    # sotto spin il tick osservato e' piu' lento del nominale.
    sampling_interval_observed_s: Optional[float] = None
    # Versione del percorso di lettura (emi-reader/..., kernel RAPL).
    backend_version: str = ""
    notes: List[str] = field(default_factory=list)
    # Diagnostica cpu-time-share (per riga)
    ollama_pids_used: str = ""          # lista PID usati, separati da virgola
    d_ollama_cpu_s: float = 0.0         # delta CPU-time Ollama nella finestra
    d_busy_s: float = 0.0               # delta CPU busy nella finestra
    n_samples_in_window: int = 0        # campioni nella finestra [t_start, t_end]
    # ---- denominatore dello share dichiarato (rev_metodo §2b) ------------
    # La quota e' d_ollama/d_busy, ma il rapporto ha senso solo se si dice su
    # QUALE intervallo e' calcolato e quale capacita' era disponibile:
    # d_busy_s <= cpu_busy_capacity_cores * cpu_share_window_s e' la
    # disuguaglianza verificabile a posteriori. La finestra e' quella
    # dell'energia, gia' ridotta delle sottofinestre escluse.
    cpu_share_window_s: float = 0.0
    cpu_busy_capacity_cores: int = 0    # core LOGICI (psutil percpu)
    # Passo minimo non nullo osservato nei cpu_times per processo: la
    # granularita' reale del contatore (il tick del kernel), non i 100 ns
    # nominali di GetProcessTimes. Una finestra confrontabile con questo passo
    # ha un delta CPU quantizzato.
    cpu_time_resolution_s: Optional[float] = None
    # True se un processo presente a t_start non era piu' leggibile a t_end:
    # il suo tempo CPU non e' nel numeratore e la finestra non e' integra.
    # Non e' una prova indipendente da ``engine_tree_changed``: sotto la
    # definizione congelata (protocollo v4) descrivono lo STESSO insieme --
    # questo e' il nome storico, l'altro quello che governa l'invalidazione.
    worker_exit_in_window: bool = False
    # ---- P5: bordo di misura e integrita' dell'albero ---------------------
    # True quando l'insieme delle identita' a t_end non e' un sovrainsieme di
    # quello a t_start: un worker e' sparito (o il PID e' stato riusato).
    # In quel caso la sua CPU non e' nel numeratore e s e' sottostimato in una
    # direzione sola: la quota NON si calcola, non si sostituisce con un
    # fallback che eredita la stessa perdita.
    engine_tree_changed: bool = False
    tree_born: str = ""                 # identita' nate, "pid:create_time;..."
    tree_lost: str = ""                 # identita' perse, stesso formato
    # Provenienza della quota: direct-edge | samples-fallback |
    # not-computed-tree-changed | not-observable. Un numero senza provenienza
    # non dice da dove viene.
    cpu_share_source: str = ""
    # False quando la quota non e' una stima utilizzabile: albero cambiato,
    # denominatore nullo, numeratore non osservabile o d_ollama > d_busy.
    # ``cpu_time_share = 0.0`` non basta: da solo e' indistinguibile da
    # "nessuna CPU usata".
    cpu_time_share_valid: bool = False
    # Baseline del blocco (P_pre, mediana di tre finestre) applicata a questa
    # riga; None = si usa lo stato della sessione. P_post non entra mai qui.
    baseline_pre_w: Optional[float] = None
    # Finestra ENERGETICA dai bordi del contatore, distinta dalla finestra
    # CPU: dt_W_s e' il tempo su cui e' stato letto il contatore,
    # cpu_share_window_s quello su cui sono stati letti i cpu_times.
    dt_W_s: float = 0.0
    # emi-counter-ts | python-monotonic | python-window ("" = non dichiarato)
    edge_time_source: str = ""
    edge_spread_s: Optional[float] = None
    emi_ts_start_100ns: Optional[int] = None
    emi_ts_end_100ns: Optional[int] = None
    # direct-ioctl | buffer-interp | samples-fallback | unavailable
    emi_edge_source: str = ""
    edge_start_utc: str = ""
    edge_end_utc: str = ""


class CasualWattLocalEnergyProfiler:
    """Profilatore causale: misura la finestra [t_start, t_end] sui campioni."""

    def __init__(self) -> None:
        self.session = _EnergySessionAsProvider(lambda: SESSION)

    def _profile_igpu_in_package(
        self,
        method: str,
        t_start: float,
        t_end: float,
        exclusions: Sequence[tuple],
        res: LocalEnergyResult,
        notes: List[str],
    ) -> None:
        res.gpu_attribution_method = (
            "igpu-included-in-package (no separate term added; "
            "IGPU_POWER_SHARE heuristic deprecated and unused)"
        )
        igpu_fn = getattr(self.session, "read_igpu_energy_j", None)
        if callable(igpu_fn):
            try:
                res.igpu_energy_j = igpu_fn(t_start, t_end, exclusions)
            except Exception:
                res.igpu_energy_j = None
        if res.igpu_energy_j is not None:
            notes.append(
                "iGPU: contatore PP1 del record EMI, delta letto ai bordi "
                "di finestra (stessa IOCTL del package, nessuna "
                "integrazione) come campo INFORMATIVO igpu_energy_j "
                "(gia' incluso nel package, NON sommato)"
            )
        else:
            why = getattr(self.session, "igpu_unavailable_reason", None)
            notes.append(
                f"iGPU: metodo {method}, dominio PP1 non espresso"
                + (f" ({why})" if why else "")
                + "; energia iGPU inclusa nel package "
                "(dichiarato, nessuna quota inventata)"
            )

    def _profile_gpu_protocol(
        self,
        sampler: object,
        samples: Sequence[SystemSample],
        t_start: float,
        t_end: float,
        exclusions: Sequence[tuple],
        ollama_pids: Optional[List[int]],
        res: LocalEnergyResult,
        notes: List[str],
    ) -> None:
        """Calcola la parte GPU usando soltanto il contratto pubblico T3.5."""
        res.gpu_available = bool(getattr(sampler, "available", False))
        identity = _sampler_identity(sampler)
        vendor = _sampler_vendor(sampler, identity)
        res.gpu_device_index = (
            identity.index if identity is not None
            else getattr(sampler, "index", None)
            if sampler is not None and res.gpu_available
            else None
        )
        device_note = getattr(sampler, "device_note", "")
        if device_note:
            notes.append(device_note)

        # La baseline e' valida solo se entrambe le identita' sono verificabili
        # e same_device() restituisce True. None non significa "cambiata".
        calibrated_raw = getattr(self.session, "gpu_idle_identity", None)
        if calibrated_raw is None:
            calibrated_raw = getattr(self.session, "_gpu_idle_identity", None)

        def _as_identity(value: object) -> Optional[GpuIdentity]:
            if isinstance(value, GpuIdentity):
                return value
            if isinstance(value, tuple) and len(value) == 3:
                vendor_name, id_type, raw = value
                vendor_name = {"nvml": "nvidia", "amdsmi": "amd"}.get(vendor_name, vendor_name)
                return GpuIdentity.create(
                    vendor_name,
                    str(raw) if id_type == "uuid" else "",
                    bdf=str(raw) if id_type == "bdf" else None,
                )
            return None

        calibrated_id = _as_identity(calibrated_raw)
        current_id = identity
        provenance = "identity-unavailable"
        same_device: Optional[bool] = None
        if calibrated_id is not None and current_id is not None:
            try:
                same_device = calibrated_id.same_device(current_id)
            except Exception:
                same_device = None
        idle_gpu_raw = getattr(self.session, "idle_gpu_power_w", None)
        baseline_valid = False
        if same_device is True:
            try:
                idle_candidate = float(idle_gpu_raw)
                if math.isfinite(idle_candidate) and idle_candidate > 0.0:
                    baseline_valid = True
                    provenance = "calibrated"
                else:
                    provenance = "invalid-baseline"
            except (TypeError, ValueError, OverflowError):
                provenance = "invalid-baseline"
        elif same_device is False:
            provenance = "device-changed"
        idle_gpu_w = float(idle_gpu_raw) if baseline_valid else 0.0
        res.gpu_idle_provenance = provenance

        try:
            method, board_value, gpu_dt, method_note = _select_gpu_method(
                sampler, t_start, t_end, exclusions
            )
        except Exception as exc:
            method, board_value, gpu_dt = "unavailable", None, 0.0
            method_note = f"selection_error:{type(exc).__name__}"
        if method_note:
            notes.append(f"GPU provenance: {method_note}")

        if method == "unavailable" or board_value is None:
            source_method = getattr(self.session, "source_method", "")
            if not res.gpu_available and source_method == "energy-file":
                res.gpu_attribution_method = "not-applicable"
                return
            if not res.gpu_available and source_method in ("emi-counter", "pawnio-counter"):
                self._profile_igpu_in_package(
                    source_method, t_start, t_end, exclusions, res, notes
                )
                return
            res.gpu_attribution_method = f"unavailable ({method_note or 'no_method_available'})"
            notes.append(
                "GPU: nessuna misurazione energetica utilizzabile; "
                "il contatore non viene sostituito da una stima"
            )
            return

        board_j = float(board_value)
        backend = "nvml" if vendor == "nvidia" else "amdsmi"
        platform = getattr(sampler, "platform_context", "")
        platform_txt = f", platform={platform}" if platform and platform != "unknown" else ""
        if method.endswith("power-integral"):
            power_field = getattr(sampler, "power_field", "")
            power_unit = getattr(sampler, "power_unit", "")
            field_txt = f", power={power_field} [{power_unit}]" if power_field else ""
            method_txt = f"{method} (integrated span {gpu_dt:.6f}s{field_txt}{platform_txt})"
        else:
            method_txt = f"{method} (counter delta over {gpu_dt:.6f}s{platform_txt})"

        # Utilizzo solo diagnostico: non entra mai come moltiplicatore.
        util_values = [
            float(sample.gpu_util_pct) for sample in samples[1:]
            if getattr(sample, "gpu_power_w", None) is not None
            and getattr(sample, "gpu_util_pct", None) is not None
        ]
        util_share = sum(util_values) / len(util_values) / 100.0 if util_values else 1.0
        active_gpu_j = board_j - idle_gpu_w * gpu_dt
        res.gpu_board_energy_j = round(board_j, 6)
        res.gpu_utilization_share = round(util_share, 6)
        res.gpu_energy_attributed_raw_j = round(active_gpu_j, 6)
        res.gpu_energy_attributed_j = round(active_gpu_j, 6)
        idle_txt = "calibrated idle" if provenance == "calibrated" else f"NO idle baseline ({provenance})"
        res.gpu_attribution_method = (
            f"{method_txt} minus {idle_txt} over the same span; "
            "boundary=whole-device; utilization kept as diagnostic field only (NOT a multiplier)"
        )
        gpu_name = (identity.name if identity is not None else None) or getattr(sampler, "name", "GPU")
        notes.append(
            f"GPU '{gpu_name}': board {board_j:.2f} J, attribuiti "
            f"{active_gpu_j:.2f} J (whole-device, no double count)"
        )
        if active_gpu_j < 0.0:
            notes.append(
                f"energia GPU attribuita grezza {active_gpu_j:+.3f} J < 0: "
                "il valore firmato resta nel record"
            )
        if provenance == "device-changed":
            notes.append(
                "baseline idle GPU non applicabile: il dispositivo corrente non coincide "
                f"con quello calibrato (calibrato={calibrated_id}, corrente={current_id}). "
                "Nessuna sottrazione della baseline: energia GPU = potenza totale della scheda, "
                "sovrastima dichiarata."
            )
        elif provenance == "identity-unavailable":
            notes.append(
                "baseline idle GPU non applicabile: identita' hardware non verificabile "
                "(calibrazione o dispositivo corrente). Nessuna sottrazione della baseline: "
                "energia GPU = potenza totale della scheda, sovrastima dichiarata."
            )
        elif provenance == "invalid-baseline":
            notes.append(
                "baseline idle GPU non applicabile: potenza idle non valida (non convertibile, "
                "non finita o non positiva). Nessuna sottrazione della baseline: energia GPU = "
                "potenza totale della scheda, sovrastima dichiarata."
            )

        # Attribuzione per processo opzionale: il campo resta informativo e non
        # modifica mai board_j o active_gpu_j.
        process = getattr(self.session, "gpu_process_energy", None)
        if process is None and getattr(sampler, "has_process_energy", lambda: False)():
            process = sampler
        if process is None:
            notes.append(
                "GPU process-level attribution non supportata dal monitor attivo -> "
                "gpu_process_energy_j = N/A"
            )
        elif not ollama_pids:
            notes.append("GPU: gpu_process_energy_j = N/A (nessun PID Ollama dichiarato)")
        else:
            values: List[float] = []
            reasons: List[str] = []
            try:
                for pid in ollama_pids:
                    value, reason = process.get_process_energy(
                        int(pid), int(t_start * 1e9), int(t_end * 1e9)
                    )
                    if value is None:
                        reasons.append(str(reason or "ragione non dichiarata"))
                    else:
                        values.append(float(value))
                if not reasons and len(values) == len(ollama_pids):
                    res.gpu_process_energy_j = round(sum(values), 6)
                    notes.append(
                        "GPU: attribuzione per processo NVML disponibile "
                        "(campo informativo, non sommato all'energia whole-device)"
                    )
                else:
                    notes.append(
                        "GPU: gpu_process_energy_j = N/A (" + "; ".join(reasons) + ")"
                    )
            except Exception as exc:
                notes.append(
                    "GPU process-level attribution unavailable (N/A): "
                    f"{type(exc).__name__}"
                )

    # ------------------------------------------------------------------ core
    def profile_window(
        self,
        t_start: float,
        t_end: float,
        ollama_pids: Optional[List[int]] = None,
        direct_io_delta: Optional[float] = None,
        direct_cpu_delta: Optional[float] = None,
        direct_busy_delta: Optional[float] = None,
        worker_exit_in_window: bool = False,
        exclude_windows: Optional[List[tuple]] = None,
        edge_start: Optional[Dict[str, object]] = None,
        edge_end: Optional[Dict[str, object]] = None,
        edge_ttft: Optional[Dict[str, object]] = None,
        baseline_pre_w: Optional[float] = None,
        engine_tree_changed: bool = False,
        tree_born: str = "",
        tree_lost: str = "",
    ) -> LocalEnergyResult:
        """Profilazione causale della finestra [t_start, t_end].

        direct_cpu_delta / direct_busy_delta: numeratore e denominatore dello
        share letti agli stessi estremi. Quando forniti, sostituiscono i delta
        ricavati dai campioni. Con sottofinestre escluse il denominatore
        diretto copre il segmento di inferenza (la stessa lettura del
        numeratore), non le sottofinestre escluse: la nota della riga lo dice.

        exclude_windows: lista di (a, b) da SCORPORARE dal calcolo (es. la
        chiamata al LLM Judge, che avviene DOPO l'inferenza e non deve essere
        attribuita al modello valutato). Le finestre escluse riducono dt,
        sottraggono il tempo busy Ollama e accorciano la coda dei campioni per
        lo share CPU — tutto dichiarato nelle note.

        edge_start / edge_end: bordo di misura (``read_measurement_edge``).
        Quando ci sono entrambi, la finestra energetica e' quella del
        contatore: l'energia e' la differenza diretta dei due valori (una
        IOCTL per bordo, nessuna interpolazione) e ``dt_W_s`` e' la differenza
        dei timestamp 100 ns del PKG. Se il contatore manca, l'energia torna
        al buffer e ``emi_edge_source`` lo dichiara. Con sottofinestre escluse
        la differenza diretta non puo' scorporarle: si usa il percorso buffer,
        gia' ridotto, e lo dichiara.

        baseline_pre_w: P_pre del blocco (P1.5). Sostituisce lo stato
        mutabile della sessione, cosi' le righe dello stesso blocco sono
        confrontabili; P_post non entra mai nella sottrazione.

        engine_tree_changed: se True un worker presente a t_start non c'era
        piu' a t_end (o il PID e' stato riusato). La quota non si calcola:
        ``cpu_time_share = 0.0`` con ``cpu_time_share_valid = False`` e
        ``cpu_share_source = "not-computed-tree-changed"``. Gli ingressi
        grezzi (d_ollama, d_busy, identita' nate/perse) restano nella riga.
        """
        res = LocalEnergyResult()
        notes: List[str] = []
        dt = max(t_end - t_start, 1e-6)

        # ---- P5: la finestra energetica e' quella del contatore ------------
        # I bordi sono letti sullo stesso orologio del buffer (monotono, prima
        # dell'IOCTL): usarli come estremi dell'energia evita che dt e
        # integrazione descrivano due intervalli diversi. Senza bordi resta la
        # finestra Python di sempre, dichiarata.
        has_edges = edge_start is not None and edge_end is not None
        if has_edges:
            win_start = float(edge_start.get("t_counter_mono", t_start))
            win_end = float(edge_end.get("t_counter_mono", t_end))
            if win_end > win_start:
                t_start, t_end = win_start, win_end
                dt = win_end - win_start
            else:
                has_edges = False
                notes.append(
                    "bordi di misura non ordinati (t_start >= t_end): "
                    "finestra Python usata, nessun dt dai contatori")

        # ---- scorporo sottofinestre escluse (es. LLM Judge) ----------------
        excl = sorted(
            [(max(a, t_start), min(b, t_end)) for a, b in (exclude_windows or [])
             if b > t_start and a < t_end and max(b, t_end) - min(a, t_start) > 0],
            key=lambda w: w[0],
        )
        excl_s = sum(b - a for a, b in excl)
        if excl_s > 0:
            excl_txt = ", ".join(f"[{a:.2f}-{b:.2f}]" for a, b in excl)
            notes_excl = (
                f"sottofinestre escluse dal profilo ({excl_s:.2f} s: {excl_txt}): "
                "energia del LLM Judge SCORPORATA dal modello valutato"
            )
            dt = max(dt - excl_s, 1e-6)
        else:
            notes_excl = ""

        # Dopo eventuale adeguamento dei bordi, aggiorna dt e dt_W_s
        res.duration_s = dt
        res.dt_W_s = round(dt, 6)
        if has_edges:
            dt_w, edge_time_source = self._edge_dt_w(edge_start, edge_end)
            if excl_s > 0:
                # l'esclusione e' misurata in secondi monotoni, dt_W in un'altra
                # base: si usa la finestra Python gia' ridotta, dichiarata.
                dt_w = max((t_end - t_start) - excl_s, 1e-6)
                edge_time_source = "python-monotonic"
            elif dt_w is None:
                # nessun timestamp utilizzabile sui bordi: la finestra Python
                # resta l'unico intervallo dichiarabile.
                dt_w = max(t_end - t_start, 1e-6)
                edge_time_source = "python-monotonic"
            res.dt_W_s = round(dt_w, 6)
            res.duration_s = res.dt_W_s
            res.edge_time_source = edge_time_source
            res.edge_start_utc = str(edge_start.get("t_wall_utc", "") or "")
            res.edge_end_utc = str(edge_end.get("t_wall_utc", "") or "")
            res.edge_spread_s = max(
                float(edge_start.get("edge_spread_s", 0.0) or 0.0),
                float(edge_end.get("edge_spread_s", 0.0) or 0.0),
            )
            res.emi_ts_start_100ns = self._edge_counter_ts(edge_start)
            res.emi_ts_end_100ns = self._edge_counter_ts(edge_end)
        else:
            res.edge_time_source = "python-window"

        samples: List[SystemSample] = self.session.samples_between(t_start, t_end)
        if notes_excl:
            notes.append(notes_excl)

        # Diagnostica: numero campioni nella finestra
        res.n_samples_in_window = len(samples)

        # ---------------------------------------------------------- CPU part
        busy_first = samples[0].cpu_busy_seconds if samples else 0.0
        busy_last = samples[-1].cpu_busy_seconds if samples else 0.0

        idle_power_w = self.session.idle_power_w
        idle_proven = getattr(self.session, "idle_provenance", None)
        if baseline_pre_w is not None:
            # P1.5: P_pre del blocco, non lo stato mutabile della sessione.
            # Il valore viene dal runner, che ha gia' calibrato (3 x >=30 s,
            # mediana); il post non entra mai qui.
            idle_power_w = float(baseline_pre_w)
            res.baseline_pre_w = round(float(baseline_pre_w), 6)
            notes.append(
                f"baseline del blocco P_pre={float(baseline_pre_w):.3f} W "
                "applicata a questa riga (override dello stato di sessione)"
            )
        if idle_power_w is None:
            # B3: NESSUNA micro-calibrazione in mezzo al benchmark (blocca e
            # avviene a macchina calda -> sovrastima P_idle). Se l'utente non
            # ha calibrato, la baseline e' 0 con provenienza dichiarata.
            idle_power_w = 0.0
            idle_proven = "uncalibrated"
            notes.append(
                "P_idle NON calibrato (provenienza 'uncalibrated'): "
                "baseline_energy_j = 0; eseguire 'Calibra idle' dalla GUI "
                "(>=30 s x 3 ripetizioni, PC a riposo) prima del benchmark"
            )
        res.idle_power_w = float(idle_power_w or 0.0)
        res.idle_provenance = idle_proven

        method = self.session.source_method
        # Un solo token che dice DA QUALE CANALE viene il package_energy_j di
        # QUESTA riga. Fino ad ora il nome del canale compariva solo dentro
        # stringhe composite (cpu_attribution_method, measurement_boundary),
        # quindi un CSV di risultati che accoda righe di run fatti con canali
        # diversi -- emi-counter, rapl, energy-file -- non era
        # auto-descrittivo senza il file di run metadata.
        res.energy_calculation_method = method
        # D14: stesso canale, lettura diversa. Un filtro non deve dedurre
        # "esterno" dal testo del token.
        res.external_counter = is_external_counter(method)

        # ---- provenienza del contatore (raw + cadenza reale + versione) ---
        # Contratto di alt_lhm §3: senza i valori grezzi e la cadenza
        # osservata, package_energy_j richiede di fidarsi del buffer. Qui si
        # persiste cio' che si puo' dichiarare; un canale senza contatore
        # lascia i grezzi vuoti, non a zero.
        prov_fn = getattr(self.session, "window_counter_provenance", None)
        if callable(prov_fn):
            try:
                prov = prov_fn(t_start, t_end, "pkg") or {}
            except Exception as exc:  # mai un crash: campo assente + nota
                prov = {}
                notes.append(
                    f"provenienza contatore non disponibile ({type(exc).__name__})")
            res.raw_start = prov.get("raw_start")
            res.raw_end = prov.get("raw_end")
            res.raw_unit = prov.get("raw_unit", "") or ""
            res.domain = prov.get("domain", "") or ""
            res.sampling_interval_observed_s = prov.get(
                "sampling_interval_observed_s")
            res.backend_version = prov.get("backend_version", "") or ""

        # ---- B1: energia package ESATTA ai bordi della finestra -----------
        # Con backend attivo si legge il contatore integrato a 0,05 s (stesso
        # lock del thread di integrazione) esattamente a t_start e t_end:
        # nessuna interpolazione sui campioni a ~0,25-0,5 s. Il percorso sui
        # campioni resta SOLO come fallback dichiarato nelle note.
        e_package: Optional[float] = None
        counter_increment_invalid = False
        # P5: con la coppia di bordi e nessuna sottofinestra da scorporare,
        # l'energia e' la DIFFERENZA dei due valori del contatore: nessuna
        # interpolazione fra campioni, nessun percorso sul buffer. Se il
        # contatore manca si torna al buffer e il token lo dichiara.
        if has_edges and not excl:
            edge_delta = self._edge_counter_delta(edge_start, edge_end)
            if edge_delta is not None and edge_delta < 0.0:
                counter_increment_invalid = True
                e_package = edge_delta
                res.package_window_source = "counter-invalid"
                res.emi_edge_source = "counter-invalid"
                notes.append(
                    "delta negativo del contatore package ai bordi "
                    f"({edge_delta:+.6f} J): reset o riporto; "
                    "la finestra e' invalida e non usa il fallback sui campioni"
                )
            elif edge_delta is not None:
                e_package = None
            # Il registro puo' non essere stato aggiornato fra i due bordi: i
            # due timestamp PKG sono allora lo stesso record e la differenza
            # vale 0,0 J, che non e' "il package non ha consumato" ma l'assenza
            # di una lettura nuova. Stessa regola gia' in vigore per il dominio
            # PP1 (``_emi_pp1_frozen``) e per il ramo giudice del runner v4
            # (``benchmark_v4.py``, "stesso record ai bordi"): qui la finestra e'
            # invalida, non degradata. Con PawnIO il timestamp non esiste
            # (``ts_100ns`` e' None) e la domanda non e' decidibile: si lascia
            # rispondere il bordo, come per PP1 con meno di due campioni.
            ts_edge0 = self._edge_counter_ts(edge_start)
            ts_edge1 = self._edge_counter_ts(edge_end)
            if not counter_increment_invalid and ts_edge0 is not None \
                    and ts_edge1 is not None and ts_edge1 <= ts_edge0:
                counter_increment_invalid = True
                e_package = edge_delta if edge_delta is not None else 0.0
                res.package_window_source = "counter-invalid"
                res.emi_edge_source = "counter-invalid"
                notes.append(
                    "contatore package non avanzato fra i bordi "
                    f"(ts_100ns {ts_edge0} -> {ts_edge1}): i due bordi hanno "
                    "letto lo stesso record, quindi il delta "
                    f"({float(e_package):+.6f} J) non e' una misura e la "
                    "finestra e' invalida; non si usa il fallback sui campioni"
                )
            e_edge = self._edge_energy_j(edge_start, edge_end)
            if counter_increment_invalid:
                e_edge = None
            if e_edge is not None:
                e_package = e_edge
                res.emi_edge_source = "direct-ioctl"
                notes.append(
                    "energia package = differenza del contatore fra i due "
                    "bordi (una IOCTL per bordo, nessuna interpolazione)")
                # I grezzi della riga devono essere quelli dei BORDI, non
                # quelli interpolati dal buffer: il campo cita il numero
                # effettivamente letto agli estremi.
                pkg_raw_0 = self._edge_raw_value(edge_start)
                pkg_raw_1 = self._edge_raw_value(edge_end)
                if pkg_raw_0 is not None and pkg_raw_1 is not None:
                    res.raw_start = pkg_raw_0
                    res.raw_end = pkg_raw_1
                    res.raw_unit = (
                        self._edge_raw_unit(edge_start)
                        or self._edge_raw_unit(edge_end) or "pWh")
                    res.domain = "pkg"
            else:
                if not counter_increment_invalid:
                    edge_reason = (
                        str(edge_start.get("counter_error") or "")
                        or str(edge_end.get("counter_error") or "")
                        or "valore assente o non crescente"
                    )
                    notes.append(
                        "differenza diretta del contatore non disponibile ai "
                        f"bordi ({edge_reason}): energia dal buffer a 0,05 s "
                        "(interpolazione dichiarata, emi_edge_source=buffer-interp)")
        exact_fn = getattr(self.session, "package_energy_exact_between", None)
        if e_package is None and not counter_increment_invalid and callable(exact_fn):
            try:
                e_package = exact_fn(t_start, t_end, excl)
            except Exception as exc:  # mai un crash: degrada al fallback
                notes.append(f"lettura esatta contatore fallita ({type(exc).__name__})")
                e_package = None
            if e_package is not None and has_edges:
                res.emi_edge_source = "buffer-interp"
                if excl:
                    notes.append(
                        "sottofinestre escluse: la differenza diretta fra i "
                        "bordi non puo' scorporarle; energia dal buffer gia' "
                        "ridotto (emi_edge_source=buffer-interp)")
            # Il percorso a campioni ora conserva il segno (energy_session:
            # ``package_energy_exact_between`` non tronca piu'): un negativo e'
            # un reset o un riporto fra i due campioni estremi. Va dichiarato
            # come finestra invalida, perche' il ramo sotto, con ``e_package``
            # negativo, l'avrebbe mascherata degradando ai campioni interpolati
            # e presentando una seconda lettura della stessa grandezza.
            if e_package is not None and e_package < 0.0:
                counter_increment_invalid = True
                res.package_window_source = "counter-invalid"
                res.emi_edge_source = "counter-invalid"
                notes.append(
                    "delta negativo del contatore package sul percorso a "
                    f"campioni ({float(e_package):+.6f} J): reset o riporto fra "
                    "i campioni estremi; il valore firmato resta in riga, la "
                    "finestra e' invalida e non degrada ai campioni interpolati"
                )
        if e_package is not None and e_package >= 0.0 \
                and not counter_increment_invalid:
            res.package_window_source = "exact-counter"
            if not res.emi_edge_source:
                res.emi_edge_source = "buffer-interp"
            if res.emi_edge_source == "direct-ioctl":
                _edge_txt = (
                    "window read exactly as the difference of the counter at "
                    "the two measurement edges (one IOCTL per edge; no "
                    "interpolation, no integration)"
                )
            elif not counter_increment_invalid:
                _edge_txt = (
                    "window read exactly at t_start/t_end from the 0.05 s "
                    + ("cumulative package counter buffer (no integration)"
                       if method in ("emi-counter", "pawnio-counter")
                       else "integration counter")
                )
            res.cpu_attribution_method = (
                f"{method}; cpu-time-share attribution, ESTIMATE "
                "(E_attiva * d_ollama/d_busy; share of system BUSY time, "
                "not of capacity); " + _edge_txt
            )
        elif not counter_increment_invalid:
            # FALLBACK dichiarato: differenza dei campioni interpolati
            pkg_first = next((s.package_energy_j for s in samples if s.package_energy_j is not None), None)
            pkg_last = next(
                (s.package_energy_j for s in reversed(samples) if s.package_energy_j is not None),
                None,
            )
            if pkg_first is not None and pkg_last is not None:
                res.package_window_source = "samples-fallback"
                res.emi_edge_source = "samples-fallback"
                notes.append(
                    "fallback dichiarato: E_package da campioni interpolati "
                    f"(~{self.session.interval_s}s) perche' il contatore esatto "
                    "non era leggibile ai bordi della finestra"
                )
                e_package = 0.0
                prev = samples[0]
                for cur in samples[1:]:
                    if cur.package_energy_j is not None \
                            and prev.package_energy_j is not None:
                        e_package += cur.package_energy_j - prev.package_energy_j
                    prev = cur
                res.cpu_attribution_method = (
                    f"{method}; cpu-time-share attribution, ESTIMATE "
                    "(E_attiva * d_ollama/d_busy; share of system BUSY time, "
                    "not of capacity)"
                )
            else:
                e_package = 0.0
                res.package_window_source = "unavailable"
                res.emi_edge_source = "unavailable"
                notes.append(
                    "nessun campione package nella finestra: misurazione locale "
                    "dichiarata indisponibile (metodo attivo: "
                    f"'{self.session.source_method}')"
                )
                res.cpu_attribution_method = "unavailable"

        # Il protocollo conserva il segno degli incrementi. Un valore
        # negativo non e' energia fisica negativa: segnala una finestra non
        # interpretabile o una variazione del contatore e resta disponibile
        # per il gate metodologico tramite il valore grezzo.
        res.package_energy_j = round(float(e_package), 6)
        res.package_energy_raw_j = round(float(e_package), 6)
        # ---- A1: baseline SEMPRE sulla stessa finestra dell'integrale -----
        # La vecchia logica "coda inattiva" scalava la baseline su
        # [t_start, t_last_active] mentre E_package copriva tutta la
        # finestra: E_attiva accumulava P_idle * durata_coda (sovrastima).
        # Ora le due grandezze coprono lo STESSO intervallo:
        #     baseline = P_idle * dt_W_s   (finestra del contatore, gia'
        #     ridotta delle sottofinestre escluse, coerenza B2)
        # Con i bordi di misura dt_W_s e' il tempo dei timestamp del
        # contatore, non la finestra Python: baseline ed energia restano
        # sullo stesso intervallo fisico.
        res.baseline_energy_j = round(
            res.idle_power_w * float(res.dt_W_s or dt), 6)
        # La sottrazione conserva il segno previsto dal protocollo. I valori
        # negativi restano nel dataset e active_valid li esclude dalle
        # attribuzioni utilizzabili.
        active_raw = float(e_package) - res.baseline_energy_j
        res.active_energy_raw_j = round(active_raw, 6)
        res.active_energy_j = round(active_raw, 6)

        # ---- v4-TTFT: separazione TTFT / generazione ------------------------
        # Quando il runner ha registrato il bordo del primo token (t_ttft), la
        # finestra [t_start, t_end] si spezza in due sottofinestre e il valore
        # di riga viene RIPARTITO fra le due fasi in proporzione all'energia
        # letta sulle sottofinestre: non e' una misura delle due fasi. Senza il
        # bordo la riga resta intera: il campo ttft_available lo dichiara, e
        # active_energy_j e' l'unico numero disponibile. Nessuna stima del TTFT
        # quando manca.
        ttft_edge = edge_ttft
        if ttft_edge is not None and ttft_edge.get("t_ttft_mono") is not None:
            t_ttft = float(ttft_edge["t_ttft_mono"])
            if t_start < t_ttft < t_end:
                res.ttft_s = round(t_ttft - t_start, 6)
                res.ttft_available = True
                # Energia package su ciascuna sottofinestra, stessa regola del
                # percorso unico (bordi di misura quando disponibili, altrimenti
                # buffer). Nessuna interpolazione, nessun trapezio.
                e_ttft = self.session.package_energy_exact_between(
                    t_start, t_ttft,
                    exclude_windows=[w for w in excl if w[1] <= t_ttft] or None,
                )
                e_gen = self.session.package_energy_exact_between(
                    t_ttft, t_end,
                    exclude_windows=[(max(a, t_ttft), b) for a, b in excl if b > t_ttft] or None,
                )
                # Deriva fra il delta dei bordi e la SOMMA GREZZA delle sub
                # (informazione, non correzione; stessa soglia 1e-3).
                if e_ttft is not None and e_gen is not None:
                    pkg_sum = float(e_ttft) + float(e_gen)
                    if (e_package is not None
                            and abs(pkg_sum - float(e_package)) > 1e-3):
                        notes.append(
                            "deriva fra il delta dei bordi e la somma delle "
                            f"sottofinestre: {float(e_package):+.6f} J contro "
                            f"{pkg_sum:+.6f} J (stesso contatore, finestre "
                            "parziali)"
                        )

                # Separazione per RIPARTIZIONE: le sub non sono il valore di riga,
                # che resta quello del percorso primario. Il rapporto
                # s = e_ttft / (e_ttft + e_gen) distribuisce e_package fra le
                # due fasi. Se una sub e' None, negativa, o la somma non e'
                # positiva, la separazione non e' calcolabile: i campi restano
                # None, niente clamp, niente invenzione. La riga (package/active)
                # non si tocca mai.
                separabile = (
                    e_ttft is not None and e_gen is not None
                    and float(e_ttft) >= 0.0 and float(e_gen) >= 0.0
                    and (float(e_ttft) + float(e_gen)) > 0.0
                )
                if separabile:
                    # Baseline scalata sulle sottofinestre con la FRAZIONE di
                    # tempo monotono: mantiene l'identita' somma delle due
                    # sub-baseline = baseline di riga anche quando dt_W_s
                    # (contatore) != t_end - t_start (monotono).
                    dt = float(t_end - t_start)
                    frac_ttft = ((t_ttft - t_start) / dt) if dt > 0.0 else 0.0
                    res.baseline_energy_ttft_j = round(
                        res.baseline_energy_j * frac_ttft, 6)
                    res.baseline_energy_generation_j = round(
                        res.baseline_energy_j - res.baseline_energy_ttft_j, 6)
                    denom = float(e_ttft) + float(e_gen)
                    s = float(e_ttft) / denom
                    if e_package is not None:
                        res.package_energy_ttft_j = round(
                            float(e_package) * s, 6)
                        res.package_energy_generation_j = round(
                            float(e_package) - res.package_energy_ttft_j, 6)
                    if res.package_energy_ttft_j is not None:
                        res.active_energy_ttft_j = round(
                            res.package_energy_ttft_j
                            - res.baseline_energy_ttft_j, 6)
                    if res.active_energy_ttft_j is not None:
                        res.active_energy_generation_j = round(
                            res.active_energy_j - res.active_energy_ttft_j, 6)
                    notes.append(
                        "separazione TTFT/generazione: ripartizione "
                        "proporzionale del valore di riga, STIMA "
                        "(s=e_ttft/(e_ttft+e_gen)), non misura delle due "
                        "fasi; baseline scalata sulla frazione di tempo "
                        f"(P_idle={res.idle_power_w:.3f} W)"
                    )
                else:
                    res.package_energy_ttft_j = None
                    res.package_energy_generation_j = None
                    res.baseline_energy_ttft_j = None
                    res.baseline_energy_generation_j = None
                    res.active_energy_ttft_j = None
                    res.active_energy_generation_j = None
                    if e_ttft is None or e_gen is None:
                        notes.append(
                            "bordo TTFT registrato ma contatore non disponibile su "
                            "una delle due sottofinestre: la separazione non e' "
                            "calcolabile e active_energy_j e' l'unico numero "
                            f"(e_ttft={e_ttft}, e_gen={e_gen})"
                        )
                    else:
                        notes.append(
                            "bordo TTFT registrato ma separazione non calcolabile "
                            f"(e_ttft={float(e_ttft):+.6f} J, "
                            f"e_gen={float(e_gen):+.6f} J): una delle due e' "
                            "negativa o la somma non e' positiva"
                        )
            else:
                notes.append(
                    "bordo TTFT fuori della finestra "
                    f"(t_ttft={t_ttft:.6f}, finestra [{t_start:.6f}, {t_end:.6f}]): "
                    "separazione non calcolabile"
                )
        else:
            res.ttft_available = False

        idle_missing = (
            res.idle_provenance is None
            or res.idle_provenance == "uncalibrated"
        )
        res.active_valid = bool(
            active_raw >= 0.0
            and not idle_missing
            and not counter_increment_invalid
            and res.package_window_source != "unavailable"
        )
        if active_raw < 0.0:
            notes.append(
                f"E_attiva grezza {active_raw:+.3f} J < 0 (package "
                f"{float(e_package):.3f} J < baseline {res.baseline_energy_j:.3f} J): "
                "active_valid=False; il valore firmato resta nel record"
            )

        # ---- B2: cpu busy sugli intervalli NON esclusi (coerenza) ---------
        busy_direct = (direct_busy_delta is not None and direct_busy_delta >= 0.0)
        if busy_direct:
            # Denominatore letto agli stessi estremi del numeratore (una sola
            # chiamata): e' la lettura coerente con direct_cpu_delta. Con
            # sottofinestre escluse copre il segmento di inferenza, non le
            # escluse, e la nota lo dichiara.
            dt_cpu_busy = float(direct_busy_delta)
            notes.append(
                "cpu busy di sistema da lettura esatta agli estremi, nella "
                "stessa chiamata del numeratore"
                + ("; il denominatore copre il segmento di inferenza, non le "
                   "sottofinestre escluse" if excl else "")
            )
        elif excl:
            def _in_excl(a: float, b: float) -> bool:
                return any(not (b <= x or a >= y) for x, y in excl)
            pairs = list(zip(samples[1:], samples[:-1]))
            kept = [(p, q) for p, q in pairs if not _in_excl(q.t, p.t)]
            d_busy = 0.0
            for p, q in kept:
                d_busy += max(p.cpu_busy_seconds - q.cpu_busy_seconds, 0.0)
            dt_cpu_busy = d_busy
        else:
            dt_cpu_busy = max(busy_last - busy_first, 0.0)

        # delta CPU-time albero Ollama: preferisce letture esatte agli estremi
        # [t_start, t_end] (direct_cpu_delta), fallback ai campioni se assente
        cpu_direct = (direct_cpu_delta is not None and direct_cpu_delta >= 0)
        if cpu_direct:
            d_ollama = direct_cpu_delta
            notes.append("cpu-time Ollama da lettura esatta agli estremi [t_start, t_end]")
        elif excl:
            # scorporo judge: somma i delta di ollama_cpu_seconds SOLO sugli
            # intervalli non esclusi (p = campione piu' recente, q = precedente)
            d_ollama = 0.0
            for p, q in kept:
                if p.ollama_pids and q.ollama_pids:
                    d_ollama += max(p.ollama_cpu_seconds - q.ollama_cpu_seconds, 0.0)
        else:
            d_ollama = self._ollama_cpu_delta(samples)
        d_ollama_observed = d_ollama is not None
        if not d_ollama_observed:
            d_ollama = 0.0
            notes.append(
                "cpu-time Ollama non osservabile: share = 0.0 con "
                "cpu_time_share_valid=False (conservativo, nessun valore "
                "inventato)")
        # Il denominatore si dichiara: intervallo del rapporto = tratto in cui
        # sono stati letti i cpu_times (t_cpu_mid sui bordi, altrimenti la
        # finestra energetica) e capacita' = core logici su cui e' aggregato
        # cpu_busy_seconds. Con i bordi la disuguaglianza d_busy <= core *
        # cpu_share_window_s torna verificabile.
        share_win = dt
        if has_edges:
            try:
                mid0 = float(edge_start.get("t_cpu_mid"))
                mid1 = float(edge_end.get("t_cpu_mid"))
            except (TypeError, ValueError):
                mid0 = mid1 = 0.0
            if mid1 > mid0:
                share_win = mid1 - mid0
        res.cpu_share_window_s = round(share_win, 6)
        res.cpu_busy_capacity_cores = int(psutil.cpu_count(logical=True) or 0)
        # Il rapporto si calcola GREZZO: un clamp silenzioso a [0,1] rendeva
        # indistinguibile un d_ollama > d_busy (contabilita' incoerente, es.
        # letture non simultanee o CPU-time perso) da uno share di 1 legittimo.
        capacity_s = res.cpu_busy_capacity_cores * res.cpu_share_window_s
        share_raw: Optional[float] = None
        anomalies: List[str] = []
        if dt_cpu_busy <= 0.0:
            anomalies.append("d_busy=0")
        else:
            share_raw = d_ollama / dt_cpu_busy
            if capacity_s > 0.0 and dt_cpu_busy > capacity_s + 1e-6:
                anomalies.append("d_busy>capacita'")
            if d_ollama > dt_cpu_busy:
                anomalies.append("d_ollama>d_busy")
        res.engine_tree_changed = bool(engine_tree_changed)
        res.tree_born = str(tree_born or "")
        res.tree_lost = str(tree_lost or "")
        # La colonna porta UNA anomalia (la prima per gravita': denominatore
        # nullo, denominatore impossibile, numeratore maggiore del denominatore);
        # le note le portano tutte, cosi' nessuna viene persa.
        res.share_anomaly = anomalies[0] if anomalies else ""
        share = 0.0 if share_raw is None else min(max(share_raw, 0.0), 1.0)
        res.cpu_time_share = round(share, 6)
        if engine_tree_changed:
            # D1: la riga resta, con gli ingressi grezzi e i flag. Il valore
            # convenzionale zero non e' una stima: la quota non si calcola e
            # non alimenta ne' l'attribuzione ne' il confronto (P6.6).
            res.cpu_share_source = "not-computed-tree-changed"
            res.cpu_time_share_raw = None
            res.share_anomaly = ""
            res.cpu_time_share = 0.0
            res.ollama_active_energy_j = 0.0
            res.cpu_time_share_valid = False
            notes.append(
                "engine_tree_changed=True (persi: "
                f"{res.tree_lost or '-'}; nati: {res.tree_born or '-'}): "
                "la quota non si calcola, cpu_time_share=0.0 e "
                "ollama_active_energy_j=0.0 con cpu_time_share_valid=False; "
                "d_ollama_cpu_s e d_busy_s restano ingressi grezzi, non una "
                "stima (la riga non entra nel confronto di concordanza)")
        else:
            res.cpu_time_share_raw = (
                round(share_raw, 6) if share_raw is not None else None
            )
            if not d_ollama_observed:
                res.cpu_share_source = "not-observable"
            elif cpu_direct and busy_direct:
                res.cpu_share_source = "direct-edge"
            else:
                res.cpu_share_source = "samples-fallback"
            # D5: valida solo se il denominatore esiste, il numeratore e'
            # osservabile e la quota non e' stata clampata da un rapporto
            # incoerente. Un denominatore oltre la capacita' teorica indica
            # letture non sincronizzate o una finestra incoerente: resta
            # dichiarato nei grezzi, ma non alimenta l'attribuzione.
            res.cpu_time_share_valid = bool(
                d_ollama_observed
                and share_raw is not None
                and d_ollama <= dt_cpu_busy + 1e-9
                and "d_busy>capacita'" not in anomalies
            )
            # D1: una riga non valida conserva il numero convenzionale ma non
            # alimenta l'attribuzione.
            res.ollama_active_energy_j = (
                round(res.active_energy_j * share, 6)
                if res.cpu_time_share_valid and res.active_valid else 0.0
            )
            for anomaly in anomalies:
                notes.append(
                    f"anomalia dello share ({anomaly}): d_ollama={d_ollama:.6f} s, "
                    f"d_busy={dt_cpu_busy:.6f} s, capacita'={capacity_s:.6f} s; "
                    "cpu_time_share resta limitato a [0,1]"
                )

        # D4: i due nomi descrivono lo stesso insieme, ma solo
        # ``engine_tree_changed`` (passato dal runner v4) invalida la quota.
        # Il percorso storico passa solo ``worker_exit_in_window``: qui non si
        # cambia il numero che ha sempre prodotto, ma lo si dichiara non
        # valido e lo si dice, invece di lasciar credere che sia integro.
        if worker_exit_in_window and not engine_tree_changed:
            res.cpu_time_share_valid = False
            notes.append(
                "worker_exit_in_window=True con engine_tree_changed=False: il "
                "chiamante non ha passato il flag v4; la quota e' stata "
                "calcolata come nel percorso storico e cpu_time_share_valid e' "
                "False (stima non integra, non usare nel confronto)")

        # ---- integrita' della finestra: processo sparito e quantizzazione --
        res.worker_exit_in_window = bool(worker_exit_in_window)
        if worker_exit_in_window:
            notes.append(
                "worker_exit_in_window=True: un processo dell'albero presente "
                "a t_start non era piu' leggibile a t_end; il suo tempo CPU "
                "non e' nel numeratore e la finestra non e' integra. D4: sotto "
                "la definizione congelata e' lo STESSO insieme di "
                "engine_tree_changed (nome storico vs nome del protocollo, non "
                "due prove indipendenti); l'invalidazione e' governata da "
                "engine_tree_changed, che il runner v4 passa esplicitamente")
        res.cpu_time_resolution_s = getattr(
            self.session, "cpu_time_resolution_s", None)
        if (res.cpu_time_resolution_s
                and (res.cpu_share_window_s or dt)
                < 30.0 * float(res.cpu_time_resolution_s)):
            notes.append(
                f"finestra {res.cpu_share_window_s or dt:.3f} s < 30 x "
                f"risoluzione osservata dei cpu_times "
                f"({float(res.cpu_time_resolution_s):.4f} s): il "
                "delta CPU puo' essere quantizzato"
            )

        # Diagnostica: valori usati per il calcolo dello share
        res.d_ollama_cpu_s = round(d_ollama, 6)
        res.d_busy_s = round(dt_cpu_busy, 6)
        # PID usati: preferisci quelli passati come parametro, altrimenti dai campioni
        if ollama_pids:
            res.ollama_pids_used = ",".join(str(p) for p in ollama_pids)
        else:
            pids_used = []
            for s in reversed(samples):
                if s.ollama_pids:
                    pids_used = list(s.ollama_pids)
                    break
            res.ollama_pids_used = ",".join(str(p) for p in pids_used) if pids_used else ""

        # Nota esplicita se share=0 (non quando la quota e' invalidata: in quel
        # caso la nota dell'invalidazione e' quella che spiega lo zero).
        if (share == 0.0 and res.n_samples_in_window > 0
                and not engine_tree_changed and d_ollama_observed):
            notes.append(
                f"cpu_time_share=0: d_ollama_cpu_s={d_ollama:.6f}, "
                f"d_busy_s={dt_cpu_busy:.6f}, n_samples={len(samples)}"
            )

        # ---------------------------------------------------------- GPU part
        # Il ramo pubblico non richiede il monitor privato: `_gpu` resta solo
        # per la compatibilita' delle fixture e del percorso legacy.
        gpu_mon = getattr(self.session, "_gpu", None)
        gpu_sampler = getattr(self.session, "gpu_sampler", None)
        gpu_samples = [s for s in samples if s.gpu_power_w is not None]
        counter_samples = [s for s in samples
                           if getattr(s, "gpu_energy_mj", None) is not None]
        # La sola presenza della proprieta' pubblica decide il ramo: anche
        # gpu_sampler=None e' un esito del contratto (device assente), non un
        # invito a ricadere nel ramo "not-applicable" o nel monitor privato.
        # I provider legacy che non espongono affatto la proprieta' conservano
        # il percorso precedente e la loro equivalenza numerica.
        if hasattr(self.session, "gpu_sampler"):
            self._profile_gpu_protocol(
                gpu_sampler, samples, t_start, t_end, excl, ollama_pids, res, notes
            )
        elif gpu_mon is not None and gpu_mon.available and len(gpu_samples) >= 2:
            res.gpu_available = True
            res.gpu_device_index = gpu_mon.index
            # Quale scheda, e perche': se il backend vede piu' di un device e la
            # selezione non e' dichiarata, il numero che segue e' l'energia della
            # scheda in posizione 0, non "la GPU". Sta nella nota perche' lo
            # schema di P5 e' congelato e non serve una colonna nuova: e' un
            # contesto della riga, come gli altri qui.
            nota_selezione = getattr(gpu_mon, "device_note", "")
            if nota_selezione:
                notes.append(nota_selezione)
            util_sum = 0.0
            util_n = 0
            for cur in gpu_samples[1:]:
                if cur.gpu_util_pct is not None:
                    util_sum += cur.gpu_util_pct
                    util_n += 1
            board_j = 0.0
            gpu_dt = 0.0
            gpu_backend = getattr(gpu_mon, "backend", "nvml")
            # Catena dichiarata: contatore cumulativo -> integrale della
            # potenza -> nessun numero. Il contatore si usa per DELTA fra i
            # bordi e solo senza sottofinestre escluse: un delta non sa
            # sottrarre l'energia del judge, e sottrarla con la potenza
            # mescolerebbe due percorsi nella stessa riga.
            counter_ok = bool(getattr(gpu_mon, "energy_counter", False)
                              and len(counter_samples) >= 2 and not excl)
            if counter_ok:
                first, last = counter_samples[0], counter_samples[-1]
                d_mj = float(last.gpu_energy_mj) - float(first.gpu_energy_mj)
                span = last.t - first.t
                # Controllo sul timestamp del device (solo AMD SMI lo espone):
                # se il device non ha aggiornato il contatore, due letture
                # uguali non sono un intervallo di energia.
                ts0 = getattr(first, "gpu_energy_ts_ns", None)
                ts1 = getattr(last, "gpu_energy_ts_ns", None)
                ts_moved = ts0 is None or ts1 is None or ts1 > ts0
                if gpu_backend == "amdsmi" and (ts0 is None or ts1 is None):
                    notes.append(
                        "contatore AMD SMI senza timestamp: controllo di "
                        "avanzamento non applicato")
                platform = getattr(gpu_mon, "platform_context", "")
                platform_txt = (f", platform={platform}"
                                if platform and platform != "unknown" else "")
                if not ts_moved:
                    counter_ok = False
                    notes.append(
                        f"timestamp del contatore {gpu_backend} fermo "
                        f"({ts0} ns): lettura non valida, si integra la potenza")
                elif d_mj < 0.0 or span <= 0.0:
                    # Nessun clamp a zero: un delta negativo e' un reset o un
                    # avvolgimento del contatore, non energia negativa. La
                    # finestra si copre con l'integrale e il metodo lo dichiara.
                    counter_ok = False
                    notes.append(
                        f"contatore {gpu_backend} non utilizzabile in questa "
                        f"finestra (delta {d_mj:.0f} mJ su {span:.6f} s): "
                        "reset o avvolgimento del contatore; si integra la "
                        "potenza, il delta non si clampa a zero")
                else:
                    board_j = d_mj / 1000.0
                    gpu_dt = span
                    method_txt = (f"{gpu_backend}-energy (delta {d_mj:.0f} mJ "
                                  f"over {span:.3f}s, counter since last reset"
                                  f"{platform_txt})")
                    if d_mj == 0.0:
                        notes.append(
                            f"contatore {gpu_backend} fermo con timestamp che "
                            "avanza: energia zero nella finestra, non una "
                            "lettura mancante")
            if not counter_ok:
                # integrazione trapezoidale del power draw + dt REALE coperto
                prev = gpu_samples[0]

                def _gpu_excl(a, b):
                    return any(not (b <= x or a >= y) for x, y in excl)
                for cur in gpu_samples[1:]:
                    seg_dt = cur.t - prev.t
                    if seg_dt > 0 and not (excl and _gpu_excl(prev.t, cur.t)):
                        board_j += ((prev.gpu_power_w + cur.gpu_power_w) / 2.0) * seg_dt
                        gpu_dt += seg_dt
                    prev = cur
                power_field = getattr(gpu_mon, "power_field", "")
                power_unit = getattr(gpu_mon, "power_unit", "")
                field_txt = (f", power={power_field} [{power_unit}]"
                             if power_field else "")
                method_txt = (f"{gpu_backend}-power-integral (integrated span "
                              f"{gpu_dt:.3f}s{field_txt})")
            idle_gpu_raw = getattr(self.session, "idle_gpu_power_w", None)
            gpu_mon = getattr(self.session, "_gpu", None)
            calib_id = getattr(self.session, "_gpu_idle_identity", None)
            cur_id = (self.session._gpu_identity()
                      if hasattr(self.session, "_gpu_identity") else None)
            # Validazione della baseline: la baseline e' utilizzabile
            # SOLTANTO se l'identita' hardware calibrata e quella corrente
            # sono presenti, verificabili e coincidenti, e la potenza idle e'
            # convertibile in float, finita e strettamente positiva. In ogni
            # caso non valido, ``idle_gpu_w`` e' forzato a 0.0 PRIMA della
            # sottrazione, cosi' ``active_gpu_j`` non sottrae una baseline
            # appartenente a un altro dispositivo o non valida.
            baseline_valid = False
            # Il token legacy "missing" non e' una provenance ammessa: il
            # default difensivo dichiara l'identita' non verificabile.
            provenance = "identity-unavailable"
            if (calib_id is not None and cur_id is not None
                    and calib_id == cur_id):
                try:
                    idle_w = float(idle_gpu_raw)
                    if (idle_w == idle_w
                            and idle_w != float("inf")
                            and idle_w != float("-inf")
                            and idle_w > 0.0):
                        baseline_valid = True
                        provenance = "calibrated"
                    else:
                        provenance = "invalid-baseline"
                except (TypeError, ValueError):
                    provenance = "invalid-baseline"
            elif calib_id is not None and cur_id is not None:
                provenance = "device-changed"
            elif calib_id is None:
                provenance = "identity-unavailable"
            else:
                provenance = "identity-unavailable"
            idle_gpu_w = float(idle_gpu_raw) if baseline_valid else 0.0
            res.gpu_idle_provenance = provenance
            # A2: NESSUNA moltiplicazione per lo share di utilizzo: la potenza
            # board riflette gia' il carico. Attribuzione whole-device:
            #     E_gpu_attr = board_j - P_idle_gpu * dt_gpu
            # Il segno resta osservabile; un valore negativo non viene
            # trasformato in uno zero plausibile.
            # con dt_gpu = intervallo reale coperto dall'integrale (coerenza).
            active_gpu_j = board_j - idle_gpu_w * gpu_dt
            util_share = (util_sum / util_n / 100.0) if util_n else 1.0
            res.gpu_board_energy_j = round(board_j, 6)
            res.gpu_utilization_share = round(util_share, 6)  # SOLO diagnostico
            res.gpu_energy_attributed_raw_j = round(active_gpu_j, 6)
            res.gpu_energy_attributed_j = round(active_gpu_j, 6)
            idle_txt = ("calibrated idle" if res.gpu_idle_provenance == "calibrated"
                        else "NO idle baseline "
                             f"({res.gpu_idle_provenance})")
            res.gpu_attribution_method = (
                f"{method_txt} minus {idle_txt} over the same span; "
                "boundary=whole-device; utilization kept as diagnostic field "
                "only (NOT a multiplier)"
            )
            notes.append(
                f"GPU '{gpu_mon.name}': board {board_j:.2f} J, attribuiti "
                f"{res.gpu_energy_attributed_j:.2f} J (whole-device, no double count)"
            )
            if active_gpu_j < 0.0:
                notes.append(
                    f"energia GPU attribuita grezza {active_gpu_j:+.3f} J < 0: "
                    "il valore firmato resta nel record"
                )
            if res.gpu_idle_provenance == "calibrated":
                pass  # baseline applicata, nessuna nota aggiuntiva
            elif res.gpu_idle_provenance == "device-changed":
                notes.append(
                    "baseline idle GPU non applicabile: il dispositivo "
                    "corrente non coincide con quello calibrato "
                    f"(calibrato={calib_id}, corrente={cur_id}). "
                    "Nessuna sottrazione della baseline: energia GPU = potenza "
                    "totale della scheda, sovrastima dichiarata.")
            elif res.gpu_idle_provenance == "identity-unavailable":
                notes.append(
                    "baseline idle GPU non applicabile: identita' hardware non "
                    "verificabile (calibrazione o dispositivo corrente). "
                    "Nessuna sottrazione della baseline: energia GPU = potenza "
                    "totale della scheda, sovrastima dichiarata.")
            else:  # invalid-baseline
                notes.append(
                    "baseline idle GPU non applicabile: potenza idle non "
                    "valida (non convertibile, non finita o non positiva). "
                    "Nessuna sottrazione della baseline: energia GPU = potenza "
                    "totale della scheda, sovrastima dichiarata.")
            # attribuzione per processo (opzionale, dichiarata)
            proc_fn = getattr(gpu_mon, "process_energy_j", None)
            if callable(proc_fn):
                try:
                    pj = proc_fn(t_start, t_end, ollama_pids)
                    if pj is not None:
                        res.gpu_process_energy_j = round(pj, 6)
                        notes.append(
                            "GPU: attribuzione per processo NVML disponibile "
                            "(frazione dagli ultimi 10 s di storia NVML, non "
                            "dalla finestra della riga: campo informativo)")
                    else:
                        # La ragione la conosce il monitor, non la riga: prima
                        # scriveva sempre "nvmlDeviceGetProcessUtilization non
                        # disponibile per i PID Ollama", che era falsa nel caso
                        # in cui la chiamata fosse riuscita e mancasse solo il
                        # bordo board-attivo della finestra.
                        why = getattr(gpu_mon, "process_energy_reason", None)
                        notes.append(
                            "GPU: gpu_process_energy_j = N/A (" + (
                                str(why) if why else
                                "ragione non dichiarata dal monitor") + ")")
                except Exception as exc:
                    notes.append(
                        "GPU process-level attribution unavailable (N/A): "
                        f"{type(exc).__name__}")
            else:
                notes.append(
                    "GPU process-level attribution non supportata dal monitor "
                    "attivo -> gpu_process_energy_j = N/A"
                )
        elif method in ("emi-counter", "pawnio-counter"):
            # A3: iGPU Intel/AMD integrata — il sensore 'CPU Package' INCLUDE
            # gia' la grafica: NON si aggiunge ALCUN termine a local_energy_j
            # e NON esiste piu' l'euristica IGPU_POWER_SHARE (deprecata).
            self._profile_igpu_in_package(method, t_start, t_end, excl, res, notes)
        else:
            res.gpu_attribution_method = "not-applicable"

        # ------------------------------------------------------- boundary
        # B2: le sottofinestre escluse sono gia' state rimosse alla fonte
        # (lettura esatta del contatore sugli intervalli tenuti, busy e
        # cpu-time Ollama sugli stessi intervalli). Nessuno scaling temporale.
        src_desc = {
            "emi-counter": (
                "Windows EMI package energy counter (cumulative pWh, documented "
                "IOCTL on the Intel energy channel device; window edges read "
                "from the 0.05 s cumulative-counter buffer; no integration, "
                "no elevated token required)"
            ),
            "pawnio-counter": (
                "Windows MSR package energy counter via PawnIO driver "
                "(MSR_PKG_ENERGY_STATUS 0x611 on Intel, 0xC001029B on AMD, "
                "cumulative, quantum read from the power-unit MSR; window "
                "edges read from the 0.05 s cumulative-counter buffer; "
                "declared fallback of emi-counter, same register, no "
                "integration)"
            ),
            "power-integration": (
                "LibreHardwareMonitor 'CPU Package' [W] sampled every 0.05 s, "
                "trapezoidal time integration (no Energy counter on this CPU) "
                "[metodo storico, fuori dall'implementazione dal 27/10/2026]"
            ),
            "librehardwaremonitor-energy": (
                "LibreHardwareMonitor package energy counter "
                "[metodo storico, fuori dall'implementazione dal 27/10/2026]"
            ),
            "librehardwaremonitor": (
                "LibreHardwareMonitor (no readable counters) "
                "[metodo storico, fuori dall'implementazione dal 27/10/2026]"
            ),
            "rapl": "RAPL package counter via /sys/class/powercap (Linux)",
            "energy-file": (
                "[DEV/TEST] user-provided joule counter file "
                "(any platform, selection override)"
            ),
            "unavailable": (
                "LOCAL CPU ENERGY MEASUREMENT UNAVAILABLE: needs the Windows "
                "EMI energy channel, the PawnIO MSR counter, or RAPL on Linux"
            ),
        }.get(method, method)
        if res.emi_edge_source == "direct-ioctl":
            win_txt = (
                "energy window read as the direct difference of the counter "
                "at the two measurement edges (dt "
                f"{res.dt_W_s:.3f} s from {res.edge_time_source}; edge spread "
                f"{float(res.edge_spread_s or 0.0):.3f} s); CPU-time window "
                f"{res.cpu_share_window_s:.3f} s from t_cpu_mid")
        else:
            win_txt = (
                f"window interpolation over {len(samples)} samples @ "
                f"{self.session.interval_s}s")
        res.measurement_boundary = (
            f"client-host system boundary; {win_txt}; CPU source: {src_desc}"
        )
        res.notes = notes
        return res

    # ------------------------------------------------------------------ util
    # ------------------------------------------------- bordi di misura (P5)
    @staticmethod
    def _edge_counter(edge: Optional[Dict[str, object]]) -> Optional[dict]:
        """Record del contatore package dentro un bordo, o None."""
        if not edge:
            return None
        cnt = edge.get("counter")
        return cnt if isinstance(cnt, dict) else None

    @classmethod
    def _edge_counter_delta(cls, edge_start: Optional[Dict[str, object]],
                            edge_end: Optional[Dict[str, object]]) -> Optional[float]:
        """Delta package grezzo ai bordi, inclusi reset e riporto."""
        cnt0 = cls._edge_counter(edge_start)
        cnt1 = cls._edge_counter(edge_end)
        if cnt0 is None or cnt1 is None:
            return None
        try:
            return float(cnt1["pkg_j"]) - float(cnt0["pkg_j"])
        except (KeyError, TypeError, ValueError):
            return None

    @classmethod
    def _edge_counter_ts(cls, edge: Optional[Dict[str, object]]) -> Optional[int]:
        """Timestamp 100 ns del record PKG al bordo (None se non EMI)."""
        cnt = cls._edge_counter(edge)
        if not cnt:
            return None
        ts = cnt.get("ts_100ns")
        try:
            return int(ts) if ts is not None else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _edge_raw_value(cls, edge: Optional[Dict[str, object]]
                        ) -> Optional[float]:
        """Valore grezzo del contatore al bordo nella sua unita' nativa.

        EMI espone pWh, il record MSR espone conteggi (``pkg_counts``): il
        chiamante prende anche l'unita' da ``_edge_raw_unit`` per non
        etichettare i conteggi come pWh.
        """
        cnt = cls._edge_counter(edge)
        if not cnt:
            return None
        raw = cnt.get("pkg_pwh")
        if raw is None:
            raw = cnt.get("pkg_counts")
        try:
            return float(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _edge_raw_unit(cls, edge: Optional[Dict[str, object]]) -> str:
        """Unita' del grezzo al bordo: ``pWh`` (EMI), ``counts`` (MSR)."""
        cnt = cls._edge_counter(edge)
        if not cnt:
            return ""
        if cnt.get("pkg_pwh") is not None:
            return "pWh"
        if cnt.get("pkg_counts") is not None:
            return "counts (32-bit MSR)"
        return ""

    @classmethod
    def _edge_dt_w(cls, edge_start: Optional[Dict[str, object]],
                   edge_end: Optional[Dict[str, object]]):
        """Tempo fra i due bordi e la base usata, dichiarata.

        Preferisce la differenza dei timestamp 100 ns del PKG (stessa base
        dell'energia: la finestra e' quella del contatore); se manca, usa la
        differenza dei tempi monotoni presi prima delle IOCTL. Ritorna
        ``(None, "python-window")`` quando nessuna delle due e' utilizzabile:
        il chiamante decide il fallback e non inventa un dt.
        """
        if not edge_start or not edge_end:
            return None, "python-window"
        ts0 = cls._edge_counter_ts(edge_start)
        ts1 = cls._edge_counter_ts(edge_end)
        if ts0 is not None and ts1 is not None and ts1 > ts0:
            return (ts1 - ts0) / 1e7, "emi-counter-ts"
        try:
            m0 = float(edge_start.get("t_counter_mono"))
            m1 = float(edge_end.get("t_counter_mono"))
        except (TypeError, ValueError):
            return None, "python-window"
        if m1 > m0:
            return m1 - m0, "python-monotonic"
        return None, "python-window"

    @classmethod
    def _edge_energy_j(cls, edge_start: Optional[Dict[str, object]],
                       edge_end: Optional[Dict[str, object]]) -> Optional[float]:
        """Differenza diretta del contatore package fra i due bordi [J].

        Nessuna interpolazione: e' il valore del contatore a fine finestra
        meno quello a inizio finestra. Ritorna None se un bordo non ha il
        contatore o se il valore non cresce (lettura non utilizzabile): il
        chiamante torna al buffer e lo dichiara.
        """
        cnt0 = cls._edge_counter(edge_start)
        cnt1 = cls._edge_counter(edge_end)
        if cnt0 is None or cnt1 is None:
            return None
        try:
            j0 = float(cnt0["pkg_j"])
            j1 = float(cnt1["pkg_j"])
        except (KeyError, TypeError, ValueError):
            return None
        if j1 < j0:
            return None
        return j1 - j0

    @staticmethod
    def probe_cpu_time_resolution(
        pid: Optional[int] = None,
        max_seconds: float = 1.0,
        spin_s: float = 0.001,
    ) -> Optional[float]:
        """Passo minimo non nullo di cpu_times per processo (tick osservato).

        GetProcessTimes dichiara 100 ns, ma il kernel aggiorna l'accumulatore
        per processo al tick: un delta chiesto su una finestra piu' corta del
        tick vale 0 o un suo multiplo. Questa sonda misura il passo OSSERVATO
        su un processo che consuma CPU (se stesso), non il valore nominale.
        Ritorna None se non osserva alcun passo positivo.
        """
        try:
            pr = psutil.Process(pid or psutil.Process().pid)

            def _sum_cpu() -> float:
                t = pr.cpu_times()
                return float(t.user + t.system)

            prev = _sum_cpu()
            best: Optional[float] = None
            deadline = time.perf_counter() + max_seconds
            while time.perf_counter() < deadline:
                stop = time.perf_counter() + spin_s
                while time.perf_counter() < stop:
                    pass
                cur = _sum_cpu()
                delta = cur - prev
                if delta > 0.0 and (best is None or delta < best):
                    best = delta
                prev = cur
            return best
        except (psutil.NoSuchProcess, psutil.AccessDenied,
                ValueError, OSError):
            return None

    @staticmethod
    def _ollama_cpu_delta(samples: List[SystemSample]) -> Optional[float]:
        valid = [s for s in samples if s.ollama_pids]
        if len(valid) < 2:
            return None
        first, last = valid[0], valid[-1]
        if not first.ollama_pids or not last.ollama_pids:
            return None
        # confronta solo se l'albero ha PID comparabili (stesso insieme base)
        d = last.ollama_cpu_seconds - first.ollama_cpu_seconds
        if d < 0:
            # processo worker sostituito tra i campioni: usa il max positivo
            run_max = 0.0
            prev_val = None
            for s in valid:
                if prev_val is not None:
                    run_max = max(run_max, s.ollama_cpu_seconds - prev_val)
                prev_val = s.ollama_cpu_seconds
            d = run_max
        return max(d, 0.0)

    @staticmethod
    def _read_ollama_cpu_times(pids: List[int]) -> float:
        """Legge cpu_times (user+system) di tutti i PID Ollama al momento corrente.

        Usato per letture esatte agli estremi [t_start, t_end] della finestra,
        non dai campioni a 0.25-0.5 s. Ritorna la somma di user+system per
        tutti i PID nell'albero (ricorsivo).
        """
        if not pids:
            return 0.0
        total = 0.0
        seen = set()
        stack = list(pids)
        while stack:
            pid = stack.pop()
            if pid in seen:
                continue
            seen.add(pid)
            try:
                pr = psutil.Process(pid)
                ct = pr.cpu_times()
                total += float(ct.user + ct.system)
                # Includi figli ricorsivi (runner del modello, worker)
                stack += [c.pid for c in pr.children(recursive=False)]
            except (psutil.NoSuchProcess, psutil.ZombieProcess, psutil.AccessDenied):
                continue
            except Exception:
                continue
        return total

    # ------------------------------------------------------------ convenience
    def measure_request(
        self,
        fn,
        *args,
        **kwargs,
    ):
        """Esegue ``fn`` dentro una finestra profilata. Ritorna (esito, risultato)."""
        t0 = time.monotonic()
        outcome = fn(*args, **kwargs)
        t1 = time.monotonic()
        result = self.profile_window(t0, t1)
        return outcome, result
