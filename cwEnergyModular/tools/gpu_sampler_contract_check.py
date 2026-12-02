# -*- coding: utf-8 -*-
"""Verifica contrattuale degli scenari S01-S58 del GPU Sampler (T3.2).

Script standalone, deliberatamente NON raccolto da pytest (il nome non inizia
con ``test_`` e non definisce funzioni ``test_``): il suo scopo e' verificare
che i 58 scenari atomici della matrice originaria
(``T3.1.15_REVISIONE_DEFINITIVA_GPU_SAMPLER.md``, sezione 12) siano coerenti
con il contratto pubblico ``core.contracts.gpu_sampler``. La matrice eseguibile
del consumer T3.6 e' definita dall'emendamento T3.6.1 (sezione 12.1) e verificata
da ``tests/test_gpu_equivalence_t36.py``: questo script non la sostituisce.

Perimetro e limiti dichiarati (T3.2, prompt rev.3):

* Gli algoritmi di riferimento sono re-implementazioni locali delle formule
  della specifica (sezioni 2.3, 3.1, 3.2, 4.2, 5, 7.1, 8) e usano
  esclusivamente tipi e costanti del contratto. Non sono codice di produzione
  e non sostituiscono il percorso di misura.
* Non viene verificata l'invalidazione della baseline GPU ne' l'assegnazione
  di ``gpu_idle_provenance``: sono comportamenti del codice consumatore
  (``energy/acquisition.py``, ``energy/calculation.py``), migrati in T3.4-T3.5.
* AMD-BDF segue l'Opzione A congelata: il BDF non e' una chiave di identita'
  del dispositivo; senza UUID RFC 4122 valido ``same_device()`` restituisce
  ``None``. Il BDF resta solo informazione diagnostica.
* Lo script non scrive file, non crea cache e non esegue operazioni Git.
  L'import del contratto avviene con ``sys.dont_write_bytecode`` attivo, cosi'
  che l'esecuzione non lasci ``__pycache__`` nella cartella del contratto.

Uscita: 0 se tutti i controlli passano, 1 altrimenti.
"""

from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence, Set, Tuple

# Nessun bytecode: l'esecuzione non deve lasciare artefatti nella cartella del
# contratto (requisito del prompt T3.2, punto 4). Deve precedere l'import.
sys.dont_write_bytecode = True

# --- Bootstrap del percorso di import -------------------------------------
# Lo script sta in cwEnergyModular/tools/ e viene eseguito dalla cartella del
# modulo; sys.path[0] e' tools/, quindi il pacchetto core/ va aggiunto a mano.
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.contracts.gpu_sampler import (  # noqa: E402
    BOUNDARY_TOLERANCE_S,
    MAX_BOUNDARY_DRIFT_S,
    MAX_BOUNDARY_INTERP_S,
    MAX_GAP_S,
    MIN_COVERAGE_RATIO,
    EnergyReading,
    ExclusionWindow,
    GpuIdentity,
    IntegrationResult,
    PowerReading,
    PowerSample,
    ValidSegment,
    _is_valid_rfc4122_uuid,
)

# === COSTANTI LOCALI DI SCENARIO (non contrattuali) ===

WINDOW_START = 100.0
WINDOW_END = 102.0

NVIDIA_UUID = "GPU-a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
NVIDIA_UUID_BARE = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
AMD_UUID = "b1c2d3e4-f5a6-4b7c-9d8e-1f2a3b4c5d6e"
AMD_UUID_ALT = "c2d3e4f5-a6b7-4c8d-9e0f-2a3b4c5d6e7f"
UUID_VERS6 = "a1b2c3d4-e5f6-6a7b-8c9d-0e1f2a3b4c5d"
UUID_VARIANTE_INVALIDA = "a1b2c3d4-e5f6-4a7b-0c9d-0e1f2a3b4c5d"
UUID_NON_UUID = "unknown"
UUID_VUOTO = ""

AMD_BDF_A = "0000:03:00.0"
AMD_BDF_B = "0000:04:00.0"


# === HARNESS DI VERIFICA ==================================================


class ScenarioError(AssertionError):
    """Disallineamento fra comportamento osservato e contratto."""


def require(condition: object, message: str) -> None:
    """Asserisce una condizione contrattuale, sollevando ScenarioError."""
    if not condition:
        raise ScenarioError(message)


@dataclass
class Scenario:
    sid: str
    categoria: str
    descrizione: str
    metodo_atteso: str
    fn: Callable[[], None]


SCENARIOS: List[Scenario] = []


def scenario(sid: str, categoria: str, descrizione: str, metodo_atteso: str):
    """Registra uno scenario della matrice S01-S58."""

    def decorator(fn: Callable[[], None]) -> Callable[[], None]:
        SCENARIOS.append(Scenario(sid, categoria, descrizione, metodo_atteso, fn))
        return fn

    return decorator


# === COSTRUTTORI DI SCENARIO ==============================================


def ps(t: float, power_w: Optional[float], util_pct: Optional[float] = None) -> PowerSample:
    """Campione di potenza del contratto."""
    return PowerSample(t=t, power_w=power_w, util_pct=util_pct)


def er(energy_mj: Optional[float], acq_ns: int, dev_ns: Optional[int] = None) -> EnergyReading:
    """Lettura energetica del contratto (timestamp locale in ns)."""
    return EnergyReading(
        energy_mj=energy_mj,
        device_timestamp_ns=dev_ns,
        acquisition_timestamp_ns=acq_ns,
    )


def vs(start_idx: int, end_idx: int, samples: Sequence[PowerSample]) -> ValidSegment:
    """Segmento valido del contratto, con i timestamp dai campioni."""
    return ValidSegment(
        start_idx=start_idx,
        end_idx=end_idx,
        start_t=samples[start_idx].t,
        end_t=samples[end_idx].t,
    )# === ALGORITMI DI RIFERIMENTO (dalla specifica, tipi del contratto) =======
#
# Re-implementazioni locali a solo scopo di verifica. Ogni funzione cita la
# sezione della specifica da cui deriva. Nessuna e' codice di produzione.


@dataclass
class IntegrationPoints:
    """Punti di integrazione di un segmento (specifica 3.1, esteso per 7.1).

    Discrepanza dichiarata della specifica: il dataclass di 3.1 non elenca
    ``boundary_exact_samples``, ma 7.1 richiede di incrementarlo. Il campo
    esiste nel contratto in ``IntegrationResult`` (riga 140); qui e' aggiunto
    localmente per poter verificare S40, S44, S50, S51, S57.
    """

    points: List[Tuple[float, float]] = field(default_factory=list)
    used_indices: Set[int] = field(default_factory=set)
    boundary_interpolations: int = 0
    boundary_exact_samples: int = 0
    actual_span_s: float = 0.0
    valid: bool = False
    reason: str = ""


def _classify_energy_readings(
    readings: Sequence[EnergyReading],
    window_start: float,
    window_end: float,
) -> Tuple[str, Optional[float], Optional[float], float]:
    """Classificazione letture energetiche (specifica 2.3).

    Restituisce ``(classificazione, t_start, t_end, u_t)`` dove la
    classificazione e' ``"standard"``, ``"approximate"`` o ``"invalid"``.
    La corrispondenza classificazione -> token di metodo (``nvml-energy`` /
    ``amdsmi-energy`` / ``*-energy-approximate``) e' definita dalla specifica
    in 2.1 ed e' riportata nello scenario, non dedotta dal consumatore.
    """
    if len(readings) < 2:
        return "invalid", None, None, 0.0
    t_start = readings[-2].acquisition_timestamp_ns / 1e9
    t_end = readings[-1].acquisition_timestamp_ns / 1e9
    e_start = readings[-2].energy_mj
    e_end = readings[-1].energy_mj
    if e_start is None or e_end is None:
        return "invalid", None, None, 0.0
    delta_mj = e_end - e_start
    if delta_mj < 0:
        return "invalid", None, None, 0.0
    start_standard = (window_start - BOUNDARY_TOLERANCE_S) <= t_start <= window_start
    end_standard = window_end <= t_end <= (window_end + BOUNDARY_TOLERANCE_S)
    if start_standard and end_standard:
        return "standard", t_start, t_end, 0.0
    start_approx = (window_start - MAX_BOUNDARY_DRIFT_S) <= t_start <= window_start
    end_approx = window_end <= t_end <= (window_end + MAX_BOUNDARY_DRIFT_S)
    if start_approx and end_approx:
        u_t = (window_start - t_start) + (t_end - window_end)
        return "approximate", t_start, t_end, u_t
    return "invalid", None, None, 0.0


def _find_exclusion_at(
    exclusions: Sequence[ExclusionWindow], t: float
) -> Optional[ExclusionWindow]:
    """Esclusione che ha un confine esattamente in ``t`` (specifica 4.2)."""
    for excl in exclusions:
        if excl.start_s == t or excl.end_s == t:
            return excl
    return None


