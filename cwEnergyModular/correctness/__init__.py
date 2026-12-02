"""API pubblica del sistema di valutazione della correttezza CasualWatt.

Il package raccoglie le interfacce già usate dal benchmark: valutazione
primaria, contratti deterministici, adattatore MUDILAB, aggregazione e gate di
calibrazione. Non modifica le definizioni delle metriche né il percorso di
misura energetica.
"""

from ..evaluation_runner import (
    paired_mcnemar,
    paired_summary,
    summarize_records,
    summarize_unified_records,
    write_jsonl,
)
from ..evaluation_schema import (
    EVALUATION_RESULT_COLUMNS,
    EVALUATION_SUMMARY_COLUMNS,
    compute_pass_at_k_unbiased,
    export_evaluation_results,
    export_evaluation_summary,
)
from ..evaluator import (
    EvaluationResult as PrimaryEvaluationResult,
    RUOLO_BINARIA,
    RUOLO_COMPOSITO,
    compare_numbers,
    detect_answer_type,
    evaluate_response,
    evaluate_skipped,
    extract_final_number,
    lexical_similarity,
    normalize_text_for_comparison,
    check_short_text_containment,
)
from ..human_calibration_gate import (
    CALIBRATION_THRESHOLD,
    MIN_ADMISSIBLE_FRACTION,
    MIN_DECIDED_ITEMS,
    MIN_PAIRABLE_ITEMS,
    JudgeAcceptanceCriteria,
    ScoringValidationGateResult,
    adjudicated_reference,
    bootstrap_alpha_ci,
    calibration_protocol_template,
    calibration_sample_template,
    cohen_kappa_nominal,
    integrate_experiment_status,
    judge_gated_flags,
    krippendorff_alpha,
    run_scoring_validation_gate,
    verifica_a,
    verifica_b,
)
from ..mudilab_adapter import (
    MudilabCase,
    MudilabEvaluation,
    evaluate_case,
    evaluate_translation,
    load_case,
)
from ..numeric_answers import (
    NumericExtraction,
    NumericValue,
    extract_numeric_answer,
    parse_numeric_literal,
)
from ..robust_evaluator import (
    EvaluationResult as ContractEvaluationResult,
    evaluate as evaluate_contract,
    summarize as summarize_contracts,
    validate_contract,
)

__all__ = [
    "CALIBRATION_THRESHOLD",
    "ContractEvaluationResult",
    "EVALUATION_RESULT_COLUMNS",
    "EVALUATION_SUMMARY_COLUMNS",
    "JudgeAcceptanceCriteria",
    "MIN_ADMISSIBLE_FRACTION",
    "MIN_DECIDED_ITEMS",
    "MIN_PAIRABLE_ITEMS",
    "MudilabCase",
    "MudilabEvaluation",
    "NumericExtraction",
    "NumericValue",
    "PrimaryEvaluationResult",
    "RUOLO_BINARIA",
    "RUOLO_COMPOSITO",
    "ScoringValidationGateResult",
    "adjudicated_reference",
    "bootstrap_alpha_ci",
    "calibration_protocol_template",
    "calibration_sample_template",
    "cohen_kappa_nominal",
    "compare_numbers",
    "compute_pass_at_k_unbiased",
    "detect_answer_type",
    "evaluate_case",
    "evaluate_contract",
    "evaluate_response",
    "evaluate_skipped",
    "evaluate_translation",
    "export_evaluation_results",
    "export_evaluation_summary",
    "extract_final_number",
    "extract_numeric_answer",
    "integrate_experiment_status",
    "judge_gated_flags",
    "krippendorff_alpha",
    "lexical_similarity",
    "load_case",
    "normalize_text_for_comparison",
    "paired_mcnemar",
    "paired_summary",
    "parse_numeric_literal",
    "run_scoring_validation_gate",
    "summarize_contracts",
    "summarize_records",
    "summarize_unified_records",
    "validate_contract",
    "check_short_text_containment",
    "verifica_a",
    "verifica_b",
    "write_jsonl",
]