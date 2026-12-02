"""Tests for independent evaluation records and ID-linked energy metrics."""
import unittest
from dataclasses import replace

from cwEnergyModular.architecture_v2.domain import EnergyKind, EnergyQuantity, MeasurementResult, MeasurementStatus
from cwEnergyModular.architecture_v2.evaluation import (
    EvaluationOutcome, EvaluationRecord, summarize_evaluations,
)


def evaluation(evaluation_id, task_id, workload_id, outcome, *, run_id="run-1"):
    reason = "predeclared-invalid-item" if outcome is EvaluationOutcome.EXCLUDED else None
    return EvaluationRecord(
        evaluation_id, "experiment-1", run_id, workload_id, task_id,
        "dataset-1", "rev-a", "test", "exact-match", "2.1",
        outcome, f"artifact-{evaluation_id}", exclusion_reason=reason,
    )


def measurement(result_id, workload_id, gross, incremental, *, run_id="run-1", method="emi-counter", domain="cpu_package"):
    return MeasurementResult(
        result_id=result_id, interval=None, status=MeasurementStatus.COMPLETE,
        gross_energy=EnergyQuantity(gross, EnergyKind.MEASURED, method, domain),
        baseline_energy=None,
        incremental_energy=(EnergyQuantity(incremental, EnergyKind.DERIVED, "baseline-corrected", domain)
                            if incremental is not None else None),
        attribution=None, baseline=None, start_reading=None, end_reading=None,
        workload_usage=None, run_id=run_id, workload_id=workload_id,
        method=method, domain=domain,
    )


class EvaluationV2Tests(unittest.TestCase):
    def test_outcomes_keep_abstention_and_exclusion_separate(self):
        rows = [
            evaluation("e1", "t1", "w1", EvaluationOutcome.CORRECT),
            evaluation("e2", "t2", "w2", EvaluationOutcome.INCORRECT),
            evaluation("e3", "t3", "w3", EvaluationOutcome.ABSTAINED),
            evaluation("e4", "t4", "w4", EvaluationOutcome.EXCLUDED),
        ]
        meters = [measurement("m1", "w1", 10, 4), measurement("m2", "w2", 12, 6),
                  measurement("m3", "w3", 8, 3)]
        summary = summarize_evaluations(rows, meters, energy_basis="gross_energy")
        self.assertEqual((summary.correct_count, summary.incorrect_count,
                          summary.abstained_count, summary.excluded_count), (1, 1, 1, 1))
        self.assertAlmostEqual(summary.accuracy_scored, 0.5)
        self.assertAlmostEqual(summary.accuracy_all_attempts, 1 / 3)
        self.assertEqual(len(summary.accuracy_scored_wilson_95), 2)
        self.assertEqual(len(summary.accuracy_all_attempts_wilson_95), 2)
        self.assertLess(summary.accuracy_scored_wilson_95[0], 0.5)
        self.assertGreater(summary.accuracy_scored_wilson_95[1], 0.5)
        self.assertEqual(summary.total_energy_j, 30)
        self.assertEqual(summary.energy_per_request_j, 10)
        self.assertEqual(summary.energy_per_correct_answer_j, 30)

    def test_missing_energy_blocks_aggregate_instead_of_undercounting(self):
        rows = [evaluation("e1", "t1", "w1", EvaluationOutcome.CORRECT),
                evaluation("e2", "t2", "w2", EvaluationOutcome.INCORRECT)]
        summary = summarize_evaluations(rows, [measurement("m1", "w1", 10, 4)],
                                        energy_basis="incremental_energy")
        self.assertEqual(summary.energy_coverage_count, 1)
        self.assertIsNone(summary.total_energy_j)
        self.assertEqual(summary.energy_reason, "measurement_missing_or_selected_energy_unavailable")

    def test_incomplete_measurement_is_not_eligible_for_energy_aggregate(self):
        rows = [evaluation("e1", "t1", "w1", EvaluationOutcome.CORRECT)]
        partial = replace(
            measurement("m1", "w1", 10, 4),
            status=MeasurementStatus.INCOMPLETE,
        )
        summary = summarize_evaluations(rows, [partial], energy_basis="gross_energy")
        self.assertEqual(summary.energy_coverage_count, 0)
        self.assertIsNone(summary.total_energy_j)
        self.assertEqual(summary.energy_reason, "measurement_missing_or_selected_energy_unavailable")

    def test_join_requires_same_run_and_workload_identity(self):
        rows = [evaluation("e1", "t1", "w1", EvaluationOutcome.CORRECT)]
        wrong_run = measurement("m1", "w1", 10, 4, run_id="other-run")
        summary = summarize_evaluations(rows, [wrong_run], energy_basis="gross_energy")
        self.assertEqual(summary.energy_coverage_count, 0)
        self.assertIsNone(summary.energy_per_request_j)

    def test_mixed_method_or_domain_does_not_produce_one_total(self):
        rows = [evaluation("e1", "t1", "w1", EvaluationOutcome.CORRECT),
                evaluation("e2", "t2", "w2", EvaluationOutcome.CORRECT)]
        meters = [measurement("m1", "w1", 10, 4),
                  measurement("m2", "w2", 20, 7, method="rapl")]
        summary = summarize_evaluations(rows, meters, energy_basis="gross_energy")
        self.assertIsNone(summary.total_energy_j)
        self.assertEqual(summary.energy_reason, "mixed_energy_method_or_domain")

    def test_wilson_interval_is_absent_when_no_items_are_scored(self):
        rows = [evaluation("e1", "t1", "w1", EvaluationOutcome.ABSTAINED)]
        summary = summarize_evaluations(rows, [], energy_basis="gross_energy")
        self.assertIsNone(summary.accuracy_scored)
        self.assertIsNone(summary.accuracy_scored_wilson_95)
        self.assertEqual(summary.accuracy_all_attempts_wilson_95, (0.0, 0.7934506856227626))

    def test_exclusion_requires_reason_and_score_must_be_finite(self):
        row = evaluation("e1", "t1", "w1", EvaluationOutcome.CORRECT)
        with self.assertRaisesRegex(ValueError, "exclusion_reason"):
            replace(row, outcome=EvaluationOutcome.EXCLUDED, exclusion_reason=None)
        with self.assertRaisesRegex(ValueError, "finite"):
            replace(row, score=float("nan"))
        with self.assertRaisesRegex(ValueError, "score_unit"):
            replace(row, score=0.8)


if __name__ == "__main__":
    unittest.main()
