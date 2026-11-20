# -*- coding: utf-8 -*-
"""Sampler Protocol — interface for the temporal sampling responsibility."""
from __future__ import annotations

from typing import Any, List, Protocol

# Nota sui tipi: SystemSample e' definita oggi in energy/energy_session.py
# (:742). core/ non importa da energy/ (la dipendenza corretta va nel verso
# opposto), quindi il ritorno e' un tipo strutturale e la docstring nomina il
# tipo concreto con il suo ancoraggio. Quando il sampler verra' separato dal
# modulo della sessione, il modello si spostera' in core/models/ e questo
# modulo lo importera' senza cambiare le firme.


class SamplerProtocol(Protocol):
    """Interfaccia per il campionamento temporale dei campioni di sistema.

    I metodi qui dichiarati sono quelli che i chiamanti usano oggi su
    EnergySession (energy/energy_session.py:830): ``start``/``stop``/``close``
    per il ciclo di vita del thread, ``samples_between`` chiamato da
    energy/local_energy.py:383, e la proprieta' ``running`` letta da
    benchmark_v4.py:2657 e benchmark_unified.py:1006.
    Nessun metodo aggiuntivo oltre a quelli realmente invocati.
    """

    @property
    def running(self) -> bool:
        """True se il thread di campionamento e' attivo."""
        ...

    def start(self) -> None:
        """Avvia il thread di campionamento.

        Allinea la base del contatore di potenza al momento dell'avvio e
        svuota lo storico: chiamare start due volte non avvia due thread.
        """
        ...

    def stop(self) -> None:
        """Ferma il thread di campionamento.

        NON chiude il contatore ne' la GPU (spec 6): restano aperti per
        calibrazioni e inferenze successive. Join entro 5 s (spec 7).
        """
        ...

    def close(self) -> None:
        """Chiusura definitiva e unica delle risorse hardware.

        Ferma il sampler, chiude il device del contatore e fa shutdown del
        monitor GPU. Idempotente.
        """
        ...

    def samples_between(self, t_start: float, t_end: float) -> List[Any]:
        """Campioni con interpolazione lineare ai bordi della finestra.

        Restituisce ``List[SystemSample]`` (energy/energy_session.py:742).
        """
        ...
