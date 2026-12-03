"""CasualWatt v2 scientific domain and application layer."""
from .adapters import (
    EnergySourceUnavailable, LinuxRAPLEnergySource, UnsupportedEnergyPlatform,
    WindowsEMIEnergySource, create_energy_source,
)
from .acquisition import (
    AdaptiveBaselineWindowCollector, AdaptiveWindowConfig,
    CumulativeCounterPowerSampler, WindowAcquisition,
)
from .baseline import (
    BaselineAnalysis, BaselineProtocolConfig, BaselineWindow,
    PowerObservation, SessionBaselineAnalyzer,
)
from .baseline_session import (
    BaselineSessionResult, BaselineSessionState, BaselineSessionWorkflow,
)
from .domain import (
    Attribution, BaselineAnalysisEvidence, BaselineSample, BaselineSessionEvidence,
    BaselineSnapshot, BaselineWindowEvidence, EnergyKind, EnergyQuantity, EnergyReading,
    MeasurementResult, MeasurementStatus, TimeInterval, WorkloadUsage, WorkloadUsageStatus,
)
from .ports import BaselineProvider, Clock, EnergySource, WorkloadObserver
from .service import MeasurementRequest, MeasurementService
from .runner import MeasurementRunner
from .storage import CanonicalRunStore, RunManifest
from .export import RESULT_CSV_COLUMNS, measurement_results_csv
from .validation import CounterInterval, SourceComparison, compare_counter_intervals
from .evaluation import EvaluationOutcome, EvaluationRecord, EvaluationSummary, summarize_evaluations
from .observation import ProcessTreeSnapshot, ProcessTreeUsageObserver
from .workload import WorkloadLifecycleAdapter, WorkloadLifecycleError, WorkloadStageFailure
from .cli import OllamaInference, main as cli_main

__all__ = [
    "Attribution", "BaselineSnapshot", "BaselineSample", "BaselineWindowEvidence",
    "BaselineAnalysisEvidence", "BaselineSessionEvidence", "EnergyKind", "EnergyQuantity",
    "EnergyReading", "MeasurementResult", "MeasurementStatus", "TimeInterval",
    "WorkloadUsage", "BaselineProvider", "Clock", "EnergySource",
    "WorkloadUsageStatus",
    "WorkloadObserver", "MeasurementRequest", "MeasurementService", "MeasurementRunner",
    "CanonicalRunStore", "RunManifest",
    "RESULT_CSV_COLUMNS", "measurement_results_csv",
    "CounterInterval", "SourceComparison", "compare_counter_intervals",
    "EvaluationOutcome", "EvaluationRecord", "EvaluationSummary", "summarize_evaluations",
    "BaselineAnalysis", "BaselineProtocolConfig", "BaselineWindow",
    "PowerObservation", "SessionBaselineAnalyzer",
    "AdaptiveBaselineWindowCollector", "AdaptiveWindowConfig",
    "CumulativeCounterPowerSampler", "WindowAcquisition",
    "BaselineSessionResult", "BaselineSessionState", "BaselineSessionWorkflow",
    "EnergySourceUnavailable", "LinuxRAPLEnergySource",
    "UnsupportedEnergyPlatform", "WindowsEMIEnergySource",
    "create_energy_source",
    "WorkloadLifecycleAdapter", "WorkloadLifecycleError", "WorkloadStageFailure",
    "ProcessTreeSnapshot", "ProcessTreeUsageObserver",
    "OllamaInference", "cli_main",
]