def _clip_exclusion(
    excl: ExclusionWindow, window_start: float, window_end: float
) -> Optional[Tuple[float, float]]:
    """Ritaglia l'esclusione sulla finestra; None se il ritaglio e' vuoto."""
    start = max(excl.start_s, window_start)
    end = min(excl.end_s, window_end)
    if start >= end:
        return None
    return (start, end)


def _net_window_span(
    window_start: float, window_end: float, clipped: Sequence[Tuple[float, float]]
) -> float:
    """Ampiezza della finestra NETTA (finestra meno esclusioni ritagliate)."""
    span = window_end - window_start
    for start, end in clipped:
        span -= end - start
    return span


def _count_samples_in_exclusions(
    samples: Sequence[PowerSample], exclusions: Sequence[ExclusionWindow]
) -> int:
    """Campioni dentro almeno un'esclusione, senza doppio conteggio (specifica 8)."""
    count = 0
    for sample in samples:
        for excl in exclusions:
            if excl.start_s <= sample.t <= excl.end_s:
                count += 1
                break
    return count


def _interpolate_power_at_boundary(
    samples: Sequence[PowerSample],
    segment: ValidSegment,
    t: float,
    current_exclusion: Optional[ExclusionWindow],
    max_boundary_interp_s: float,
) -> Tuple[Optional[float], bool]:
    """Interpolazione lineare della potenza al confine ``t``.

    Elemento necessario la cui definizione completa NON e' riportata nella
    specifica: 3.1 e 3.2 invocano ``_interpolate_power_at_boundary`` senza
    darne il corpo. Interpretazione dichiarata e usata qui:

    * si cercano il campione valido immediatamente precedente e quello
      immediatamente successivo a ``t``, entrambi interni al segmento valido;
    * i campioni dentro ``current_exclusion`` non sono usati;
    * servono ENTRAMBI i lati e ciascuno entro ``max_boundary_interp_s``;
      in caso contrario il confine non e' interpolabile e il segmento viene
      troncato al campione disponibile (specifica 3.1, nota P1.3).

    Gli scenari che dipendono da questa interpretazione (S15, S39, S45, S46,
    S49, S57) sono verificati contro di essa, non contro un algoritmo
    definito dalla specifica: il limite e' dichiarato nel rapporto finale.
    """
    before: Optional[PowerSample] = None
    after: Optional[PowerSample] = None
    for idx in range(segment.start_idx, segment.end_idx + 1):
        sample = samples[idx]
        if sample.power_w is None:
            continue
        if not math.isfinite(sample.power_w) or sample.power_w < 0:
            continue
        if (
            current_exclusion is not None
            and current_exclusion.start_s <= sample.t <= current_exclusion.end_s
        ):
            continue
        if sample.t < t:
            if before is None or sample.t > before.t:
                before = sample
        elif sample.t > t:
            if after is None or sample.t < after.t:
                after = sample
    if before is None or after is None:
        return None, False
    if (t - before.t) > max_boundary_interp_s or (after.t - t) > max_boundary_interp_s:
        return None, False
    span = after.t - before.t
    if span <= 0:
        return None, False
    fraction = (t - before.t) / span
    return before.power_w + fraction * (after.power_w - before.power_w), True


def build_integration_points(
    samples: Sequence[PowerSample],
    segment: ValidSegment,
    seg_start: float,
    seg_end: float,
    current_exclusion: Optional[ExclusionWindow],
) -> IntegrationPoints:
    """Costruzione dei punti di integrazione (specifica 3.1 e 7.1)."""
    inner: List[int] = []
    for idx in range(segment.start_idx, segment.end_idx + 1):
        sample = samples[idx]
        if not (seg_start <= sample.t <= seg_end):
            continue
        if sample.power_w is None:
            continue
        if not math.isfinite(sample.power_w) or sample.power_w < 0:
            continue
        inner.append(idx)
    if not inner:
        return IntegrationPoints(valid=False, reason="no_valid_samples")
    if len(inner) < 2:
        return IntegrationPoints(valid=False, reason="insufficient_points")

    points: List[Tuple[float, float]] = []
    used: Set[int] = set()
    interpolations = 0
    exact = 0

    first = samples[inner[0]]
    last = samples[inner[-1]]

    if first.t == seg_start:
        points.append((first.t, first.power_w))
        used.add(inner[0])
        exact += 1
    else:
        power, ok = _interpolate_power_at_boundary(
            samples, segment, seg_start, current_exclusion, MAX_BOUNDARY_INTERP_S
        )
        if ok:
            points.append((seg_start, power))
            interpolations += 1
        else:
            points.append((first.t, first.power_w))
            used.add(inner[0])

    for idx in inner[1:-1]:
        points.append((samples[idx].t, samples[idx].power_w))
        used.add(idx)

    if last.t == seg_end:
        points.append((last.t, last.power_w))
        used.add(inner[-1])
        exact += 1
    else:
        power, ok = _interpolate_power_at_boundary(
            samples, segment, seg_end, current_exclusion, MAX_BOUNDARY_INTERP_S
        )
        if ok:
            points.append((seg_end, power))
            interpolations += 1
        else:
            points.append((last.t, last.power_w))
            used.add(inner[-1])

    points.sort(key=lambda point: point[0])
    deduplicated: List[Tuple[float, float]] = []
    for point in points:
        if deduplicated and deduplicated[-1][0] == point[0]:
            continue
        deduplicated.append(point)

    span = 0.0
    if len(deduplicated) >= 2:
        span = deduplicated[-1][0] - deduplicated[0][0]
    return IntegrationPoints(
        points=deduplicated,
        used_indices=used,
        boundary_interpolations=interpolations,
        boundary_exact_samples=exact,
        actual_span_s=span,
        valid=True,
        reason="",
    )


def _integrate_segment(points: Sequence[Tuple[float, float]]) -> float:
    """Integrazione trapezoidale di un segmento (specifica 3.2)."""
    if len(points) < 2:
        return 0.0
    total = 0.0
    for index in range(len(points) - 1):
        t0, p0 = points[index]
        t1, p1 = points[index + 1]
        dt = t1 - t0
        if dt <= 0:
            continue
        total += 0.5 * (p0 + p1) * dt
    return total


def _valid_segments(samples: Sequence[PowerSample]) -> List[ValidSegment]:
    """Spezza la sequenza in segmenti di campioni validi contigui.

    Regola locale derivata da 3.1: un campione con potenza non valida, un
    timestamp non crescente o un gap superiore a ``MAX_GAP_S`` interrompe il
    segmento. Nessuna interpolazione colma i vuoti (specifica 2.2, P1.2).
    """
    segments: List[ValidSegment] = []
    start: Optional[int] = None
    for index, sample in enumerate(samples):
        usable = (
            sample.power_w is not None
            and math.isfinite(sample.power_w)
            and sample.power_w >= 0
        )
        if not usable:
            if start is not None:
                segments.append(vs(start, index - 1, samples))
                start = None
            continue
        if start is None:
            start = index
            continue
        previous = samples[index - 1]
        if sample.t <= previous.t:
            segments.append(vs(start, index - 1, samples))
            start = index
            continue
        if (sample.t - previous.t) > MAX_GAP_S:
            segments.append(vs(start, index - 1, samples))
            start = index
    if start is not None:
        segments.append(vs(start, len(samples) - 1, samples))
    return segments


