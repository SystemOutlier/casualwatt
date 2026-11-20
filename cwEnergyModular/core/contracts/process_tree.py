# -*- coding: utf-8 -*-
"""Process Tree Protocol — minimal interface for process monitoring."""
from __future__ import annotations

from typing import Protocol, Optional, List, Dict, Any


class ProcessTreeProtocol(Protocol):
    """Interfaccia minima per il monitoraggio dell'albero dei processi.
    
    Placeholder per la separazione futura della responsabilità di lettura
    dei processi attivi durante una misura.
    """
    
    @property
    def available(self) -> bool:
        """True se il provider di processi è accessibile."""
        ...
    
    def read_process_table(self) -> List[Dict[str, Any]]:
        """Restituisce la tabella dei processi attivi."""
        ...
    
    def close(self) -> None:
        """Chiude le risorse del provider."""
        ...
