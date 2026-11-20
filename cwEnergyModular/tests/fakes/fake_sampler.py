# -*- coding: utf-8 -*-
"""Fake sampler implementing SamplerProtocol deterministically."""
from __future__ import annotations

from typing import Any, List, Optional

from core.contracts.sampler import SamplerProtocol

# SystemSample viene oggi da energy/energy_session.py. Il fake lo importa per
# restare allineato al tipo reale che il chiamante di produzione riceve;
# quando il sampler verra' separato l'import si sposta su core/models/.
from energy.energy_session import SystemSample


class FakeSampler:
    """Fake deterministico per SamplerProtocol, usato nei test DI.

    I campioni sono iniettati dal costruttore: il fake non avvia thread,
    non legge contatori e non dipende dall'orologio. ``samples_between``
    filtra per ``t`` senza interpolare ai bordi -- l'interpolazione e'
    responsabilita' del sampler reale (energy/energy_session.py:1452) e
    qui non e' sotto test.
    """

    def __init__(self, samples: Optional[List[SystemSample]] = None) -> None:
        self._samples: List[SystemSample] = list(samples or [])
        self._running = False
        self.call_log: List[str] = []
        self.closed = False

    @property
    def running(self) -> bool:
        """True se il thread di campionamento e' attivo."""
        return self._running

    def start(self) -> None:
        """Avvia il campionamento (idempotente nel fake)."""
        self.call_log.append("start")
        self._running = True

    def stop(self) -> None:
        """Ferma il campionamento senza chiudere le risorse."""
        self.call_log.append("stop")
        self._running = False

    def close(self) -> None:
        """Chiusura definitiva: ferma e marca il fake come chiuso."""
        self.call_log.append("close")
        self._running = False
        self.closed = True

    def samples_between(self, t_start: float, t_end: float) -> List[SystemSample]:
        """Campioni con ``t_start <= t <= t_end``, senza interpolazione."""
        self.call_log.append("samples_between")
        return [s for s in self._samples if t_start <= s.t <= t_end]