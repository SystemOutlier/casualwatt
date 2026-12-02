"""Tests for the v2 multi-objective quality/coverage/energy frontier."""
import unittest
from dataclasses import replace

from cwEnergyModular.architecture_v2.pareto import ParetoCandidate, pareto_frontier


def point(name, energy, accuracy, coverage):
    return ParetoCandidate(
        candidate_id=name, dataset_id="dataset", dataset_revision="rev-1", split="test",
        scorer_id="exact-match", scorer_version="1", energy_method="emi-counter",
        energy_domain="cpu_package", energy_per_correct_answer_j=energy,
        accuracy_scored=accuracy, coverage=coverage,
    )


class ParetoV2Tests(unittest.TestCase):
    def test_frontier_preserves_quality_coverage_energy_tradeoffs(self):
        result = pareto_frontier((
            point("balanced", 20, 0.8, 0.9),
            point("cheap-low-coverage", 10, 0.7, 0.6),
            point("dominated", 25, 0.75, 0.8),
        ))
        self.assertEqual({p.candidate_id for p in result.frontier},
                         {"balanced", "cheap-low-coverage"})

    def test_preregistered_coverage_floor_returns_excluded_points(self):
        result = pareto_frontier((point("eligible", 20, 0.8, 0.9),
                                  point("excluded", 5, 0.99, 0.5)),
                                 minimum_coverage=0.8)
        self.assertEqual([p.candidate_id for p in result.frontier], ["eligible"])
        self.assertEqual([p.candidate_id for p in result.excluded_below_minimum_coverage], ["excluded"])
        self.assertEqual(result.minimum_coverage, 0.8)

    def test_frontier_rejects_mixed_dataset_or_energy_domain(self):
        with self.assertRaisesRegex(ValueError, "homogeneous"):
            pareto_frontier((point("a", 10, 0.8, 0.9),
                             replace(point("b", 11, 0.8, 0.9), energy_domain="system")))

    def test_frontier_rejects_duplicate_candidate_ids(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            pareto_frontier((point("same", 10, 0.8, 0.9), point("same", 11, 0.7, 0.8)))

    def test_candidate_rejects_out_of_range_accuracy_and_energy(self):
        with self.assertRaisesRegex(ValueError, "between zero and one"):
            replace(point("a", 10, 0.8, 0.9), coverage=1.1)
        with self.assertRaisesRegex(ValueError, "non-negative"):
            replace(point("a", 10, 0.8, 0.9), energy_per_correct_answer_j=-1)

    def test_zero_accuracy_cannot_have_energy_per_correct_answer(self):
        with self.assertRaisesRegex(ValueError, "undefined when accuracy is zero"):
            point("no-correct-answers", 0.0, 0.0, 1.0)


if __name__ == "__main__":
    unittest.main()
