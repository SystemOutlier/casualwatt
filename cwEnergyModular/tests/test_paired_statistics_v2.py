"""Tests for paired task-cluster bootstrap; entirely synthetic and hardware-free."""
import unittest

from cwEnergyModular.architecture_v2.paired_statistics import (
    PairedTaskObservation,
    compare_paired_candidates,
)


def rows():
    values = []
    outcomes = {
        "t1": (True, True),
        "t2": (True, False),
        "t3": (False, False),
        "t4": (None, False),
    }
    energies = {"t1": (10.0, 20.0), "t2": (12.0, 18.0),
                "t3": (15.0, 16.0), "t4": (8.0, 9.0)}
    for task, (candidate_correct, reference_correct) in outcomes.items():
        for candidate, correct, energy in (
            ("model-a", candidate_correct, energies[task][0]),
            ("model-b", reference_correct, energies[task][1]),
        ):
            values.append(PairedTaskObservation(
                candidate, task, "trial-1", correct, energy, "meter", "cpu-package"
            ))
    return tuple(values)


class PairedStatisticsTests(unittest.TestCase):
    def compare(self, observations=None, **kwargs):
        options = {"resamples": 500, "seed": 19}
        options.update(kwargs)
        return compare_paired_candidates(
            rows() if observations is None else observations,
            candidate_id="model-a", reference_id="model-b", **options,
        )

    def test_paired_results_include_accuracy_coverage_and_energy(self):
        result = self.compare()
        self.assertEqual(result.task_clusters, 4)
        self.assertEqual(result.candidate_accuracy_scored, 2 / 3)
        self.assertEqual(result.reference_accuracy_scored, 1 / 4)
        self.assertEqual(result.candidate_scoring_coverage, 3 / 4)
        self.assertEqual(result.reference_scoring_coverage, 1.0)
        self.assertAlmostEqual(result.mean_energy_difference_j, -4.5)
        self.assertIsNotNone(result.energy_per_correct_difference_j)

    def test_seed_reproduces_bootstrap_intervals(self):
        first = self.compare()
        second = self.compare()
        self.assertEqual(first.accuracy_scored_difference_ci95,
                         second.accuracy_scored_difference_ci95)
        self.assertEqual(first.energy_per_correct_difference_ci95,
                         second.energy_per_correct_difference_ci95)

    def test_abstention_remains_an_energy_attempt_and_reduces_coverage(self):
        result = self.compare()
        self.assertEqual(result.candidate_mean_energy_per_attempt_j,
                         sum((10, 12, 15, 8)) / 4)
        self.assertEqual(result.candidate_accuracy_all_attempts, 2 / 4)

    def test_zero_correct_answers_make_ecpc_undefined(self):
        data = tuple(
            PairedTaskObservation(row.candidate_id, row.task_id, row.replicate_id,
                                 False if row.candidate_id == "model-a" else row.correct,
                                 row.energy_j, row.energy_method, row.energy_domain)
            for row in rows()
        )
        result = self.compare(data)
        self.assertIsNone(result.candidate_energy_per_correct_j)
        self.assertIsNone(result.energy_per_correct_difference_j)
        self.assertIsNone(result.energy_per_correct_difference_ci95.lower)
        self.assertEqual(result.energy_per_correct_difference_ci95.undefined_fraction, 1.0)

    def test_task_pair_missing_is_rejected(self):
        data = tuple(row for row in rows()
                     if not (row.candidate_id == "model-a" and row.task_id == "t4"))
        with self.assertRaisesRegex(ValueError, "same paired task IDs"):
            self.compare(data)

    def test_replicate_pair_missing_is_rejected(self):
        data = rows() + (PairedTaskObservation(
            "model-a", "t1", "trial-2", True, 9, "meter", "cpu-package"
        ),)
        with self.assertRaisesRegex(ValueError, "replicate IDs are not paired"):
            self.compare(data)

    def test_duplicate_candidate_task_replicate_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "must be unique"):
            self.compare(rows() + (rows()[0],))

    def test_mixed_domains_are_rejected(self):
        data = tuple(
            PairedTaskObservation(row.candidate_id, row.task_id, row.replicate_id,
                                 row.correct, row.energy_j, row.energy_method,
                                 "system" if row.task_id == "t1" else row.energy_domain)
            for row in rows()
        )
        with self.assertRaisesRegex(ValueError, "one energy method and domain"):
            self.compare(data)

    def test_invalid_energy_and_resample_count_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-negative"):
            PairedTaskObservation("m", "t", "r", True, -1, "m", "d")
        with self.assertRaisesRegex(ValueError, ">= 100"):
            self.compare(resamples=10)

    def test_candidate_ids_must_differ(self):
        with self.assertRaisesRegex(ValueError, "must differ"):
            compare_paired_candidates(rows(), candidate_id="model-a",
                                     reference_id="model-a", resamples=100)


if __name__ == "__main__":
    unittest.main()