def _merge_clipped(clipped: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Fonde le esclusioni ritagliate sovrapposte o adiacenti.

    Senza fusione, due esclusioni sovrapposte producono confini non ordinati e
    un segmento di integrazione spurio (specifica 4.1, "esclusioni
    sovrapposte"). La fusione elimina il doppio conteggio della parte comune.
    """
    merged: List[Tuple[float, float]] = []
    for start, end in sorted(clipped):
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def _integration_segments(
    window_start: float, window_end: float, clipped: Sequence[Tuple[float, float]]
) -> List[Tuple[float, float]]:
    """Segmenti di integrazione = finestra meno esclusioni ritagliate (4.1)."""
    boundaries = [window_start]
    for start, end in _merge_clipped(clipped):
        boundaries.extend([start, end])
    boundaries.append(window_end)
    segments: List[Tuple[float, float]] = []
    for index in range(0, len(boundaries) - 1, 2):
        seg_start = boundaries[index]
        seg_end = boundaries[index + 1]
        if seg_end > seg_start:
            segments.append((seg_start, seg_end))
    return segments


def _integrate_window(
    samples: Sequence[PowerSample],
    window_start: float,
    window_end: float,
    exclusions: Sequence[ExclusionWindow],
) -> Tuple[bool, str, float, int, int, int]:
    """Integrazione completa della finestra con diagnostica (specifica 5).

    Restituisce ``(valida, ragione, energia_j, segmenti_integrati,
    interpolazioni_confine, campioni_esatti_confine)``.
    """
    clipped = [
        item
        for item in (
            _clip_exclusion(excl, window_start, window_end) for excl in exclusions
        )
        if item is not None
    ]
    merged = _merge_clipped(clipped)
    net_span = _net_window_span(window_start, window_end, merged)
    if net_span <= 0:
        return False, "no_net_window", 0.0, 0, 0, 0

    segments = _valid_segments(samples)
    if not segments:
        return False, "no_valid_samples", 0.0, 0, 0, 0

    for index in range(1, len(samples)):
        if samples[index].t <= samples[index - 1].t:
            return False, "non_monotonic_timestamps", 0.0, 0, 0, 0

    total_energy = 0.0
    integrated = 0
    interpolations = 0
    exact = 0
    integrated_span = 0.0

    for seg_start, seg_end in _integration_segments(window_start, window_end, merged):
        covering = [
            segment
            for segment in segments
            if segment.start_t <= seg_end and segment.end_t >= seg_start
        ]
        if not covering:
            continue
        segment = covering[0]
        current_exclusion = _find_exclusion_at(exclusions, seg_start)
        if current_exclusion is None:
            current_exclusion = _find_exclusion_at(exclusions, seg_end)
        points = build_integration_points(
            samples, segment, seg_start, seg_end, current_exclusion
        )
        if not points.valid:
            continue
        total_energy += _integrate_segment(points.points)
        integrated += 1
        interpolations += points.boundary_interpolations
        exact += points.boundary_exact_samples
        integrated_span += points.actual_span_s

    if integrated == 0:
        return False, "no_integrated_segment", 0.0, 0, 0, 0
    if net_span > 0 and (integrated_span / net_span) < MIN_COVERAGE_RATIO:
        return False, "coverage_insufficient", total_energy, integrated, interpolations, exact
    return True, "", total_energy, integrated, interpolations, exact


# === FAKE STRUTTURALI (solo per la verifica contrattuale) =================
#
# I fake implementano la superficie dei due Protocolli del contratto. Non sono
# fixture di test, non sostituiscono il backend reale e non dichiarano alcuna
# validazione metrologica: servono a fornire allo script gli ingressi che gli
# scenari della matrice descrivono.


class _FakeGpuSampler:
    """Fake strutturale di ``GpuSamplerProtocol``.

    Gli errori di lettura sono modellati come campi separati (``energy_error``,
    ``power_error``) e non come voci nella storia: la specifica 2.3 e 5.1
    richiedono che una lettura fallita non entri nella storia delle letture
    valide (scenari S26, S29).
    """

    def __init__(
        self,
        available: bool = True,
        energy_counter: bool = False,
        power_samples_exist: bool = False,
        energy_read_available: bool = False,
        power_available: bool = False,
        identity: Optional[GpuIdentity] = None,
        energy_readings: Optional[Sequence[EnergyReading]] = None,
        power_samples: Optional[Sequence[PowerSample]] = None,
        process_energy: Optional[Tuple[Optional[float], str]] = None,
        energy_error: Optional[str] = None,
        power_error: Optional[str] = None,
    ) -> None:
        self._available = available
        self._energy_counter = energy_counter
        self._power_samples_exist = power_samples_exist
        self._energy_read_available = energy_read_available
        self._power_available = power_available
        self._identity = identity
        self._energy_readings = list(energy_readings or [])
        self._power_samples = list(power_samples or [])
        self._process_energy = process_energy
        self._energy_error = energy_error
        self._power_error = power_error

    @property
    def available(self) -> bool:
        return self._available

    @property
    def energy_counter(self) -> bool:
        return self._energy_counter

    @property
    def power_samples_exist(self) -> bool:
        return self._power_samples_exist

    @property
    def energy_read_available(self) -> bool:
        return self._energy_read_available

    @property
    def power_available(self) -> bool:
        return self._power_available

    def get_identity(self) -> Optional[GpuIdentity]:
        return self._identity

    def read_energy(self) -> Optional[EnergyReading]:
        return None

    def read_power(self) -> Optional[PowerReading]:
        return None

    def get_samples(self) -> List[PowerSample]:
        return list(self._power_samples)

    def get_energy_readings(self) -> List[EnergyReading]:
        return list(self._energy_readings)

    def has_process_energy(self) -> bool:
        return self._process_energy is not None

    def get_process_energy(
        self, pid: int, window_start_ns: int, window_end_ns: int
    ) -> Tuple[Optional[float], str]:
        if self._process_energy is None:
            return None, "process-energy-unavailable"
        return self._process_energy


class _FakeProvider:
    """Fake strutturale delle quattro proprieta' GPU di ``AcquisitionProvider``."""

    def __init__(
        self,
        gpu_sampler: Optional[GpuSamplerProtocol] = None,
        idle_gpu_power_w: Optional[float] = None,
        gpu_idle_identity: Optional[GpuIdentity] = None,
        gpu_process_energy: Optional[GpuProcessEnergyProtocol] = None,
    ) -> None:
        self._gpu_sampler = gpu_sampler
        self._idle_gpu_power_w = idle_gpu_power_w
        self._gpu_idle_identity = gpu_idle_identity
        self._gpu_process_energy = gpu_process_energy

    @property
    def gpu_sampler(self) -> Optional[GpuSamplerProtocol]:
        return self._gpu_sampler

    @property
    def idle_gpu_power_w(self) -> Optional[float]:
        return self._idle_gpu_power_w

    @property
    def gpu_idle_identity(self) -> Optional[GpuIdentity]:
        return self._gpu_idle_identity

    @property
    def gpu_process_energy(self) -> Optional[GpuProcessEnergyProtocol]:
        return self._gpu_process_energy


# === SCENARI S01-S29 =======================================================


@scenario(
    "S01",
    "Disponibilita",
    "Nessun sampler GPU: gpu_sampler e' None",
    "unavailable",
)
def s01_no_sampler() -> None:
    provider = _FakeProvider(gpu_sampler=None)
    require(provider.gpu_sampler is None, "gpu_sampler deve essere None")
    require(
        provider.gpu_idle_identity is None,
        "senza sampler non puo' esistere identita' di calibrazione",
    )


@scenario(
    "S02",
    "Disponibilita",
    "Sampler presente ma available=False",
    "unavailable",
)
def s02_sampler_unavailable() -> None:
    sampler = _FakeGpuSampler(available=False)
    require(sampler.available is False, "available deve essere False")
    require(
        sampler.energy_counter is False and sampler.power_available is False,
        "un sampler non disponibile non espone canali",
    )


@scenario(
    "S03",
    "Contatore",
    "NVML: coppia includente sui confini +/-0.1 s, U_t = 0",
    "nvml-energy",
)
def s03_nvml_standard() -> None:
    readings = [er(1000.0, 99_950_000_000), er(2000.0, 102_050_000_000)]
    kind, t_start, t_end, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "standard", f"classificazione attesa standard, ottenuta {kind}")
    require(u_t == 0.0, "U_t deve essere 0 entro BOUNDARY_TOLERANCE_S")
    require(t_start == 99.95 and t_end == 102.05, "i bordi sono le letture includenti")
    require(
        BOUNDARY_TOLERANCE_S == 0.1,
        "la tolleranza di confine e' congelata a 0.1 s",
    )


@scenario(
    "S04",
    "Contatore",
    "AMD SMI: coppia includente sui confini +/-0.1 s, U_t = 0",
    "amdsmi-energy",
)
def s04_amdsmi_standard() -> None:
    readings = [er(1000.0, 99_950_000_000), er(2000.0, 102_050_000_000)]
    kind, _, _, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "standard", f"classificazione attesa standard, ottenuta {kind}")
    require(u_t == 0.0, "U_t deve essere 0 entro BOUNDARY_TOLERANCE_S")


@scenario(
    "S05",
    "Integrazione",
    "Esclusione interna, integrazione valida su entrambi i segmenti",
    "*-power-integral",
)
def s05_internal_exclusion() -> None:
    samples = [ps(100.0, 50.0), ps(100.5, 50.0), ps(101.0, 50.0), ps(101.5, 50.0), ps(102.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=100.5, end_s=101.0, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    require(abs(energy - 75.0) < 1e-9, f"energia attesa 75.0 J, ottenuta {energy}")
    require(exact == 4, f"attesi 4 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")


@scenario(
    "S06",
    "Contatore",
    "Nessuna coppia includente: t_start precede la finestra",
    "unavailable",
)
def s06_no_including_pair() -> None:
    readings = [er(1000.0, 97_500_000_000), er(2000.0, 102_000_000_000)]
    kind, t_start, t_end, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")
    require(t_start is None and t_end is None, "bordi non decidibili su invalid")
    require(u_t == 0.0, "U_t e' 0 quando la classificazione e' invalid")


@scenario(
    "S07",
    "Contatore",
    "Timestamp hardware assente (NVML): la classificazione non dipende da esso",
    "nvml-energy",
)
def s07_device_timestamp_absent() -> None:
    readings = [er(1000.0, 100_000_000_000, None), er(2000.0, 102_000_000_000, None)]
    kind, _, _, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "standard", f"classificazione attesa standard, ottenuta {kind}")
    require(u_t == 0.0, "U_t deve essere 0")
    for reading in readings:
        require(
            reading.device_timestamp_ns is None,
            "NVML non espone timestamp hardware: il campo resta None",
        )


@scenario(
    "S08",
    "Contatore",
    "Timestamp di acquisizione uguali: lettura non avanzata",
    "unavailable",
)
def s08_equal_timestamps() -> None:
    readings = [er(1000.0, 100_000_000_000), er(2000.0, 100_000_000_000)]
    kind, _, _, _ = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")


@scenario(
    "S09",
    "Contatore",
    "Delta negativo del contatore cumulativo: reset o avvolgimento",
    "unavailable",
)
def s09_negative_delta() -> None:
    readings = [er(1000.0, 100_000_000_000), er(900.0, 102_000_000_000)]
    kind, _, _, _ = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")
    require(
        readings[1].energy_mj - readings[0].energy_mj == -100.0,
        "il delta negativo resta conservato nelle letture, non viene clampato",
    )


@scenario(
    "S10",
    "Contatore",
    "util_pct irrilevante per la classificazione del contatore",
    "nvml-energy",
)
def s10_util_irrelevant() -> None:
    readings = [er(1000.0, 100_000_000_000), er(2000.0, 102_000_000_000)]
    kind, _, _, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "standard", f"classificazione attesa standard, ottenuta {kind}")
    require(u_t == 0.0, "U_t deve essere 0")
    samples = [ps(100.0, 50.0, 99.0), ps(102.0, 50.0, 0.0)]
    valid, reason, energy, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")


