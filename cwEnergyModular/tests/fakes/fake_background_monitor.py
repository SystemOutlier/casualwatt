# -*- coding: utf-8 -*-
"""Fake background monitor implementing BackgroundMonitorProtocol."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from core.contracts.background_monitor import BackgroundMonitorProtocol


class FakeBackgroundMonitor:
    """Fake deterministico per BackgroundMonitorProtocol, usato nei test DI.

    Lo stato è controllato dal test: il fake non avvia thread, non campiona
    CPU reale e non dipende dall'orologio. Tutti i metodi registrano la
    chiamata in ``call_log`` per verificare la delega.
    """

    def __init__(
        self,
        verdict: str = "stable",
        diff: Optional[List[str]] = None,
        global_verdict: Optional[str] = None,
    ) -> None:
        self._verdict = verdict
        self._diff: List[str] = list(diff or [])
        self._global_verdict = global_verdict or verdict
        self.block_verdicts: List[Dict[str, Any]] = []
        self.samples: List[Dict[str, Any]] = []
        self.reference_signature: Optional[Dict[str, Any]] = None
        self.errors: List[str] = []
        self.call_log: List[str] = []
        self.should_raise_on: Optional[str] = None

    def _maybe_raise(self, method_name: str) -> None:
        if self.should_raise_on == method_name:
                self.call_log.append(method_name)
                raise RuntimeError(f"Fake {method_name} raised intentionally")

    def sample_pre(self) -> Dict[str, Any]:
        """Campione pre: firma sintetica con kind='pre'."""
        self._maybe_raise("sample_pre")
        self.call_log.append("sample_pre")
        sig: Dict[str, Any] = {
                "kind": "pre",
                "cpu_total_mean_pct": 5.0,
                "processes": [],
        }
        self.samples.append(sig)
        if self.reference_signature is None:
                self.reference_signature = sig
        return sig

    def sample_post(self) -> Dict[str, Any]:
        """Campione post: firma sintetica con kind='post'."""
        self._maybe_raise("sample_post")
        self.call_log.append("sample_post")
        sig: Dict[str, Any] = {
                "kind": "post",
                "cpu_total_mean_pct": 5.0,
                "processes": [],
        }
        self.samples.append(sig)
        return sig

    def evaluate_local(
        self,
        pre_sig: Dict[str, Any],
        post_sig: Dict[str, Any],
        cpu_tolerance_pct: float = 5.0,
        power_tolerance_w: Optional[float] = None,
        ) -> Tuple[str, List[str]]:
        """Confronto locale: firme uguali -> verdetto iniettato."""
        self._maybe_raise("evaluate_local")
        self.call_log.append("evaluate_local")
        if pre_sig is None or post_sig is None:
                return ("insufficient_data", ["campione pre o post mancante"])
        if pre_sig == post_sig:
                return (self._verdict, list(self._diff))
        return ("unstable", ["firma cambiata fra pre e post"])

    def evaluate_global(
        self,
        cpu_tolerance_pct: float = 5.0,
        power_tolerance_w: Optional[float] = None,
        ) -> Tuple[str, List[str]]:
        """Confronto globale: verdetto iniettato, con i rami mancanti."""
        self._maybe_raise("evaluate_global")
        self.call_log.append("evaluate_global")
        if self.reference_signature is None:
                return ("insufficient_data", ["nessun campione di riferimento"])
        if not self.samples:
                return ("insufficient_data", ["nessun campione raccolto"])
        return (self._global_verdict, list(self._diff))

    def record_block_verdict(
        self,
        block_id: str,
        local_verdict: str,
        local_diff: List[str],
        global_verdict: str,
        global_diff: List[str],
        overhead_s: float = 0.0,
        ) -> None:
        """Registra il verdetto del blocco in block_verdicts."""
        self._maybe_raise("record_block_verdict")
        self.call_log.append("record_block_verdict")
        self.block_verdicts.append({
                "block_id": block_id,
                "local_verdict": local_verdict,
                "local_diff": local_diff,
                "global_verdict": global_verdict,
                "global_diff": global_diff,
                "overhead_s": overhead_s,
        })

    def to_notes_string(self) -> str:
        """Riepilogo breve nel formato della produzione."""
        self._maybe_raise("to_notes_string")
        self.call_log.append("to_notes_string")
        state = {
                "background_monitor": {
                    "samples_collected": len(self.samples),
                    "reference_available": self.reference_signature is not None,
                }
        }
        return f"background_monitor:{json.dumps(state, ensure_ascii=False)}"

    def reset(self) -> None:
        """Resetta lo stato per un nuovo run."""
        self._maybe_raise("reset")
        self.call_log.append("reset")
        self.samples.clear()
        self.block_verdicts.clear()
        self.errors.clear()
        self.reference_signature = None