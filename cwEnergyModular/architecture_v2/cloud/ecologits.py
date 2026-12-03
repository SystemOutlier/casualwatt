"""EcoLogits cloud energy adapter (Fase G, ADR-011/017).

Wraps the legacy ``estimate_cloud_energy`` as a ``modelled`` estimand. EcoLogits
is a **model** (datasheet-based), never a direct measurement. The result carries
assumptions, version, parameters, source and uncertainty. Cloud server energy is
a separate boundary from local client and network energy: never summed.
"""
from __future__ import annotations

from typing import Optional

from ..domain import EnergyKind, EnergyQuantity

__all__ = ["EcoloCloudEstimator"]


class EcoloCloudEstimator:
    """Estimate cloud server energy via EcoLogits (modelled, not measured)."""

    method = "ecologits-modelled"
    domain = "cloud_server"

    def __init__(self, *, backend=None):
        # Lazy import of the legacy estimator; injectable for tests.
        self._backend = backend

    def _estimate(self, model_name, prompt_tokens, completion_tokens, duration_s,
                  provider, electricity_mix_zone):
        if self._backend is not None:
            return self._backend(
                model_name, prompt_tokens, completion_tokens, duration_s,
                provider, electricity_mix_zone)
        from energy.cloud_energy import estimate_cloud_energy
        return estimate_cloud_energy(
            model_name, prompt_tokens, completion_tokens, duration_s,
            provider, electricity_mix_zone)

    def estimate(
        self,
        *,
        model_name: str,
        prompt_tokens: int,
        completion_tokens: int,
        duration_s: float,
        provider: str = "groq",
        electricity_mix_zone: Optional[str] = None,
    ) -> Optional[EnergyQuantity]:
        """Return a ``modelled`` EnergyQuantity, or ``None`` when unavailable.

        ``None`` (not zero) when EcoLogits is not installed or the model is not
        registered: a missing estimate is not a successful measurement.
        """
        result = self._estimate(
            model_name, prompt_tokens, completion_tokens, duration_s,
            provider, electricity_mix_zone)
        energy_j = getattr(result, "energy_j", None)
        if energy_j is None:
            return None
        notes = tuple(getattr(result, "notes", []) or ())
        return EnergyQuantity(
            joules=float(energy_j),
            kind=EnergyKind.MODELLED,
            method=self.method,
            domain=self.domain,
            uncertainty_j=None,
            inputs=("model_name", "prompt_tokens", "completion_tokens",
                    "duration_s", "provider"),
            notes=(
                "modelled estimate from EcoLogits (datasheet-based, not a "
                "direct measurement; accuracy of the model not attributed "
                "without independent replication)",
                f"provider={provider}",
                *notes,
            ),
        )