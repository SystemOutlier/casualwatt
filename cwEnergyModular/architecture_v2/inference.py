"""Replaceable inference backends (Fase F, ADR-018).

The meter observes the workload; it does not own the model or the runtime. Each
backend implements the ``InferenceBackend`` port and returns a normalized outcome
with token counts, latency and text.
"""
from __future__ import annotations

import os
import time
from typing import Callable

__all__ = ["OllamaBackend", "InferenceOutcome"]

_DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"


class InferenceOutcome(dict):
    """Normalized inference result: text, token counts, latency, raw server JSON."""


class OllamaBackend:
    """Ollama ``/api/generate`` client implementing the ``InferenceBackend`` port.

    Builds the payload directly (no legacy import) and returns the token counts
    and latency the server reports. Non-streaming: one round-trip. Token counts
    are the server's own; they are never estimated (P2.6).
    """

    def __init__(
        self,
        *,
        host: str | None = None,
        timeout_s: float = 120.0,
        num_ctx: int = 8192,
        keep_alive: int = -1,
        poster: Callable[..., object] | None = None,
    ):
        self._host = (host or os.environ.get("OLLAMA_HOST", _DEFAULT_OLLAMA_HOST)).rstrip("/")
        if not self._host.startswith("http"):
            self._host = "http://" + self._host
        self._endpoint = f"{self._host}/api/generate"
        self._timeout_s = timeout_s
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._poster = poster

    def run(
        self, *, model: str, prompt: str, temperature: float, num_predict: int,
    ) -> dict[str, object]:
        """POST one non-streaming generation and return a normalized outcome.

        Returns a dict with ``text``, ``prompt_tokens``, ``completion_tokens``,
        ``latency_s`` and ``raw`` (the server JSON).
        """
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": float(temperature),
                "num_predict": int(num_predict),
                "num_ctx": int(self._num_ctx),
            },
            "keep_alive": int(self._keep_alive),
        }
        started = time.monotonic()
        if self._poster is not None:
            response = self._poster(self._endpoint, json=payload, timeout=self._timeout_s)
        else:
            import requests

            response = requests.post(self._endpoint, json=payload, timeout=self._timeout_s)
        response.raise_for_status()
        data = response.json()
        latency_s = time.monotonic() - started
        return InferenceOutcome(
            text=data.get("response", "") or "",
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            latency_s=latency_s,
            raw=data,
        )