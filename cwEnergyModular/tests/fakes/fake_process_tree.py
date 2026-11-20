# -*- coding: utf-8 -*-
"""Fake process tree implementing ProcessTreeProtocol deterministically."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

from core.contracts.process_tree import ProcessTreeProtocol

# I tipi di dominio vengono oggi da energy/worker_tree.py. Il fake li importa
# per restare allineato ai tipi reali che il chiamante di produzione riceve;
# quando worker_tree verra' modularizzato l'import si sposta su core/models/
# e questo file non cambia firme.
from energy.worker_tree import ProcInfo, WorkerDelta, WorkerProc


def _norm(name: str) -> str:
    """Nome confrontabile: minuscolo e senza estensione .exe."""
    n = (name or "").strip().lower()
    return n[:-4] if n.endswith(".exe") else n


class FakeProcessTree:
    """Fake deterministico per ProcessTreeProtocol, usato nei test DI.

    La tabella dei processi e i tempi CPU sono iniettati dal costruttore,
    quindi il fake non tocca il sistema e non dipende dall'orologio.
    L'albero e il delta ricalcano le regole di energy/worker_tree.py
    (radici per nome piu' discendenti ricorsivi; nato conta da zero; perso
    dichiara worker_exit_in_window) perche' quelle regole sono il contratto,
    non un dettaglio implementativo.
    """

    def __init__(
        self,
        table: Optional[Iterable[ProcInfo]] = None,
        cpu_times: Optional[Dict[int, Any]] = None,
    ) -> None:
        self._table: List[ProcInfo] = list(table or [])
        # pid -> (create_time, cpu_seconds) oppure pid -> cpu_seconds
        self._cpu_times: Dict[int, Any] = dict(cpu_times or {})
        self.call_log: List[str] = []
        self.closed = False

    def read_process_table(
        self, process_iter: Optional[object] = None
    ) -> List[ProcInfo]:
        """Istantanea della tabella processi.

        Con ``process_iter`` il fake costruisce le righe con la stessa regola
        di parsing della produzione; senza, restituisce la tabella iniettata.
        """
        self.call_log.append("read_process_table")
        if process_iter is None:
            return list(self._table)
        out: List[ProcInfo] = []
        for p in process_iter(["pid", "ppid", "name", "create_time"]):
            info = getattr(p, "info", None) or {}
            try:
                out.append(ProcInfo(
                    pid=int(info["pid"]),
                    ppid=int(info.get("ppid") or 0),
                    name=str(info.get("name") or ""),
                    create_time=float(info.get("create_time") or 0.0),
                ))
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def build_worker_tree(
        self,
        procs: Iterable[ProcInfo],
        root_names: Sequence[str],
        runner_names: Sequence[str] = (),
    ) -> List[WorkerProc]:
        """Radici per nome piu' tutti i discendenti ricorsivi."""
        self.call_log.append("build_worker_tree")
        rows = list(procs)
        roots_norm = {_norm(n) for n in root_names}
        children: Dict[int, List[ProcInfo]] = {}
        roots: List[ProcInfo] = []
        for p in rows:
            children.setdefault(p.ppid, []).append(p)
            if _norm(p.name) in roots_norm:
                roots.append(p)
        tree: Dict[int, WorkerProc] = {}
        stack = list(roots)
        while stack:
            p = stack.pop()
            if p.pid in tree:
                continue
            tree[p.pid] = WorkerProc(p.pid, p.create_time, p.name)
            stack.extend(children.get(p.pid, ()))
        return sorted(tree.values(), key=lambda w: w.pid)

    def stray_runners(
        self,
        procs: Iterable[ProcInfo],
        tree: Iterable[WorkerProc],
        runner_names: Sequence[str],
    ) -> List[WorkerProc]:
        """Runner che esistono ma non discendono da una radice."""
        self.call_log.append("stray_runners")
        runner_norm = {_norm(n) for n in runner_names}
        in_tree = {w.pid for w in tree}
        return [
            WorkerProc(p.pid, p.create_time, p.name)
            for p in procs
            if _norm(p.name) in runner_norm and p.pid not in in_tree
        ]

    def read_worker_cpu_times(
        self,
        procs: Iterable[WorkerProc],
        process_factory: Optional[object] = None,
    ) -> Dict[WorkerProc, float]:
        """cpu_times per identita', con il ricontrollo di create_time."""
        self.call_log.append("read_worker_cpu_times")
        out: Dict[WorkerProc, float] = {}
        for wp in procs:
            if process_factory is None:
                entry = self._cpu_times.get(wp.pid)
                if entry is None:
                    continue
                if isinstance(entry, tuple):
                    create_time, cpu_s = entry
                    if wp.create_time and abs(create_time - wp.create_time) > 0.05:
                        continue
                else:
                    cpu_s = entry
                out[wp] = float(cpu_s)
                continue
            try:
                pr = process_factory(wp.pid)
                create_time = float(pr.create_time())
                if wp.create_time and abs(create_time - wp.create_time) > 0.05:
                    continue
                t = pr.cpu_times()
                out[wp] = float(t.user + t.system)
            except (ValueError, OSError):
                continue
        return out

    def worker_cpu_delta(
        self, start: Dict[WorkerProc, float], end: Dict[WorkerProc, float]
    ) -> WorkerDelta:
        """Delta CPU fra i due bordi, con le perdite dichiarate."""
        self.call_log.append("worker_cpu_delta")
        delta = 0.0
        born: List[WorkerProc] = []
        for wp, end_s in end.items():
            start_s = start.get(wp)
            if start_s is None:
                born.append(wp)
                delta += max(float(end_s), 0.0)
            else:
                delta += max(float(end_s) - float(start_s), 0.0)
        lost = [wp for wp in start if wp not in end]
        reused = tuple(sorted(
            {wp.pid for wp in lost} & {wp.pid for wp in born}
        ))
        return WorkerDelta(
            d_ollama=delta,
            worker_exit_in_window=bool(lost),
            born=tuple(sorted(born, key=lambda w: w.pid)),
            lost=tuple(sorted(lost, key=lambda w: w.pid)),
            reused_pids=reused,
        )

    def close(self) -> None:
        """Chiude le risorse del provider."""
        self.call_log.append("close")
        self.closed = True