# -*- coding: utf-8 -*-
"""Background Monitor Protocol — minimal interface for background load monitoring."""
from __future__ import annotations

from typing import Protocol, Optional, Dict, Any


class BackgroundMonitorProtocol(Protocol):
    """Interfaccia minima per il monitoraggio del carico di background.
    
    Placeholder per la separazione futura della responsabilità di rilevamento
    del carico di sistema esterno alla misura.
    """
    
    @property
    def available(self) -> bool:
        """True se il monitor di background è accessibile."""
        ...
    
    def is_background_load(self) -> bool:
        """True se il sistema è sotto carico di background."""
        ...
    
    def close(self) -> None:
        """Chiude le risorse del monitor."""
        ...
