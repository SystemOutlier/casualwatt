"""Cloud/Modelled energy bounded context (Fase G, ADR-011/017).

Every estimator here produces ``EnergyKind.MODELLED`` quantities with explicit
assumptions, version, parameters, source and uncertainty. Cloud server, network
and local client energy are **separate boundaries**: never summed without
declaring the boundary. No paper accuracy is attributed without replication.
"""
from .analytical import AnalyticalCloudEstimator, AnalyticalParams
from .ecologits import EcoloCloudEstimator
from .network import NetworkEnergyEstimator, NetworkParams

__all__ = [
    "AnalyticalCloudEstimator", "AnalyticalParams",
    "EcoloCloudEstimator",
    "NetworkEnergyEstimator", "NetworkParams",
]