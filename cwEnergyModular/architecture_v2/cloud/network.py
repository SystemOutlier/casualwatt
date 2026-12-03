"""Network energy estimate as a separate modelled component (Fase G, ADR-011/017).

Network energy is a **separate boundary** from cloud server and local client
energy. The byte-to-joule coefficient must be documented and validated; the
commonly cited ``0.05 uJ/bit`` has no verified IEEE source and is **not** a
validated default. The caller must supply the coefficient explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..domain import EnergyKind, EnergyQuantity

__all__ = ["NetworkEnergyEstimator", "NetworkParams"]


@dataclass(frozen=True, slots=True)
class NetworkParams:
    """Caller-supplied network model parameters.

    Attributes:
        bytes_transferred: Total bytes sent + received.
        joules_per_byte: Documented conversion coefficient (J/byte). Must be
            provided by the caller; no hidden default.
        version: Model version string (provenance).
    """
    bytes_transferred: int
    joules_per_byte: float
    version: str = "network-v1"

    def __post_init__(self) -> None:
        if self.bytes_transferred < 0:
            raise ValueError("bytes_transferred must be non-negative")
        if self.joules_per_byte < 0:
            raise ValueError("joules_per_byte must be non-negative")
        if not self.version.strip():
            raise ValueError("version is required")


class NetworkEnergyEstimator:
    """Estimate network energy as a separate ``modelled`` quantity."""

    method = "network-modelled"
    domain = "network"

    def estimate(self, params: NetworkParams) -> EnergyQuantity:
        """Compute ``E = bytes * joules_per_byte`` for the network boundary.

        Kept separate from cloud_server and local energy: never summed with them
        without declaring the boundary. The coefficient's provenance is the
        caller's responsibility; this model does not assume a validated default.
        """
        total_j = params.bytes_transferred * params.joules_per_byte
        return EnergyQuantity(
            joules=total_j,
            kind=EnergyKind.MODELLED,
            method=self.method,
            domain=self.domain,
            uncertainty_j=None,
            inputs=("bytes_transferred", "joules_per_byte"),
            notes=(
                "modelled network estimate; separate boundary from cloud "
                "server and local client energy, never summed without "
                "declaring the boundary",
                "coefficient provenance is caller-supplied; no validated "
                "default assumed (0.05 uJ/bit has no verified IEEE source)",
                f"version={params.version}",
            ),
        )