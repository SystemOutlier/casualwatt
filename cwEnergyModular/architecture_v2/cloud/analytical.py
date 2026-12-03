"""Analytical cloud energy model, prefill/decoding split (Fase G, ADR-011/017).

Inspired by SweetSpot / FLOPs-to-energy: a **parametric** model with explicit
prefill and decoding terms. All parameters are caller-supplied; no paper constant
is hard-coded, and the model's accuracy is **not** attributed without independent
replication. The result is ``modelled``, never ``measured``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..domain import EnergyKind, EnergyQuantity

__all__ = ["AnalyticalCloudEstimator", "AnalyticalParams"]


@dataclass(frozen=True, slots=True)
class AnalyticalParams:
    """Caller-supplied model parameters (no hidden constants).

    Attributes:
        prefill_power_w: Average server power during prefill (W).
        decode_power_w: Average server power per unit decoding (W).
        prefill_duration_s: Prefill wall time (s).
        decode_duration_s: Decoding wall time (s).
        pue: Power usage effectiveness multiplier (>= 1.0).
        version: Model version string (provenance).
    """
    prefill_power_w: float
    decode_power_w: float
    prefill_duration_s: float
    decode_duration_s: float
    pue: float = 1.0
    version: str = "analytical-v1"

    def __post_init__(self) -> None:
        for name in ("prefill_power_w", "decode_power_w", "prefill_duration_s",
                     "decode_duration_s", "pue"):
            value = float(getattr(self, name))
            if value < 0:
                raise ValueError(f"{name} must be non-negative")
        if self.pue < 1.0:
            raise ValueError("pue must be >= 1.0")
        if not self.version.strip():
            raise ValueError("version is required")


class AnalyticalCloudEstimator:
    """Prefill/decoding analytical model returning a ``modelled`` quantity."""

    method = "analytical-prefill-decode"
    domain = "cloud_server"

    def estimate(self, params: AnalyticalParams) -> EnergyQuantity:
        """Compute ``E = PUE * (P_prefill*t_prefill + P_decode*t_decode)``.

        The two phase terms are kept separate in the notes so a caller can see
        the split; the total is a single modelled quantity for the cloud_server
        boundary, never summed with local or network energy.
        """
        prefill_j = params.prefill_power_w * params.prefill_duration_s
        decode_j = params.decode_power_w * params.decode_duration_s
        total_j = params.pue * (prefill_j + decode_j)
        return EnergyQuantity(
            joules=total_j,
            kind=EnergyKind.MODELLED,
            method=self.method,
            domain=self.domain,
            uncertainty_j=None,
            inputs=("prefill_power_w", "decode_power_w", "prefill_duration_s",
                    "decode_duration_s", "pue"),
            notes=(
                "modelled analytical estimate (prefill/decoding split); "
                "accuracy not attributed to the source paper without "
                "independent replication",
                f"prefill_j={prefill_j}",
                f"decode_j={decode_j}",
                f"pue={params.pue}",
                f"version={params.version}",
            ),
        )