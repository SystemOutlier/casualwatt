# -*- coding: utf-8 -*-
"""Process Tree Protocol — interface for the process-tree responsibility."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Protocol, Sequence

# Nota sui tipi: ProcInfo, WorkerProc e WorkerDelta sono definite oggi in
# energy/worker_tree.py. core/ non importa da energy/ (la dipendenza corretta
# va nel verso opposto), quindi qui parametri e ritorni sono tipi strutturali
# e la docstring nomina il tipo concreto con il suo ancoraggio. Quando
# worker_tree verra' modularizzato, i tre modelli si sposteranno in
# core/models/ e questo modulo li importera' senza cambiare le firme.


class ProcessTreeProtocol(Protocol):
    """Interfaccia per la lettura dell'albero dei processi del motore.

    I metodi qui dichiarati sono quelli che i chiamanti usano oggi sul modulo
    energy/worker_tree.py. In produzione le chiamate passano dal provider
    ``_ProcessTreeProvider`` (energy/energy_session.py:781-826), che risolve
    le funzioni per nome di modulo: energy/energy_session.py (:1086-1087,
    :1101-1104, :1204) per tabella, albero, runner fuori albero e cpu_times, e
    benchmark_v4.py (:1952) / benchmark_unified.py (:1111) per
    ``worker_cpu_delta``, che i runner importano ancora come funzione pura.
    Nessun metodo aggiuntivo oltre a quelli realmente invocati.
    """

    def read_process_table(
        self, process_iter: Optional[object] = None
    ) -> List[Any]:
        """Istantanea (pid, ppid, name, create_time) di tutti i processi.

        Restituisce ``List[ProcInfo]`` (energy/worker_tree.py:37). Con
        ``process_iter`` iniettabile i test costruiscono la tabella a mano;
        un processo che sparisce durante l'enumerazione viene saltato.
        """
        ...

    def build_worker_tree(
        self,
        procs: Iterable[Any],
        root_names: Sequence[str],
        runner_names: Sequence[str] = (),
    ) -> List[Any]:
        """Radici per nome piu' tutti i discendenti ricorsivi.

        Restituisce ``List[WorkerProc]`` (energy/worker_tree.py:47).
        ``runner_names`` non decide l'appartenenza: un runner entra
        nell'albero perche' figlio (diretto o no) di una radice, non perche'
        si chiama ``llama-server``.
        """
        ...

    def stray_runners(
        self,
        procs: Iterable[Any],
        tree: Iterable[Any],
        runner_names: Sequence[str],
    ) -> List[Any]:
        """Runner del modello che esistono ma non discendono da una radice.

        Restituisce ``List[WorkerProc]``: un motore fuori dall'albero e' un
        motore che stiamo misurando senza saperlo, e il run deve dirlo.
        """
        ...

    def read_worker_cpu_times(
        self,
        procs: Iterable[Any],
        process_factory: Optional[object] = None,
    ) -> Dict[Any, float]:
        """cpu_times (user+system) per identita', non per PID.

        Restituisce ``Dict[WorkerProc, float]``. ``create_time`` e'
        ricontrollato alla lettura: se non coincide con quello dell'identita'
        il PID e' stato riusato e la voce NON entra nel dizionario.
        """
        ...

    def worker_cpu_delta(
        self, start: Dict[Any, float], end: Dict[Any, float]
    ) -> Any:
        """Delta CPU dell'albero fra i due bordi, con le perdite dichiarate.

        Restituisce ``WorkerDelta`` (energy/worker_tree.py:56):
        ``d_ollama``, ``worker_exit_in_window``, ``born``, ``lost``,
        ``reused_pids``. Funzione pura: non legge l'orologio ne' lo stato.
        """
        ...