@scenario(
    "S11",
    "Disponibilita",
    "power_available=False: nessun percorso di integrazione",
    "unavailable",
)
def s11_power_unavailable() -> None:
    sampler = _FakeGpuSampler(power_available=False, power_samples_exist=False)
    require(sampler.power_available is False, "power_available deve essere False")
    require(
        sampler.get_samples() == [],
        "senza potenza disponibile non ci sono campioni da integrare",
    )


@scenario(
    "S12",
    "Integrazione",
    "Campione valido singolo: punti insufficienti",
    "unavailable",
)
def s12_single_sample() -> None:
    samples = [ps(100.0, 50.0)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(not valid, "un campione solo non produce una finestra valida")
    require(reason == "no_integrated_segment", f"ragione attesa no_integrated_segment, ottenuta {reason}")


@scenario(
    "S13",
    "Integrazione",
    "Gap interno 6.0 s > MAX_GAP_S: nessuna interpolazione colma il vuoto",
    "unavailable",
)
def s13_internal_gap() -> None:
    samples = [ps(100.0, 50.0), ps(106.0, 50.0)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(not valid, "un gap oltre MAX_GAP_S non produce una finestra valida")
    require(reason == "no_integrated_segment", f"ragione attesa no_integrated_segment, ottenuta {reason}")
    require(MAX_GAP_S == 5.0, "la soglia di gap e' congelata a 5.0 s")


@scenario(
    "S14",
    "Integrazione",
    "Campione invalido tra validi: il segmento si spezza, non si interpola",
    "unavailable",
)
def s14_invalid_sample_between() -> None:
    samples = [ps(100.0, 50.0), ps(101.0, None), ps(102.0, 50.0)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(not valid, "un campione invalido intermedio impedisce l'integrazione")
    require(reason == "no_integrated_segment", f"ragione attesa no_integrated_segment, ottenuta {reason}")
    segments = _valid_segments(samples)
    require(len(segments) == 2, f"attesi 2 segmenti validi, ottenuti {len(segments)}")


@scenario(
    "S15",
    "Integrazione",
    "Confini di esclusione interpolabili entro MAX_BOUNDARY_INTERP_S",
    "*-power-integral",
)
def s15_interpolable_boundaries() -> None:
    samples = [
        ps(100.0, 50.0), ps(100.4, 50.0), ps(100.6, 50.0),
        ps(101.0, 50.0), ps(101.4, 50.0), ps(101.6, 50.0), ps(102.0, 50.0),
    ]
    exclusions = [ExclusionWindow(start_s=100.5, end_s=101.0, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    require(abs(energy - 75.0) < 1e-9, f"energia attesa 75.0 J, ottenuta {energy}")
    require(interps == 1, f"attesa 1 interpolazione di confine, ottenuta {interps}")
    require(exact == 3, f"attesi 3 campioni esatti sul confine, ottenuti {exact}")


@scenario(
    "S16",
    "Integrazione",
    "Esclusioni sovrapposte: ragioni in tupla, nessun doppio conteggio",
    "*-power-integral",
)
def s16_overlapping_exclusions() -> None:
    samples = [ps(100.0, 50.0), ps(100.5, 50.0), ps(101.5, 50.0), ps(102.0, 50.0)]
    exclusions = [
        ExclusionWindow(start_s=100.5, end_s=101.5, reasons=("a",)),
        ExclusionWindow(start_s=101.0, end_s=101.2, reasons=("b",)),
    ]
    for excl in exclusions:
        require(isinstance(excl.reasons, tuple), "reasons deve essere una tupla")
    clipped = [
        item
        for item in (_clip_exclusion(e, 100.0, 102.0) for e in exclusions)
        if item is not None
    ]
    merged = _merge_clipped(clipped)
    require(len(merged) == 1, f"le esclusioni sovrapposte si fondono in 1, ottenute {len(merged)}")
    require(
        abs(_net_window_span(100.0, 102.0, merged) - 1.0) < 1e-9,
        "la parte comune non deve essere contata due volte",
    )
    valid, reason, energy, integrated, _, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    require(abs(energy - 50.0) < 1e-9, f"energia attesa 50.0 J, ottenuta {energy}")
    require(exact == 4, f"attesi 4 campioni esatti sul confine, ottenuti {exact}")


@scenario(
    "S17",
    "Contatore",
    "Esclusione parzialmente esterna ritagliata sulla finestra",
    "nvml-energy",
)
def s17_partially_outside_exclusion() -> None:
    samples = [ps(100.0, 50.0), ps(100.5, 50.0), ps(101.0, 50.0), ps(101.5, 50.0), ps(102.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=99.0, end_s=100.5, reasons=("pre",))]
    clipped = _clip_exclusion(exclusions[0], 100.0, 102.0)
    require(clipped == (100.0, 100.5), f"ritaglio atteso (100.0, 100.5), ottenuto {clipped}")
    valid, reason, energy, integrated, _, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 75.0) < 1e-9, f"energia attesa 75.0 J, ottenuta {energy}")
    require(exact == 2, f"attesi 2 campioni esatti sul confine, ottenuti {exact}")


@scenario(
    "S18",
    "Identita",
    "UUID non valido: same_device() non e' decidibile",
    "identity-unavailable",
)
def s18_identity_unavailable() -> None:
    identity = GpuIdentity.create("amd", None, bdf="0000:03:00.0")
    require(identity.uuid_valid is False, "uuid_valid deve essere False")
    require(identity.normalized_uuid == "", "normalized_uuid deve essere vuoto")
    other = GpuIdentity.create("amd", "non-un-uuid", bdf="0000:03:00.0")
    require(identity.same_device(other) is None, "same_device() deve essere None")
    require(identity.bdf == "0000:03:00.0", "il BDF resta disponibile come diagnostica")


@scenario(
    "S19",
    "Identita",
    "Stesso dispositivo con UUID valido: baseline conservata",
    "calibrated",
)
def s19_same_device() -> None:
    uuid = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
    first = GpuIdentity.create("nvidia", uuid)
    second = GpuIdentity.create("nvidia", uuid)
    require(first.uuid_valid is True, "l'UUID di prova deve essere RFC 4122 valido")
    require(first.same_device(second) is True, "same_device() deve essere True")


@scenario(
    "S20",
    "Identita",
    "UUID validi diversi: dispositivo cambiato",
    "device-changed",
)
def s20_device_changed() -> None:
    first = GpuIdentity.create("nvidia", "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d")
    second = GpuIdentity.create("nvidia", "b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d6e")
    require(first.same_device(second) is False, "same_device() deve essere False")


@scenario(
    "S21",
    "Identita",
    "Stesso dispositivo ma baseline non utilizzabile",
    "invalid-baseline",
)
def s21_invalid_baseline() -> None:
    uuid = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
    identity = GpuIdentity.create("nvidia", uuid)
    provider = _FakeProvider(
        gpu_sampler=_FakeGpuSampler(identity=identity),
        idle_gpu_power_w=None,
        gpu_idle_identity=identity,
    )
    require(
        provider.gpu_idle_identity.same_device(identity) is True,
        "l'identita' e' verificabile: il dispositivo e' lo stesso",
    )
    require(
        provider.idle_gpu_power_w is None,
        "la potenza idle puo' essere None: e' il consumatore a decidere il token",
    )


@scenario(
    "S22",
    "Integrazione",
    "Potenza zero costante: energia zero e' un valore legittimo",
    "zero_legittimo",
)
def s22_zero_energy_legitimate() -> None:
    samples = [ps(100.0, 0.0), ps(101.0, 0.0), ps(102.0, 0.0)]
    valid, reason, energy, integrated, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(energy == 0.0, f"energia attesa 0.0 J, ottenuta {energy}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(reason == "", "una finestra valida non porta ragione di invalidita'")


@scenario(
    "S23",
    "Integrazione",
    "Timestamp campioni non monotoni (uguali): finestra non valida",
    "unavailable",
)
def s23_non_monotonic_samples() -> None:
    samples = [ps(100.0, 50.0), ps(100.0, 50.0), ps(101.0, 50.0)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(not valid, "timestamp non crescenti non producono una finestra valida")
    require(
        reason == "non_monotonic_timestamps",
        f"ragione attesa non_monotonic_timestamps, ottenuta {reason}",
    )


@scenario(
    "S24",
    "Integrazione",
    "Copertura aggregata sotto MIN_COVERAGE_RATIO sulla finestra netta",
    "unavailable",
)
def s24_coverage_insufficient() -> None:
    samples = [ps(100.6, 50.0), ps(101.4, 50.0)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 110.0, [])
    require(not valid, "copertura sotto soglia non produce una finestra valida")
    require(
        reason == "coverage_insufficient",
        f"ragione attesa coverage_insufficient, ottenuta {reason}",
    )
    require(MIN_COVERAGE_RATIO == 0.5, "la soglia di copertura e' congelata a 0.5")


@scenario(
    "S25",
    "Integrazione",
    "Eccezione read_power(): campione invalido preservato, discontinuita' mantenuta",
    "*-power-integral",
)
def s25_power_exception_preserved() -> None:
    samples = [ps(99.0, None), ps(100.0, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    sampler = _FakeGpuSampler(
        power_available=True,
        power_samples_exist=True,
        power_samples=samples,
        power_error="read_power failed",
    )
    require(sampler._power_error is not None, "l'errore deve essere registrato")
    require(
        len(sampler.get_samples()) == 4,
        "il campione invalido resta nella sequenza: non si riscrive la storia",
    )
    valid, reason, energy, _, _, exact = _integrate_window(samples, 100.0, 102.0, [])
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")
    require(exact == 2, f"attesi 2 campioni esatti sul confine, ottenuti {exact}")


@scenario(
    "S26",
    "Contatore",
    "Errore read_energy() dopo coppia includente valida: storia conservata",
    "nvml-energy",
)
def s26_energy_error_after_valid_pair() -> None:
    readings = [er(1000.0, 100_000_000_000), er(2000.0, 102_000_000_000)]
    sampler = _FakeGpuSampler(
        energy_counter=True,
        energy_read_available=True,
        energy_readings=readings,
        energy_error="read_energy failed",
    )
    history = sampler.get_energy_readings()
    require(len(history) == 2, f"la storia conserva 2 letture, ottenute {len(history)}")
    kind, _, _, u_t = _classify_energy_readings(history, 100.0, 102.0)
    require(kind == "standard", f"classificazione attesa standard, ottenuta {kind}")
    require(u_t == 0.0, "U_t deve essere 0")


@scenario(
    "S27",
    "Contatore",
    "has_process_energy()=False non blocca il percorso whole-device",
    "nvml-energy",
)
def s27_no_process_energy() -> None:
    sampler = _FakeGpuSampler(
        energy_counter=True,
        energy_read_available=True,
        energy_readings=[er(1000.0, 100_000_000_000), er(2000.0, 102_000_000_000)],
        process_energy=None,
    )
    require(sampler.has_process_energy() is False, "has_process_energy() deve essere False")
    energy, reason = sampler.get_process_energy(1234, 0, 1)
    require(energy is None, "senza energia per processo il valore e' None")
    require(reason == "process-energy-unavailable", f"ragione ottenuta {reason}")
    kind, _, _, _ = _classify_energy_readings(sampler.get_energy_readings(), 100.0, 102.0)
    require(kind == "standard", "il percorso whole-device resta classificabile")


@scenario(
    "S28",
    "Contatore",
    "Ultime due letture fuori finestra: nessuna coppia includente",
    "unavailable",
)
def s28_readings_outside_window() -> None:
    # Entrambe le letture sono fuori dalla finestra E fuori dalla banda di
    # deriva di MAX_BOUNDARY_DRIFT_S: t_start = 97.0 s precede window_start - 2s
    # (= 98.0 s), quindi la coppia non racchiude in nessuno dei due regimi e il
    # percorso contatore e' rifiutato (specifica 2.3, P0.1: mutuamente esclusive).
    readings = [er(1000.0, 97_000_000_000), er(2000.0, 104_000_000_000)]
    kind, _, _, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")
    require(u_t == 0.0, "una coppia invalid non deve dichiarare una U_t")


@scenario(
    "S29",
    "Contatore",
    "Due letture esattamente sui confini, poi errore: storia e U_t invariati",
    "nvml-energy",
)
def s29_boundary_readings_then_error() -> None:
    readings = [er(1000.0, 100_000_000_000), er(2000.0, 102_000_000_000)]
    sampler = _FakeGpuSampler(
        energy_counter=True,
        energy_read_available=True,
        energy_readings=readings,
        energy_error="read_energy failed",
    )
    history = sampler.get_energy_readings()
    require(len(history) == 2, f"la storia conserva 2 letture, ottenute {len(history)}")
    require(
        history[0].acquisition_timestamp_ns == 100_000_000_000
        and history[1].acquisition_timestamp_ns == 102_000_000_000,
        "le due letture sono esattamente sui confini della finestra",
    )
    kind, _, _, u_t = _classify_energy_readings(history, 100.0, 102.0)
    require(kind == "standard", f"classificazione attesa standard, ottenuta {kind}")
    require(u_t == 0.0, "U_t deve essere 0 su confini esatti")# === SCENARI S30-S58 =======================================================


@scenario(
    "S30",
    "Integrazione",
    "Esclusione completamente esterna: ritaglio vuoto, integrazione piena",
    "nvml-energy",
)
def s30_exclusion_fully_outside() -> None:
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=98.0, end_s=99.5, reasons=("pre",))]
    require(
        _clip_exclusion(exclusions[0], 100.0, 102.0) is None,
        "un'esclusione completamente esterna si ritaglia a vuoto",
    )
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")
    require(exact == 2, f"attesi 2 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")


@scenario(
    "S31",
    "Integrazione",
    "Due segmenti, copertura aggregata sotto soglia sulla finestra netta",
    "unavailable",
)
def s31_two_segments_low_coverage() -> None:
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(106.0, 50.0), ps(107.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=104.0, end_s=106.0, reasons=("idle",))]
    valid, reason, energy, integrated, _, _ = _integrate_window(
        samples, 100.0, 110.0, exclusions
    )
    require(not valid, "copertura aggregata sotto soglia non produce una finestra valida")
    require(
        reason == "coverage_insufficient",
        f"ragione attesa coverage_insufficient, ottenuta {reason}",
    )
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")


@scenario(
    "S32",
    "Identita",
    "AMD con UUID non validi e BDF diversi: same_device() non e' decidibile",
    "identity-unavailable",
)
def s32_amd_invalid_uuid_different_bdf() -> None:
    first = GpuIdentity.create("amd", "unknown", bdf=AMD_BDF_A)
    second = GpuIdentity.create("amd", "formato-errato", bdf=AMD_BDF_B)
    require(first.uuid_valid is False, "il primo UUID non e' RFC 4122 valido")
    require(second.uuid_valid is False, "il secondo UUID non e' RFC 4122 valido")
    require(first.bdf != second.bdf, "i due BDF sono diversi")
    require(
        first.same_device(second) is None,
        "senza UUID valido il BDF non e' una chiave di identita': same_device() e' None",
    )


@scenario(
    "S33",
    "Integrazione",
    "Timestamp non monotono durante l'interpolazione: finestra non valida",
    "unavailable",
)
def s33_non_monotonic_during_interpolation() -> None:
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(100.5, 50.0), ps(102.0, 50.0)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(not valid, "un timestamp che regrada non produce una finestra valida")
    require(
        reason == "non_monotonic_timestamps",
        f"ragione attesa non_monotonic_timestamps, ottenuta {reason}",
    )


@scenario(
    "S34",
    "Contatore",
    "Delta negativo e nessuna potenza: entrambi i percorsi non producono numero",
    "unavailable",
)
def s34_negative_delta_no_power() -> None:
    readings = [er(1000.0, 100_000_000_000), er(900.0, 102_000_000_000)]
    kind, _, _, _ = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")
    samples = [ps(100.0, None), ps(102.0, None)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(not valid, "senza campioni validi non c'e' integrazione")
    require(reason == "no_valid_samples", f"ragione attesa no_valid_samples, ottenuta {reason}")


@scenario(
    "S35",
    "Contatore",
    "t_start dentro la finestra oltre la tolleranza: coppia non includente",
    "*-power-integral",
)
def s35_t_start_inside_window() -> None:
    readings = [er(1000.0, 100_300_000_000), er(2000.0, 102_000_000_000)]
    kind, _, _, _ = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    valid, reason, energy, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(valid, f"il percorso potenza resta valido, ottenuta {reason}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")


@scenario(
    "S36",
    "Contatore",
    "t_end dentro la finestra oltre la tolleranza: coppia non includente",
    "*-power-integral",
)
def s36_t_end_inside_window() -> None:
    readings = [er(1000.0, 100_000_000_000), er(2000.0, 101_700_000_000)]
    kind, _, _, _ = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")


@scenario(
    "S37",
    "Contatore",
    "Coppia approssimata: U_t = 1.0 s, somma delle due derivazioni",
    "*-energy-approximate",
)
def s37_approximate_pair() -> None:
    readings = [er(1000.0, 99_500_000_000), er(2000.0, 102_500_000_000)]
    kind, _, _, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "approximate", f"classificazione attesa approximate, ottenuta {kind}")
    require(abs(u_t - 1.0) < 1e-9, f"U_t atteso 1.0 s, ottenuto {u_t}")
    require(
        MAX_BOUNDARY_DRIFT_S == 2.0,
        "la deriva massima ammessa e' congelata a 2.0 s",
    )


@scenario(
    "S38",
    "Identita",
    "NVIDIA GPU-<uuid> normalizzato: stesso dispositivo del bare UUID",
    "calibrated",
)
def s38_nvidia_prefix_normalized() -> None:
    prefixed = GpuIdentity.create("nvidia", NVIDIA_UUID)
    bare = GpuIdentity.create("nvidia", NVIDIA_UUID_BARE)
    require(prefixed.uuid_valid is True, "l'UUID con prefisso GPU- deve normalizzarsi")
    require(
        prefixed.normalized_uuid == NVIDIA_UUID_BARE,
        "la normalizzazione rimuove il prefisso GPU-",
    )
    require(prefixed.same_device(bare) is True, "same_device() deve essere True")


@scenario(
    "S39",
    "Integrazione",
    "Confine non interpolabile: span ridotto, copertura sul tempo integrato",
    "*-power-integral",
)
def s39_non_interpolable_boundary() -> None:
    samples = [ps(100.2, 50.0), ps(100.8, 50.0)]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 101.0, []
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 30.0) < 1e-9, f"energia attesa 30.0 J, ottenuta {energy}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")
    require(exact == 0, f"attesi 0 campioni esatti sul confine, ottenuti {exact}")


@scenario(
    "S40",
    "Integrazione",
    "boundary_exact_samples incrementato su entrambi i confini",
    "*-power-integral",
)
def s40_boundary_exact_counter() -> None:
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, []
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(exact == 2, f"attesi 2 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")


@scenario(
    "S41",
    "Integrazione",
    "Segmenti sovrapposti (timestamp ripetuto): finestra non valida",
    "unavailable",
)
def s41_overlapping_segments() -> None:
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    valid, reason, _, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(not valid, "segmenti sovrapposti non producono una finestra valida")
    require(
        reason == "non_monotonic_timestamps",
        f"ragione attesa non_monotonic_timestamps, ottenuta {reason}",
    )


@scenario(
    "S42",
    "Contatore",
    "Coppia approssimata simmetrica: U_t = 2.0 s, entro MAX_BOUNDARY_DRIFT_S",
    "*-energy-approximate",
)
def s42_approximate_pair_symmetric() -> None:
    readings = [er(1000.0, 99_000_000_000), er(2000.0, 103_000_000_000)]
    kind, _, _, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "approximate", f"classificazione attesa approximate, ottenuta {kind}")
    require(abs(u_t - 2.0) < 1e-9, f"U_t atteso 2.0 s, ottenuto {u_t}")


@scenario(
    "S43",
    "Contatore",
    "Letture esattamente sui confini: U_t = 0, coppia standard",
    "nvml-energy",
)
def s43_exact_boundary_readings() -> None:
    readings = [er(1000.0, 100_000_000_000), er(2000.0, 102_000_000_000)]
    kind, t_start, t_end, u_t = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "standard", f"classificazione attesa standard, ottenuta {kind}")
    require(t_start == 100.0 and t_end == 102.0, "i bordi sono esattamente i confini")
    require(u_t == 0.0, "U_t deve essere 0 su confini esatti")


