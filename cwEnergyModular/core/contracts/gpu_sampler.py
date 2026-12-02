# -*- coding: utf-8 -*-
"""
GPU Sampler Protocol — Contratti pubblici per il campionamento energetico GPU.

Questo modulo definisce esclusivamente i tipi e i protocolli pubblici.
Nessuna implementazione concreta, nessun algoritmo di calcolo, nessuna logica di acquisizione.
"""

from __future__ import annotations

from typing import Protocol, Optional, Tuple, Literal, List, Set
from dataclasses import dataclass
import math


# === COSTANTI CONTRATTUALI ===
MAX_GAP_S = 5.0                    # Gap massimo tra campioni per integrazione (secondi)
MIN_COVERAGE_RATIO = 0.5           # Copertura minima finestra NETTA per integrazione valida
MAX_BOUNDARY_DRIFT_S = 2.0         # Deriva massima letture dai confini per Approximate (secondi)
BOUNDARY_TOLERANCE_S = 0.1         # Tolleranza per classificazione Standard (secondi)
MAX_BOUNDARY_INTERP_S = 1.0        # Massimo tempo dal confine per interpolazione (secondi)


# === TIPI BASE ===

@dataclass(frozen=True)
class GpuIdentity:
    """Identità del dispositivo GPU con validazione automatica coerenza."""
    vendor: Literal["nvidia", "amd"]
    uuid: str                      # Identificatore originale dal backend
    normalized_uuid: str           # UUID normalizzato (senza prefisso backend)
    uuid_valid: bool               # True se UUID validato per backend
    bdf: Optional[str] = None
    index: int = 0
    name: Optional[str] = None

    def __post_init__(self) -> None:
        """Valida e corregge coerenza campi derivati da uuid originale."""
        expected_normalized, expected_valid = _normalize_gpu_uuid(self.vendor, self.uuid)
        # frozen=True impedisce modifica diretta, usiamo object.__setattr__
        object.__setattr__(self, 'normalized_uuid', expected_normalized or "")
        object.__setattr__(self, 'uuid_valid', expected_valid)

    @classmethod
    def create(cls, vendor: str, raw_uuid: str,
               bdf: Optional[str] = None, index: int = 0,
               name: Optional[str] = None) -> "GpuIdentity":
        """Factory consigliata: normalizza e valida all'origine."""
        normalized, valid = _normalize_gpu_uuid(vendor, raw_uuid)
        return cls(
            vendor=vendor,
            uuid=raw_uuid,
            normalized_uuid=normalized or "",
            uuid_valid=valid,
            bdf=bdf, index=index, name=name
        )

    def same_device(self, other: "GpuIdentity") -> Optional[bool]:
        """Confronta identità GPU usando solo campi normalizzati validati.

        Returns:
            True  = stesso dispositivo (vendor + normalized_uuid uguali, entrambi validi)
            False = dispositivo diverso (entrambi validi, uuid diversi)
            None  = identità non verificabile (almeno uno uuid_invalid)
        """
        if not self.uuid_valid or not other.uuid_valid:
            return None
        if self.vendor != other.vendor:
            return False
        return self.normalized_uuid == other.normalized_uuid


@dataclass(frozen=True)
class EnergyReading:
    """Lettura energetica cumulativa con doppio timestamp.

    energy_mj: energia cumulativa in millijoule (NVML) o microjoule convertiti (AMD SMI).
    device_timestamp_ns: timestamp hardware del backend (ns), None per NVML.
    acquisition_timestamp_ns: timestamp locale monotono al momento della lettura (ns), SEMPRE presente se energia valida.
    """
    energy_mj: Optional[float]
    device_timestamp_ns: Optional[int]
    acquisition_timestamp_ns: int


@dataclass(frozen=True)
class PowerReading:
    """Lettura di potenza istantanea."""
    power_w: Optional[float]
    util_pct: Optional[float] = None


@dataclass(frozen=True)
class PowerSample:
    """Campione di potenza per integrazione."""
    t: float                    # secondi monotoni (time.monotonic)
    power_w: Optional[float]    # None/NaN/inf = invalido
    util_pct: Optional[float] = None


@dataclass(frozen=True)
class ExclusionWindow:
    """Finestra esclusa dall'integrazione con reasons immutabili."""
    start_s: float
    end_s: float
    reasons: Tuple[str, ...]     # Tuple immutabile, non List

    def __post_init__(self) -> None:
        """Valida e normalizza reasons a tuple."""
        if not isinstance(self.reasons, tuple):
            if isinstance(self.reasons, (list, set)):
                object.__setattr__(self, 'reasons', tuple(self.reasons))
            else:
                object.__setattr__(self, 'reasons', (str(self.reasons),))


@dataclass(frozen=True)
class ValidSegment:
    """Segmento contiguo di campioni validi identificato nella sequenza originale."""
    start_idx: int      # Indice in samples originale
    end_idx: int        # Indice in samples originale (incluso)
    start_t: float      # Timestamp inizio (samples[start_idx].t)
    end_t: float        # Timestamp fine (samples[end_idx].t)


