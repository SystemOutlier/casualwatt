"""Platform adapters for the v2 measurement ports."""
from .errors import EnergySourceUnavailable
from .factory import UnsupportedEnergyPlatform, create_energy_source
from .gpu import AmdSmiEnergySource, NvidiaNVMLEnergySource
from .gpu_secondary import (
    AmdAdlEnergySource, AmdgpuHwmonEnergySource, NvidiaDcgmEnergySource,
)
from .linux_rapl import LinuxRAPLEnergySource
from .windows_emi import WindowsEMIEnergySource
from .windows_pawnio import WindowsPawnIOEnergySource
from .windows_process_tree import WindowsProcessTreeUsageObserver

__all__ = [
    "EnergySourceUnavailable", "LinuxRAPLEnergySource",
    "WindowsEMIEnergySource", "UnsupportedEnergyPlatform",
    "create_energy_source", "WindowsProcessTreeUsageObserver",
    "WindowsPawnIOEnergySource", "NvidiaNVMLEnergySource", "AmdSmiEnergySource",
    "AmdAdlEnergySource", "AmdgpuHwmonEnergySource", "NvidiaDcgmEnergySource",
]
