"""Lazy, explicit platform adapter selection for architecture v2."""
from __future__ import annotations

from importlib import import_module
from platform import system
from time import monotonic
from typing import Callable

from ..ports import EnergySource
from .linux_rapl import LinuxRAPLEnergySource
from .windows_emi import WindowsEMIEnergySource


class UnsupportedEnergyPlatform(RuntimeError):
    """No v2 hardware adapter is defined for the requested operating system."""


def _load_backend(module_leaf: str, class_name: str):
    """Import legacy hardware backend lazily, without probing on module import."""
    candidates = (
        f"cwEnergyModular.energy.{module_leaf}",
        f"energy.{module_leaf}",
    )
    last_error = None
    for module_name in candidates:
        try:
            module = import_module(module_name)
            return getattr(module, class_name)
        except ModuleNotFoundError as exc:
            # Do not mask a missing dependency inside a found backend module.
            if exc.name != module_name and not module_name.startswith(f"{exc.name}."):
                raise
            last_error = exc
    raise ImportError(f"Could not import legacy backend {module_leaf}") from last_error


def create_energy_source(
    *,
    platform_name: str | None = None,
    windows_backend_factory: Callable[[], object] | None = None,
    linux_backend_factory: Callable[[], object] | None = None,
    clock: Callable[[], float] = monotonic,
) -> EnergySource:
    """Create the platform source; construction is explicit and lazy.

    Backend factories are injectable for deterministic contract tests. The
    function never falls back to another sensor or invents a zero reading.
    """
    os_name = (platform_name or system()).strip().casefold()
    if os_name == "windows":
        factory = windows_backend_factory
        if factory is None:
            backend_type = _load_backend("emi_backend", "EMICounterBackend")
            factory = lambda: backend_type(auto_open=True)
        return WindowsEMIEnergySource(factory(), clock=clock)
    if os_name == "linux":
        factory = linux_backend_factory
        if factory is None:
            backend_type = _load_backend("rapl_backend", "RAPLBackend")
            factory = backend_type
        return LinuxRAPLEnergySource(factory(), clock=clock)
    raise UnsupportedEnergyPlatform(
        f"No energy source adapter configured for OS '{platform_name or os_name}'"
    )
