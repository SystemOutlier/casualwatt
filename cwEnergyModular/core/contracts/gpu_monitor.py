# -*- coding: utf-8 -*-
"""GPU Monitor Protocol — minimal interface for GPU energy monitors."""
from __future__ import annotations

from typing import Protocol, Optional, List, Tuple


class GpuMonitorProtocol(Protocol):
    """Interfaccia minima per monitor GPU (NVML, AMD SMI).
    
    I metodi qui dichiarati sono l'intersezione minima effettivamente usata da
    EnergySession (cwEnergyModular/energy/energy_session.py) sul proprio _gpu.
    Nessun metodo aggiuntivo oltre a quelli realmente invocati.
    """
    
    @property
    def available(self) -> bool:
        """True se il monitor GPU è accessibile e funzionante."""
        ...
    
    @property
    def energy_counter(self) -> bool:
        """True se il contatore energetico GPU è attivo."""
        ...
    
    @property
    def backend(self) -> str:
        """Backend in uso: 'nvml' | 'amdsmi' | 'none'."""
        ...
    
    @property
    def index(self) -> Optional[int]:
        """Indice del device selezionato, o None se non dichiarato."""
        ...
    
    @property
    def device_selection(self) -> Optional[object]:
        """Selezione del device (attributo del monitor, non finisce nel CSV)."""
        ...
    
    @property
    def name(self) -> Optional[str]:
        """Nome del device GPU."""
        ...
    
    @property
    def error(self) -> Optional[str]:
        """Ultimo errore del monitor, se presente."""
        ...
    
    def read(self) -> Tuple[Optional[float], Optional[float]]:
        """Legge potenza e energia istantanee.
        
        Returns:
            (gpu_w, gpu_u) oppure (None, None).
        """
        ...
    
    def read_energy(self) -> Tuple[Optional[float], Optional[float]]:
        """Legge energia cumulata e timestamp.
        
        Returns:
            (gpu_mj, gpu_ts) oppure (None, None).
        """
        ...
    
    def shutdown(self) -> None:
        """Chiude il monitor e rilascia le risorse."""
        ...
    
    def get_uuid(self) -> Optional[str]:
        """UUID del device (identità hardware per calibrazione)."""
        ...
    
    def get_amd_uuid(self) -> Optional[str]:
        """UUID AMD del device."""
        ...
    
    def get_bdf(self) -> Optional[str]:
        """Bus/Device/Function del device."""
        ...
