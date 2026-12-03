"""Capability descriptor and discovery for energy providers (Fase E, ADR-016).

A capability declares what a provider can measure, never assumes availability by
platform name. A missing capability is an explicit unavailable state, not zero.
Pure domain type: no OS, no vendor SDK.
"""
from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["CapabilityDescriptor", "build_capability_matrix"]


@dataclass(frozen=True, slots=True)
class CapabilityDescriptor:
    """What a provider can measure: domain, unit, resolution, provenance.

    Attributes:
        method: Channel token (e.g. ``emi-counter``, ``rapl``, ``nvml-energy``).
        domain: Energy domain/perimeter (e.g. ``cpu_package``, ``gpu_board``).
        available: Whether the provider is actually available on this machine.
        unit: Native unit of the counter (e.g. ``pWh``, ``uJ``, ``mJ``).
        resolution: Counter resolution/step when declared by the backend, else
            ``None`` (unknown is not zero).
        provenance: Where the number comes from (driver/API/library + version).
        limits: Known limitations (wrap behavior, sampling coverage, board-level
            vs per-process, etc.).
        reason: Why unavailable, when ``available`` is False.
    """
    method: str
    domain: str
    available: bool
    unit: str = "unknown"
    resolution: float | None = None
    provenance: str = "unknown"
    limits: tuple[str, ...] = ()
    reason: str | None = None

    def __post_init__(self) -> None:
        if not self.method.strip() or not self.domain.strip():
            raise ValueError("method and domain are required")
        if not self.available and not (self.reason or "").strip():
            # An unavailable capability must say why (not a silent zero).
            object.__setattr__(self, "reason", self.reason or "unavailable")


def build_capability_matrix(
    providers: dict[str, object],
) -> dict[str, CapabilityDescriptor]:
    """Interrogate providers and return a name -> capability matrix.

    Each provider may expose ``capabilities()`` returning a
    ``CapabilityDescriptor``; otherwise a minimal descriptor is built from
    ``method``/``domain``/``available`` attributes. Providers that raise are
    reported unavailable with the error reason, never dropped silently.
    """
    matrix: dict[str, CapabilityDescriptor] = {}
    for name, provider in providers.items():
        caps = getattr(provider, "capabilities", None)
        if callable(caps):
            try:
                matrix[name] = caps()
                continue
            except Exception as exc:  # noqa: BLE001 - record, not mask
                matrix[name] = CapabilityDescriptor(
                    method=getattr(provider, "method", name),
                    domain=getattr(provider, "domain", "unknown"),
                    available=False,
                    provenance="capability_error",
                    reason=f"{type(exc).__name__}: {exc}",
                )
                continue
        matrix[name] = CapabilityDescriptor(
            method=getattr(provider, "method", name),
            domain=getattr(provider, "domain", "unknown"),
            available=bool(getattr(provider, "available", False)),
            provenance="attribute_derived",
        )
    return matrix