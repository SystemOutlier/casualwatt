"""CasualWatt v2 scientific domain and application layer."""
from .adapters import (
    AmdAdlEnergySource, AmdgpuHwmonEnergySource, AmdSmiEnergySource,
    EnergySourceUnavailable, LinuxRAPLEnergySource, NvidiaDcgmEnergySource,
    NvidiaNVMLEnergySource, UnsupportedEnergyPlatform, WindowsEMIEnergySource,
    WindowsPawnIOEnergySource, create_energy_source,
)
from .capability import CapabilityDescriptor, build_capability_matrix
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
from .ports import BaselineProvider, Clock, EnergySource, InferenceBackend, WorkloadObserver
from .service import MeasurementRequest, MeasurementService
from .runner import MeasurementRunner
from .storage import CanonicalRunStore, RunManifest
from .export import RESULT_CSV_COLUMNS, measurement_results_csv
from .validation import CounterInterval, SourceComparison, compare_counter_intervals
from .evaluation import EvaluationOutcome, EvaluationRecord, EvaluationSummary, summarize_evaluations
from .observation import ProcessTreeSnapshot, ProcessTreeUsageObserver
from .workload import WorkloadLifecycleAdapter, WorkloadLifecycleError, WorkloadStageFailure
from .cli import OllamaInference, main as cli_main
from .inference import OllamaBackend
from .scoring import ExactMatchScorer, RobustAnswerScorer, ScoreResult
from .cloud import (
    AnalyticalCloudEstimator, AnalyticalParams, EcoloCloudEstimator,
    NetworkEnergyEstimator, NetworkParams,
)
from .harness import HarnessUnavailable, LMEvaluationHarnessBackend
from .attribution import allocate_by_cpu_busy_time
from .derivation import (
    energy_per_correct_answer_j, energy_per_output_token_j,
    energy_per_total_token_j, kwh_per_million_tokens, tokens_per_joule,
)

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
    "allocate_by_cpu_busy_time", "energy_per_correct_answer_j",
    "energy_per_output_token_j", "energy_per_total_token_j",
    "kwh_per_million_tokens", "tokens_per_joule",
    "WindowsPawnIOEnergySource", "NvidiaNVMLEnergySource", "AmdSmiEnergySource",
    "AmdAdlEnergySource", "AmdgpuHwmonEnergySource", "NvidiaDcgmEnergySource",
    "CapabilityDescriptor", "build_capability_matrix",
    "OllamaBackend", "ExactMatchScorer", "RobustAnswerScorer", "ScoreResult",
    "InferenceBackend",
    "AnalyticalCloudEstimator", "AnalyticalParams", "EcoloCloudEstimator",
    "NetworkEnergyEstimator", "NetworkParams",
    "LMEvaluationHarnessBackend", "HarnessUnavailable",
]
