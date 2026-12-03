"""Pure per-token and per-task energy derivation (Fase D, no hardware deps).

These are the canonical estimands, not direct measurements. Every function is a
pure formula with explicit denominator handling: a missing denominator yields
``None`` (never a zero invented), matching the legacy ``benchmark_unified.py``
behavior for numeric equivalence.
"""
from __future__ import annotations

from .domain import EnergyKind, EnergyQuantity

__all__ = [
    "energy_per_total_token_j",
    "energy_per_output_token_j",
    "tokens_per_joule",
    "kwh_per_million_tokens",
    "energy_per_correct_answer_j",
]


def _finite(value: float | None) -> float | None:
    if value is None:
        return None
    v = float(value)
    return v if v == v and abs(v) != float("inf") else None


def energy_per_total_token_j(energy_j: float | None, total_tokens: int | None) -> float | None:
    """J per token over all tokens (input + output).

    Formula: ``round(energy_j / total_tokens, 9)``. Returns ``None`` when energy
    is not available (caller decides N/A vs empty) or ``total_tokens <= 0``.
    """
    energy = _finite(energy_j)
    if energy is None or total_tokens is None or total_tokens <= 0:
        return None
    return round(energy / total_tokens, 9)


def energy_per_output_token_j(energy_j: float | None, output_tokens: int | None) -> float | None:
    """J per output token.

    Formula: ``round(energy_j / output_tokens, 9)``. ``None`` when energy is
    missing or ``output_tokens <= 0``.
    """
    energy = _finite(energy_j)
    if energy is None or output_tokens is None or output_tokens <= 0:
        return None
    return round(energy / output_tokens, 9)


def tokens_per_joule(energy_j: float | None, total_tokens: int | None) -> float | None:
    """Reciprocal of ``energy_per_total_token_j``: tokens per joule.

    Formula: ``round(total_tokens / energy_j, 9)`` when ``energy_j > 0``.
    ``None`` when energy is missing/non-positive or tokens missing.
    """
    energy = _finite(energy_j)
    if energy is None or energy <= 0 or total_tokens is None or total_tokens <= 0:
        return None
    return round(total_tokens / energy, 9)


def kwh_per_million_tokens(energy_j: float | None, total_tokens: int | None) -> float | None:
    """kWh per million tokens.

    ``1 kWh = 3.6e6 J``, so ``E_J/(3.6 * total_tokens)`` equals kWh per 1e6
    tokens. Formula: ``round(energy_j / (3.6 * total_tokens), 12)``.
    ``None`` when energy is missing or ``total_tokens <= 0``.
    """
    energy = _finite(energy_j)
    if energy is None or total_tokens is None or total_tokens <= 0:
        return None
    return round(energy / (3.6 * total_tokens), 12)


def energy_per_correct_answer_j(total_energy_j: float | None, n_correct: int | None) -> float | None:
    """Energy per correct answer (ECPC): ``total_energy / n_correct``.

    ``None`` when energy is missing or ``n_correct <= 0`` (no denominator).
    """
    energy = _finite(total_energy_j)
    if energy is None or n_correct is None or n_correct <= 0:
        return None
    return energy / n_correct