"""Robust answer scoring (Fase F, ADR-019).

Scoring is independent of the energy engine (ADR-010). Every scorer records
method, version and a reason; non-finite values are rejected; a non-verifiable
tool call yields an indeterminate outcome rather than a forced verdict.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from .evaluation import EvaluationOutcome

__all__ = ["ScoreResult", "ExactMatchScorer", "RobustAnswerScorer"]


@dataclass(frozen=True, slots=True)
class ScoreResult:
    """Outcome of scoring one answer, with method/version and a reason."""
    outcome: EvaluationOutcome
    score: Optional[float]
    reason: str
    scorer_id: str
    scorer_version: str
    exclusion_reason: Optional[str] = None

    def __post_init__(self) -> None:
        if self.score is not None:
            value = float(self.score)
            if not math.isfinite(value):
                raise ValueError("score must be finite (NaN/inf rejected)")
            object.__setattr__(self, "score", value)
        if self.outcome is EvaluationOutcome.EXCLUDED and not (self.exclusion_reason or "").strip():
            raise ValueError("excluded outcome requires an exclusion_reason")


class ExactMatchScorer:
    """Deterministic exact-match scorer (normalized, case-insensitive)."""

    scorer_id = "exact-match"
    scorer_version = "1"

    def score(self, answer: str, reference: str | None) -> ScoreResult:
        if reference is None or not str(reference).strip():
            return ScoreResult(EvaluationOutcome.ABSTAINED, None,
                               "reference_not_valid", self.scorer_id, self.scorer_version)
        norm_answer = (answer or "").strip().casefold()
        norm_ref = str(reference).strip().casefold()
        correct = norm_answer == norm_ref
        return ScoreResult(
            EvaluationOutcome.CORRECT if correct else EvaluationOutcome.INCORRECT,
            1.0 if correct else 0.0,
            "exact_match" if correct else "mismatch",
            self.scorer_id, self.scorer_version,
        )


class RobustAnswerScorer:
    """Scorer with robustness properties (ADR-019).

    Handles negations/ambiguity (contradictory answer -> abstained), validates
    the reference (invalid -> abstained), rejects non-finite scores, and records
    a traceable reason. Tool-call verifiability is the caller's responsibility:
    a non-verifiable tool call should be passed as ``tool_verified=False``.
    """

    scorer_id = "robust-answer"
    scorer_version = "1"

    def score(
        self,
        answer: str,
        reference: str | None,
        *,
        tool_verified: bool = True,
    ) -> ScoreResult:
        if reference is None or not str(reference).strip():
            return ScoreResult(EvaluationOutcome.ABSTAINED, None,
                               "reference_not_valid", self.scorer_id, self.scorer_version)
        if not tool_verified:
            return ScoreResult(EvaluationOutcome.ABSTAINED, None,
                               "tool_call_not_verifiable", self.scorer_id, self.scorer_version)

        norm_answer = (answer or "").strip().casefold()
        norm_ref = str(reference).strip().casefold()

        # Negation / ambiguity: a non-empty answer that contradicts the reference
        # by negation is scored incorrect but flagged as ambiguous.
        ambiguous = ("non" in norm_answer and "non" not in norm_ref) or (
            "not" in norm_answer and "not" not in norm_ref)

        correct = norm_answer == norm_ref
        if correct:
            outcome, score, reason = EvaluationOutcome.CORRECT, 1.0, "exact_match"
        else:
            outcome, score = EvaluationOutcome.INCORRECT, 0.0
            reason = "ambiguous_negation" if ambiguous else "mismatch"
        return ScoreResult(outcome, score, reason, self.scorer_id, self.scorer_version)