@dataclass(frozen=True)
class IntegrationResult:
    """Risultato completo integrazione potenza con diagnostica strutturata."""
    energy_j: float
    span_s: float
    valid: bool
    reason: str
    coverage_ratio: float = 0.0
    segments_integrated: int = 0
    history_valid_samples: int = 0
    window_valid_samples: int = 0
    net_valid_samples: int = 0
    samples_used_unique: int = 0
    boundary_interpolations: int = 0
    boundary_exact_samples: int = 0
    samples_in_exclusions: int = 0


# === PROTOCOLLO OBBLIGATORIO ===

class GpuSamplerProtocol(Protocol):
    """Protocollo obbligatorio per il campionamento energetico GPU."""

    # --- Livello Dispositivo ---
    @property
    def available(self) -> bool:
        """True se dispositivo rilevato E backend inizializzato."""
        ...

    @property
    def energy_counter(self) -> bool:
        """True se backend supporta contatore energetico cumulativo."""
        ...

    @property
    def power_samples_exist(self) -> bool:
        """True se esistono campioni di potenza nello storico.

        Indica solo presenza storica, non disponibilità per finestra specifica.
        La disponibilità EFFETTIVA per una finestra è calcolata in calculation.py.
        """
        ...

    # --- Livello Lettura Singola ---
    @property
    def energy_read_available(self) -> bool:
        """True se ultima lettura energetica RIUSCITA ha prodotto valore valido.

        Non considera errori recenti — riflette l'ultima lettura completata con successo.
        """
        ...

    @property
    def power_available(self) -> bool:
        """True se ultima lettura potenza ha prodotto valore valido."""
        ...

    # --- Metodi ---
    def get_identity(self) -> GpuIdentity:
        """Restituisce identità dispositivo. Solleva RuntimeError se non accessibile."""
        ...

    def read_energy(self) -> EnergyReading:
        """Legge contatore energetico cumulativo.

        Returns EnergyReading con:
        - energy_mj: mJ o None se non disponibile/errore
        - device_timestamp_ns: ns hardware o None (NVML)
        - acquisition_timestamp_ns: ns locale monotono (SEMPRE se energy_mj valido)

        Su errore: restituisce EnergyReading(None, None, 0), NON aggiorna history.
        Non solleva eccezioni.
        """
        ...

    def read_power(self) -> PowerReading:
        """Legge potenza istantanea e utilizzo GPU.

        Su errore: restituisce PowerReading(None, None), registra campione invalido
        in history per preservare discontinuità temporale.
        Non solleva eccezioni.
        """
        ...

    def get_samples(self) -> List[PowerSample]:
        """Restituisce TUTTI i campioni accumulati (inclusi invalidi) in ordine temporale.

        La sequenza originale DEVE essere preservata per permettere
        al chiamante di identificare discontinuità e campioni invalidi.
        """
        ...

    def get_energy_readings(self) -> Tuple[EnergyReading, ...]:
        """Restituisce copia immutabile delle letture energetiche storiche RIUSCITE.

        Ordinate per acquisition_timestamp_ns crescente.
        Il chiamante NON deve modificare la tupla restituita.
        La history rimane posseduta dal sampler.
        """
        ...

    def has_process_energy(self) -> bool:
        """True se il backend supporta attribuzione per processo E implementa get_process_energy()."""
        ...


# === PROTOCOLLO OPZIONALE ===

class GpuProcessEnergyProtocol(Protocol):
    """Protocollo OPZIONALE per attribuzione energetica per processo."""

    def get_process_energy(self, pid: int, window_start_ns: int, window_end_ns: int) -> Tuple[Optional[float], str]:
        """Tenta attribuzione energia a processo.

        Returns: (energy_j, reason) — energy_j MAI assunto non-None dal chiamante.
        """
        ...


# === FUNZIONI DI SUPPORTO INTERNE (non parte del contratto pubblico) ===

def _normalize_gpu_uuid(vendor: str, raw_uuid: str) -> Tuple[Optional[str], bool]:
    """Normalizza e valida UUID per backend specifico.

    Returns: (normalized_uuid, is_valid)
    """
    if not raw_uuid:
        return None, False

    if vendor == "nvidia":
        # NVML: può avere prefisso "GPU-"
        if raw_uuid.startswith("GPU-"):
            uuid_part = raw_uuid[4:]
        else:
            uuid_part = raw_uuid
        # Valida parte UUID RFC 4122
        if _is_valid_rfc4122_uuid(uuid_part):
            return uuid_part, True
        return None, False

    elif vendor == "amd":
        # AMD SMI: UUID RFC 4122 diretto
        if _is_valid_rfc4122_uuid(raw_uuid):
            return raw_uuid, True
        return None, False

    return None, False


def _is_valid_rfc4122_uuid(uuid_str: str) -> bool:
    """Validazione RFC 4122 base."""
    import re
    pattern = re.compile(
        r'^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
        re.IGNORECASE
    )
    return bool(pattern.match(uuid_str))