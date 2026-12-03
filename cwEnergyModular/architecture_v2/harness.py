"""LM Evaluation Harness (EleutherAI) adapter (Fase F.2, ADR-018).

Wraps EleutherAI ``lm_eval`` as an ``InferenceBackend``. The harness is a
**benchmark/scoring adapter**, not an energy meter: it runs a bounded task set
and returns a normalized outcome. Lazy import: ``lm_eval`` is optional and its
absence is an explicit unavailable state, never a fabricated result.
"""
from __future__ import annotations

from typing import Callable

from .ports import InferenceBackend

__all__ = ["LMEvaluationHarnessBackend", "HarnessUnavailable"]


class HarnessUnavailable(RuntimeError):
    """lm_eval is not installed or the harness cannot run the requested task."""


class LMEvaluationHarnessBackend(InferenceBackend):
    """Run one bounded task through EleutherAI LM Evaluation Harness.

    The adapter delegates to ``lm_eval`` (or an injected callable for tests) and
    normalizes the outcome to the ``InferenceBackend`` shape: ``text``,
    ``prompt_tokens``, ``completion_tokens``, ``latency_s``, ``raw``.
    """

    def __init__(self, *, runner: Callable[..., object] | None = None):
        self._runner = runner

    def _default_runner(self, model, prompt, num_predict):
        try:
            import lm_eval  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            raise HarnessUnavailable(
                f"lm_eval not installed: {type(exc).__name__}: {exc}") from exc
        raise HarnessUnavailable(
            "default lm_eval runner not wired; inject a runner callable for "
            "the concrete harness integration (no fabricated result)")

    def run(
        self, *, model: str, prompt: str, temperature: float, num_predict: int,
    ) -> dict[str, object]:
        """Run the harness and return a normalized outcome.

        Token counts are the harness/runtime's own; never estimated. An
        unavailable harness raises ``HarnessUnavailable`` (not a zero result).
        """
        runner = self._runner or self._default_runner
        result = runner(model, prompt, num_predict)
        if isinstance(result, dict):
            return {
                "text": result.get("text", ""),
                "prompt_tokens": int(result.get("prompt_tokens") or 0),
                "completion_tokens": int(result.get("completion_tokens") or 0),
                "latency_s": result.get("latency_s"),
                "raw": result,
            }
        return {
            "text": str(result),
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "latency_s": None,
            "raw": {"result": result},
        }