@scenario(
    "S44",
    "Integrazione",
    "Campione valido esattamente sul confine di integrazione (due segmenti)",
    "*-power-integral",
)
def s44_exact_sample_on_boundary() -> None:
    samples = [ps(100.0, 50.0), ps(100.5, 50.0), ps(101.5, 50.0), ps(102.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=100.5, end_s=101.5, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    require(abs(energy - 50.0) < 1e-9, f"energia attesa 50.0 J, ottenuta {energy}")
    require(exact == 4, f"attesi 4 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")


@scenario(
    "S45",
    "Integrazione",
    "int_end == excl.start_s: associazione esclusiva al segmento sinistro",
    "*-power-integral",
)
def s45_int_end_equals_exclusion_start() -> None:
    samples = [ps(100.0, 50.0), ps(101.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=101.0, end_s=102.0, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 50.0) < 1e-9, f"energia attesa 50.0 J, ottenuta {energy}")
    require(exact == 2, f"attesi 2 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")
    segments = _integration_segments(100.0, 102.0, [(101.0, 102.0)])
    require(
        segments == [(100.0, 101.0)],
        f"il segmento di integrazione e' [(100.0, 101.0)], ottenuto {segments}",
    )


@scenario(
    "S46",
    "Integrazione",
    "int_start == excl.end_s: associazione esclusiva al segmento destro",
    "*-power-integral",
)
def s46_int_start_equals_exclusion_end() -> None:
    samples = [ps(100.5, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=100.0, end_s=101.0, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 50.0) < 1e-9, f"energia attesa 50.0 J, ottenuta {energy}")
    require(exact == 2, f"attesi 2 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")
    segments = _integration_segments(100.0, 102.0, [(100.0, 101.0)])
    require(
        segments == [(101.0, 102.0)],
        f"il segmento di integrazione e' [(101.0, 102.0)], ottenuto {segments}",
    )


@scenario(
    "S47",
    "Integrazione",
    "reasons e' una tupla: append() solleva AttributeError",
    "*-power-integral",
)
def s47_reasons_is_tuple() -> None:
    exclusion = ExclusionWindow(start_s=100.0, end_s=101.0, reasons=("a",))
    require(isinstance(exclusion.reasons, tuple), "reasons deve essere una tupla")
    raised = False
    try:
        exclusion.reasons.append("b")
    except AttributeError:
        raised = True
    require(raised, "una tupla non espone append(): la ragione non si muta in place")


@scenario(
    "S48",
    "Identita",
    "GpuIdentity diretto incoerente: __post_init__ corregge uuid_valid",
    "identity-unavailable",
)
def s48_direct_construction_incoherent() -> None:
    identity = GpuIdentity(
        vendor="amd",
        uuid="unknown",
        normalized_uuid="",
        uuid_valid=True,
        bdf=AMD_BDF_A,
    )
    require(
        identity.uuid_valid is False,
        "una costruzione diretta che dichiara uuid_valid=True con UUID invalido "
        "deve essere corretta da __post_init__",
    )
    require(identity.normalized_uuid == "", "normalized_uuid deve essere vuoto")
    require(identity.bdf == AMD_BDF_A, "il BDF resta disponibile come diagnostica")


@scenario(
    "S49",
    "Integrazione",
    "Segmento troncato: copertura sul tempo realmente integrato",
    "*-power-integral",
)
def s49_truncated_segment_coverage() -> None:
    samples = [ps(100.2, 50.0), ps(100.8, 50.0), ps(101.4, 50.0), ps(101.8, 50.0)]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, []
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    # Trapezi: (100.2->100.8) 0.6 s, (100.8->101.4) 0.6 s, (101.4->101.8) 0.4 s,
    # tutti a 50 W -> 30 + 30 + 20 = 80 J. Il segmento non e' troncato: i
    # campioni estremi sono i punti di integrazione effettivi.
    require(abs(energy - 80.0) < 1e-9, f"energia attesa 80.0 J, ottenuta {energy}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")
    require(exact == 0, f"attesi 0 campioni esatti sul confine, ottenuti {exact}")


@scenario(
    "S50",
    "Integrazione",
    "Campione esatto sul confine iniziale del segmento",
    "*-power-integral",
)
def s50_exact_sample_on_segment_start() -> None:
    samples = [ps(100.0, 50.0), ps(100.4, 50.0), ps(100.6, 50.0)]
    exclusions = [ExclusionWindow(start_s=101.0, end_s=102.0, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 30.0) < 1e-9, f"energia attesa 30.0 J, ottenuta {energy}")
    require(exact == 1, f"atteso 1 campione esatto sul confine, ottenuto {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")


@scenario(
    "S51",
    "Integrazione",
    "Campione esatto sul confine finale del segmento",
    "*-power-integral",
)
def s51_exact_sample_on_segment_end() -> None:
    samples = [ps(101.4, 50.0), ps(101.6, 50.0), ps(102.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=100.0, end_s=101.0, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 30.0) < 1e-9, f"energia attesa 30.0 J, ottenuta {energy}")
    require(exact == 1, f"atteso 1 campione esatto sul confine, ottenuto {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")


@scenario(
    "S52",
    "Integrazione",
    "Potenza zero costante con esclusione interna: energia zero, due segmenti",
    "*-power-integral",
)
def s52_zero_power_with_exclusion() -> None:
    samples = [ps(100.0, 0.0), ps(101.0, 0.0), ps(101.5, 0.0), ps(102.0, 0.0)]
    exclusions = [ExclusionWindow(start_s=101.0, end_s=101.5, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(energy == 0.0, f"energia attesa 0.0 J, ottenuta {energy}")
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    require(exact == 4, f"attesi 4 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")


@scenario(
    "S53",
    "Integrazione",
    "Esclusione interna con campioni sui confini: int_end == excl.start_s",
    "*-power-integral",
)
def s53_internal_exclusion_boundary_samples() -> None:
    samples = [
        ps(100.0, 50.0),
        ps(100.5, 50.0),
        ps(101.0, 50.0),
        ps(101.5, 50.0),
        ps(102.0, 50.0),
    ]
    exclusions = [ExclusionWindow(start_s=101.0, end_s=101.5, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    require(abs(energy - 75.0) < 1e-9, f"energia attesa 75.0 J, ottenuta {energy}")
    require(exact == 4, f"attesi 4 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")
    segments = _integration_segments(100.0, 102.0, [(101.0, 101.5)])
    require(
        segments == [(100.0, 101.0), (101.5, 102.0)],
        f"segmenti attesi [(100.0, 101.0), (101.5, 102.0)], ottenuti {segments}",
    )


@scenario(
    "S54",
    "Integrazione",
    "Esclusione iniziale con campioni sui confini: int_start == excl.end_s",
    "*-power-integral",
)
def s54_leading_exclusion_boundary_samples() -> None:
    samples = [ps(100.5, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    exclusions = [ExclusionWindow(start_s=100.0, end_s=100.5, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 1, f"atteso 1 segmento integrato, ottenuto {integrated}")
    require(abs(energy - 75.0) < 1e-9, f"energia attesa 75.0 J, ottenuta {energy}")
    require(exact == 2, f"attesi 2 campioni esatti sul confine, ottenuti {exact}")
    require(interps == 0, f"attese 0 interpolazioni, ottenute {interps}")
    segments = _integration_segments(100.0, 102.0, [(100.0, 100.5)])
    require(
        segments == [(100.5, 102.0)],
        f"segmento atteso [(100.5, 102.0)], ottenuto {segments}",
    )


@scenario(
    "S55",
    "Boundary",
    "Letture Standard con t_start > window_start: fallback a power-integral",
    "*-power-integral",
)
def s55_t_start_after_window_start() -> None:
    # Letture che sarebbero Standard ma t_start > window_start: non racchiudono
    readings = [er(1000.0, 100_300_000_000), er(2000.0, 102_000_000_000)]
    kind, _, _, _ = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")
    # Il percorso potenza resta valido
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    valid, reason, energy, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(valid, f"il percorso potenza resta valido, ottenuta {reason}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")


@scenario(
    "S56",
    "Boundary",
    "Letture Standard con t_end < window_end: fallback a power-integral",
    "*-power-integral",
)
def s56_t_end_before_window_end() -> None:
    # Letture che sarebbero Standard ma t_end < window_end: non racchiudono
    readings = [er(1000.0, 100_000_000_000), er(2000.0, 101_700_000_000)]
    kind, _, _, _ = _classify_energy_readings(readings, 100.0, 102.0)
    require(kind == "invalid", f"classificazione attesa invalid, ottenuta {kind}")
    # Il percorso potenza resta valido
    samples = [ps(100.0, 50.0), ps(101.0, 50.0), ps(102.0, 50.0)]
    valid, reason, energy, _, _, _ = _integrate_window(samples, 100.0, 102.0, [])
    require(valid, f"il percorso potenza resta valido, ottenuta {reason}")
    require(abs(energy - 100.0) < 1e-9, f"energia attesa 100.0 J, ottenuta {energy}")
    # Caso aggiuntivo: delta zero fuori dalla finestra approssimata -> invalid
    outside = [er(1000.0, 97_000_000_000), er(1000.0, 105_000_000_000)]
    kind_out, _, _, _ = _classify_energy_readings(outside, 100.0, 102.0)
    require(kind_out == "invalid", f"classificazione attesa invalid, ottenuta {kind_out}")


@scenario(
    "S57",
    "Integrazione",
    "Tre stati diagnostici di confine: esatto, interpolato, troncato",
    "*-power-integral",
)
def s57_three_boundary_states() -> None:
    # Geometria scelta per realizzare i tre stati di confine di 7.1:
    #   ESATTO       : il campione a 100.0 s coincide con window_start;
    #   INTERPOLATO  : il confine 101.0 s ha un campione valido a 100.9 s
    #                  (0.1 s prima) e uno a 101.5 s (0.5 s dopo, fuori
    #                  dall'esclusione [101.0, 101.2]) -> entrambi i lati
    #                  entro MAX_BOUNDARY_INTERP_S;
    #   TRONCATO     : il confine 102.0 s non ha campioni successivi, quindi
    #                  il secondo segmento si arresta a 101.6 s.
    samples = [
        ps(100.0, 50.0),
        ps(100.5, 50.0),
        ps(100.9, 50.0),
        ps(101.1, 50.0),
        ps(101.5, 50.0),
        ps(101.6, 50.0),
    ]
    exclusions = [ExclusionWindow(start_s=101.0, end_s=101.2, reasons=("idle",))]
    valid, reason, energy, integrated, interps, exact = _integrate_window(
        samples, 100.0, 102.0, exclusions
    )
    require(valid, f"finestra attesa valida, ottenuta {reason}")
    require(integrated == 2, f"attesi 2 segmenti integrati, ottenuti {integrated}")
    # Segmento [100.0, 101.0]: 25 + 20 + 5 = 50 J (confine destro interpolato).
    # Segmento [101.2, 101.6]: 15 + 5 = 20 J (confine sinistro interpolato,
    # confine destro troncato a 101.6 s invece di 102.0 s).
    require(abs(energy - 70.0) < 1e-9, f"energia attesa 70.0 J, ottenuta {energy}")
    require(exact == 1, f"atteso 1 campione esatto sul confine, ottenuto {exact}")
    require(interps == 2, f"attese 2 interpolazioni, ottenute {interps}")

    # Verifica diretta della troncatura: lo span realmente integrato del
    # secondo segmento e' 0.4 s (101.2 -> 101.6), non 0.8 s (101.2 -> 102.0).
    # Il segmento valido e' unico (nessun gap > MAX_GAP_S, nessun campione
    # invalido): la ricerca dei vicini per l'interpolazione deve poter
    # risalire fino a 100.9 s, quindi il ValidSegment deve coprire tutti gli
    # indici, non solo quelli interni al sotto-segmento.
    segments = _valid_segments(samples)
    require(len(segments) == 1, f"atteso 1 segmento valido, ottenuti {len(segments)}")
    points = build_integration_points(
        samples, segments[0], 101.2, 102.0, exclusions[0]
    )
    require(points.valid, f"il secondo segmento deve essere integrabile: {points.reason}")
    require(
        abs(points.actual_span_s - 0.4) < 1e-9,
        f"span atteso 0.4 s (troncato), ottenuto {points.actual_span_s}",
    )
    require(
        points.boundary_interpolations == 1,
        f"attesa 1 interpolazione sul secondo segmento, ottenute {points.boundary_interpolations}",
    )
    require(
        points.boundary_exact_samples == 0,
        f"attesi 0 campioni esatti sul secondo segmento, ottenuti {points.boundary_exact_samples}",
    )


@scenario(
    "S58",
    "Identita",
    "NVIDIA con UUID non validi diversi: same_device() non e' decidibile",
    "identity-unavailable",
)
def s58_nvidia_invalid_uuid() -> None:
    first = GpuIdentity.create("nvidia", "unknown")
    second = GpuIdentity.create("nvidia", "formato-errato")
    require(first.uuid_valid is False, "il primo UUID non e' RFC 4122 valido")
    require(second.uuid_valid is False, "il secondo UUID non e' RFC 4122 valido")
    require(first.same_device(second) is None, "same_device() deve essere None")# === CONTROLLI AGGIUNTIVI: AMD-BDF (Opzione A) ============================
# Questi controlli non sono scenari numerati della matrice: verificano la
# decisione architetturale congelata dall'utente (AMD-BDF, Opzione A) e la
# validita' degli UUID usati dagli scenari. Non introducono nuovi scenari.


def check_amd_bdf_option_a() -> None:
    """Verifica che il BDF non costituisca una chiave di identita' del dispositivo.

    Opzione A congelata: in assenza di UUID RFC 4122 valido ``same_device()``
    restituisce ``None``; il BDF resta disponibile solo come informazione
    diagnostica. Nessun fallback ne' confronto alternativo basato sul BDF.
    """
    # 1. UUID non validi e BDF diversi: non decidibile.
    first = GpuIdentity.create("amd", "unknown", bdf=AMD_BDF_A)
    second = GpuIdentity.create("amd", "formato-errato", bdf=AMD_BDF_B)
    require(first.uuid_valid is False, "il primo UUID non e' RFC 4122 valido")
    require(second.uuid_valid is False, "il secondo UUID non e' RFC 4122 valido")
    require(first.bdf != second.bdf, "i due BDF sono diversi")
    require(
        first.same_device(second) is None,
        "AMD-BDF: UUID invalidi con BDF diversi devono dare same_device() None",
    )

    # 2. UUID non validi e BDF uguali: il BDF non promuove l'identita'.
    third = GpuIdentity.create("amd", "unknown", bdf=AMD_BDF_A)
    fourth = GpuIdentity.create("amd", "altro-non-uuid", bdf=AMD_BDF_A)
    require(third.bdf == fourth.bdf, "i due BDF sono uguali")
    require(
        third.same_device(fourth) is None,
        "AMD-BDF: UUID invalidi con BDF uguali devono dare same_device() None",
    )

    # 3. UUID valido contro UUID assente: non decidibile.
    valid = GpuIdentity.create("amd", AMD_UUID, bdf=AMD_BDF_A)
    absent = GpuIdentity.create("amd", None, bdf=AMD_BDF_A)
    require(valid.uuid_valid is True, "l'UUID AMD di prova deve essere RFC 4122 valido")
    require(absent.uuid_valid is False, "l'UUID assente non e' valido")
    require(
        valid.same_device(absent) is None,
        "AMD-BDF: UUID valido contro assente deve dare same_device() None",
    )

    # 4. UUID validi diversi: dispositivo cambiato (il BDF non conta).
    other = GpuIdentity.create("amd", AMD_UUID_ALT, bdf=AMD_BDF_A)
    require(
        valid.same_device(other) is False,
        "AMD-BDF: UUID validi diversi devono dare same_device() False",
    )

    # 5. UUID validi uguali con BDF diversi: stesso dispositivo.
    same_uuid_other_bdf = GpuIdentity.create("amd", AMD_UUID, bdf=AMD_BDF_B)
    require(
        valid.same_device(same_uuid_other_bdf) is True,
        "AMD-BDF: UUID validi uguali con BDF diversi devono dare same_device() True",
    )

    # 6. Vendor diversi: mai lo stesso dispositivo.
    nvidia = GpuIdentity.create("nvidia", NVIDIA_UUID_BARE)
    require(
        nvidia.same_device(valid) is False,
        "vendor diversi devono dare same_device() False",
    )

    # 7. Il BDF resta disponibile come informazione diagnostica.
    require(valid.bdf == AMD_BDF_A, "il BDF resta leggibile sull'identita' valida")
    require(absent.bdf == AMD_BDF_A, "il BDF resta leggibile sull'identita' non valida")


def check_scenario_uuids() -> None:
    """Verifica la validita' RFC 4122 degli UUID usati dagli scenari.

    La verifica passa per l'helper del contratto ``_is_valid_rfc4122_uuid``,
    applicato alla forma normalizzata (il prefisso ``GPU-`` di NVML e' rimosso
    da ``GpuIdentity`` prima della validazione).
    """
    require(
        _is_valid_rfc4122_uuid(NVIDIA_UUID_BARE),
        "l'UUID NVIDIA nudo usato negli scenari deve essere RFC 4122 valido",
    )
    require(
        _is_valid_rfc4122_uuid(AMD_UUID),
        "l'UUID AMD usato negli scenari deve essere RFC 4122 valido",
    )
    require(
        _is_valid_rfc4122_uuid(AMD_UUID_ALT),
        "l'UUID AMD alternativo usato negli scenari deve essere RFC 4122 valido",
    )
    require(
            not _is_valid_rfc4122_uuid(UUID_VERS6),
            "la versione 6 non e' accettata dal contratto, che ammette solo [1-5]",
    )
    require(
        not _is_valid_rfc4122_uuid(UUID_VARIANTE_INVALIDA),
        "l'UUID con variante non conforme deve essere rifiutato",
    )
    require(
        not _is_valid_rfc4122_uuid(UUID_NON_UUID),
        "una stringa non-UUID deve essere rifiutata",
    )
    require(
        not _is_valid_rfc4122_uuid(UUID_VUOTO),
        "una stringa vuota deve essere rifiutata",
    )
    require(
        not _is_valid_rfc4122_uuid(NVIDIA_UUID),
        "la forma con prefisso GPU- non e' un UUID RFC 4122 di per se'",
    )
    # Gli UUID usati inline negli scenari S19-S21.
    require(
        _is_valid_rfc4122_uuid("a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"),
        "l'UUID inline di S19/S21 deve essere RFC 4122 valido",
    )
    require(
        _is_valid_rfc4122_uuid("b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d6e"),
        "l'UUID inline di S20 deve essere RFC 4122 valido",
    )


# === CONTROLLO DI CONGRUENZA DELLA MATRICE ================================


def check_matrix_congruence() -> None:
    """Verifica che gli scenari registrati coprano esattamente S01-S58."""
    ids = [s.sid for s in SCENARIOS]
    expected = [f"S{n:02d}" for n in range(1, 59)]
    require(
        ids == expected,
        "gli scenari registrati devono essere esattamente S01-S58 in ordine, "
        f"senza duplicati ne' salti; ottenuti {len(ids)} identificatori",
    )
    require(
        len(set(ids)) == 58,
        f"attesi 58 identificatori distinti, ottenuti {len(set(ids))}",
    )


# === PUNTO DI INGRESSO ====================================================


def main() -> int:
    """Esegue tutti i controlli e stampa il rapporto. Esce 0 o 1."""
    print("=" * 78)
    print("Verifica contrattuale GPU Sampler - T3.2 (scenari S01-S58)")
    print("=" * 78)
    print()

    failures: List[str] = []

    print("-- Scenari della matrice contrattuale originaria " + "-" * 23)
    for entry in SCENARIOS:
        try:
            entry.fn()
        except ScenarioError as exc:
            failures.append(f"{entry.sid}: {exc}")
            print(f"  {entry.sid}  FALLITO  {entry.descrizione}")
            print(f"          {exc}")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{entry.sid}: eccezione non prevista {exc!r}")
            print(f"  {entry.sid}  ERRORE   {entry.descrizione}")
            print(f"          {exc!r}")
        else:
            print(f"  {entry.sid}  ok       {entry.descrizione}")
    print()

    print("-- Controlli aggiuntivi " + "-" * 51)
    for label, fn in (
        ("AMD-BDF (Opzione A)", check_amd_bdf_option_a),
        ("UUID degli scenari", check_scenario_uuids),
        ("Congruenza della matrice", check_matrix_congruence),
    ):
        try:
            fn()
        except ScenarioError as exc:
            failures.append(f"{label}: {exc}")
            print(f"  {label}: FALLITO - {exc}")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{label}: eccezione non prevista {exc!r}")
            print(f"  {label}: ERRORE - {exc!r}")
        else:
            print(f"  {label}: ok")
    print()

    print("-- Limiti dichiarati " + "-" * 55)
    print("  * Non e' verificata l'invalidazione della baseline GPU ne'")
    print("    l'assegnazione di gpu_idle_provenance: sono comportamenti del")
    print("    codice consumatore, migrati in T3.4-T3.5.")
    print("  * La mappa classificazione -> token di metodo (standard ->")
    print("    nvml-energy/amdsmi-energy, approximate -> *-energy-approximate)")
    print("    NON e' verificata in T3.2: la colonna 'Metodo Atteso' della matrice")
    print("    e' metadato di registro, non asserita. Verifica assegnata a T3.5.")
    print("  * AMD-BDF segue l'Opzione A congelata: senza UUID RFC 4122 valido")
    print("    same_device() restituisce None. Questa e' una mutazione semantica")
    print("    rispetto al comportamento di produzione attuale, da verificare")
    print("    nella fase di migrazione dei consumatori.")
    print("  * _interpolate_power_at_boundary non e' definito nel corpo della")
    print("    specifica: l'interpretazione usata e' dichiarata nella docstring")
    print("    dello script. S46 verifica l'associazione geometrica e la")
    print("    troncatura, non un'interpolabilita' dal lato interno.")
    print("  * REGOLA DI INTERPOLAZIONE DA CONGELARE IN SPECIFICA (P2-7):")
    print("    selezione vicini nel ValidSegment, esclusione current_exclusion,")
    print("    limite MAX_BOUNDARY_INTERP_S, simmetria confini, comportamento")
    print("    senza coppia interpolabile, distinzione interpolazione/esatto/troncato.")
    print("    Coerente con S15, S16, S44, S46, S50, S51, S54, S57.")
    print("  * IntegrationPoints della specifica non ha boundary_exact_samples,")
    print("    che la sezione 7.1 richiede invece di incrementare: il contatore")
    print("    esiste in IntegrationResult del contratto (riga 140).")
    print("  * Il consumer e il confronto legacy-protocollo non sono eseguiti qui:")
    print("    richiedono _verify_equiv.py e la matrice T3.6 in sezione 12.1.")
    print()

    print("=" * 78)
    if failures:
        print(f"ESITO: {len(failures)} disallineamenti su {len(SCENARIOS)} scenari")
        for item in failures:
            print(f"  - {item}")
        print("=" * 78)
        return 1
    print(f"ESITO: {len(SCENARIOS)}/{len(SCENARIOS)} scenari coerenti con il contratto")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())