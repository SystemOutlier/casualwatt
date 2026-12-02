# -*- coding: utf-8 -*-
"""
energy/ — Sottosistema di misura e stima energetica di CasualWatt.

Regola della specifica (sezione 16): dentro questa cartella si usano SOLO
import relativi (es. ``from .energy_session import SESSION``).
"""
from importlib import import_module

__all__ = ["SESSION", "EnergySession", "SystemSample"]


def __getattr__(name):
    """Load legacy session state only when a caller requests it explicitly."""
    if name in __all__:
        energy_session = import_module(".energy_session", __name__)
        return getattr(energy_session, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
