# -*- coding: utf-8 -*-
"""Sampler Protocol — minimal interface for sample acquisition."""
from __future__ import annotations

from typing import Protocol, Optional, List, Dict, Any


class SamplerProtocol(Protocol):
    """Interfaccia minima per l'acquisizione di campioni di misura.
    
    Placeholder per la separazione futura della responsabilità di campionamento
    temporale e sincronizzazione.
    """
    
    @property
    def available(self) -> bool:
        """True se il sampler è accessibile."""
        ...
    
    def start(self) -> None:
        """Avvia l'acquisizione di campioni."""
        ...
    
    def stop(self) -> None:
        """Ferma l'acquisizione di campioni."""
        ...
    
    def read_samples(self) -> List[Dict[str, Any]]:
        """Restituisce i campioni acquisiti."""
        ...
    
    def close(self) -> None:
        """Chiude le risorse del sampler."""
        ...
