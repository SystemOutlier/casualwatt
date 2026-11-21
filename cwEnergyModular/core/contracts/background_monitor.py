# -*- coding: utf-8 -*-
"""Background Monitor Protocol — interface for the background-load responsibility."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, Tuple


class BackgroundMonitorProtocol(Protocol):
    """Interfaccia per il monitoraggio del carico di fondo.

    I metodi qui dichiarati sono quelli che i chiamanti usano oggi su
    background_monitor.BackgroundMonitor (:37), istanziato da
    benchmark_v4.py:2716: ``sample_pre`` (:2752), ``sample_post`` (:2858),
    ``evaluate_local`` (:2860), ``evaluate_global`` (:2863),
    ``record_block_verdict`` (:2874), l'attributo ``block_verdicts`` (:2961)
    e ``to_notes_string`` (:3093).
    Nessun metodo aggiuntivo oltre a quelli realmente invocati.

    L'alias ``evaluate_background`` (:190) e' deprecato e resta sulla classe
    concreta per retrocompatibilita' dei test: non entra nel protocollo,
    perche' nessun percorso di produzione lo chiama.
    """

    block_verdicts: List[Dict[str, Any]]
    """Verdetti registrati, uno per blocco (attributo, non metodo)."""

    def sample_pre(self) -> Dict[str, Any]:
        """Campione prima del blocco: firma + CPU totale.

        Raccoglie 3 campioni di CPU totale su 3 secondi e la firma del
        background. Se e' il primo campione, diventa anche il riferimento.
        Restituisce la firma con ``kind="pre"`` aggiunto.
        """
        ...

    def sample_post(self) -> Dict[str, Any]:
        """Campione dopo il blocco: firma + CPU totale.

        Stessa procedura di ``sample_pre()``, con ``kind="post"``. Il
        riferimento non viene aggiornato: resta il primo campione pre.
        """
        ...

    def evaluate_local(
        self,
        pre_sig: Dict[str, Any],
        post_sig: Dict[str, Any],
        cpu_tolerance_pct: float = 5.0,
        power_tolerance_w: Optional[float] = None,
    ) -> Tuple[str, List[str]]:
        """Confronto locale: pre vs post dello stesso blocco.

        Restituisce ``(verdetto, differenze)`` con verdetto nel vocabolario
        chiuso ``stable | unstable | insufficient_data``.
        """
        ...

    def evaluate_global(
        self,
        cpu_tolerance_pct: float = 5.0,
        power_tolerance_w: Optional[float] = None,
    ) -> Tuple[str, List[str]]:
        """Confronto globale: ultimo campione vs riferimento iniziale.

        Restituisce ``(verdetto, differenze)`` con lo stesso vocabolario
        chiuso di ``evaluate_local``.
        """
        ...

    def record_block_verdict(
        self,
        block_id: str,
        local_verdict: str,
        local_diff: List[str],
        global_verdict: str,
        global_diff: List[str],
        overhead_s: float = 0.0,
    ) -> None:
        """Registra i verdetti di un blocco per la serializzazione JSON.

        ``overhead_s`` e' il tempo di campionamento del monitor in secondi:
        il costo dell'osservazione e' dichiarato, non nascosto.
        """
        ...

    def to_notes_string(self) -> str:
        """Riepilogo breve per il campo notes del CSV P5.

        Formato ``background_monitor:{...}``, estraibile dal campo notes
        senza confondersi con le altre note testuali.
        """
        ...

        def reset(self) -> None:
            """Resetta lo stato per un nuovo run.

            Azzera campioni raccolti, riferimento iniziale, verdetti per blocco
            ed errori. Deve essere chiamato prima di ogni nuovo run di misura
            per garantire l'isolamento tra esecuzioni consecutive.
            """
            ...
