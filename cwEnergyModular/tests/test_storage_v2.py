"""Tests for canonical run manifests and append-only journal integrity."""
import json
import csv
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from cwEnergyModular.architecture_v2.domain import (
    BaselineSample, BaselineSessionEvidence, BaselineSnapshot, BaselineWindowEvidence,
    EnergyKind, EnergyQuantity, EnergyReading, MeasurementResult, MeasurementStatus,
    TimeInterval,
)
from cwEnergyModular.architecture_v2.storage import CanonicalRunStore, RunManifest
from cwEnergyModular.architecture_v2.evaluation import EvaluationOutcome, EvaluationRecord


class CanonicalRunStoreTests(unittest.TestCase):
    def manifest(self):
        return RunManifest(
            run_id="run-001", experiment_id="experiment-001",
            protocol_version="protocol-v2-test", created_at_utc="2026-12-02T12:00:00Z",
            software_commit="abc123", host_fingerprint="privacy-safe-test-id",
            platform="Windows", platform_version="Windows 11 fixture",
            source={"method": "emi-counter", "domain": "cpu_package", "provider_version": "fake/1"},
            hardware={"cpu": "fixture"},
            configuration={"seed": 7},
        )

    def result(self):
        def reading(value, timestamp, raw):
            return EnergyReading(value, timestamp, "emi-counter", "cpu_package", "pkg0",
                                 raw_value=raw, raw_unit="pWh", backend_version="fake/1",
                                 wall_time_utc=f"2026-12-02T12:00:{int(timestamp):02d}Z")

        start, end = reading(100.0, 10.0, 1000), reading(150.0, 15.0, 1500)
        pre_start, pre_mid, pre_end = reading(10.0, 0.5, 100), reading(20.0, 1.5, 200), reading(30.0, 2.5, 300)
        post_start, post_mid, post_end = reading(20.0, 6.5, 200), reading(30.0, 7.5, 300), reading(40.0, 8.5, 400)
        pre2_start, pre2_mid, pre2_end = reading(40.0, 3.5, 400), reading(50.0, 4.5, 500), reading(60.0, 5.5, 600)
        post2_start, post2_mid, post2_end = reading(40.0, 8.6, 400), reading(45.0, 9.1, 450), reading(50.0, 9.6, 500)
        evidence = BaselineSessionEvidence(
            session_id="session-001", profile_id="profile-001",
            protocol_config={
                "protocol_version": "protocol-v2-test", "min_samples_per_window": 2,
                "min_window_duration_s": 1.0, "max_cv_percent": 1.0,
                "max_pre_post_drift_percent": 1.0, "relative_drift_floor_w": 1.0,
            },
            acquisition_config={
                "min_duration_s": 1.0, "max_duration_s": 2.0,
                "sample_interval_s": 1.0, "min_samples": 2,
                "stability_tail_samples": 2, "max_tail_cv_percent": 1.0,
            },
            pre_window=BaselineWindowEvidence(
                "session-001:pre", 0.5, 2.5, "locally_stable",
                (BaselineSample(1.5, 10.0, pre_start, pre_mid),
                 BaselineSample(2.5, 10.0, pre_mid, pre_end)),
            ),
            post_window=BaselineWindowEvidence(
                "session-001:post", 6.5, 8.5, "locally_stable",
                (BaselineSample(7.5, 10.0, post_start, post_mid),
                 BaselineSample(8.5, 10.0, post_mid, post_end)),
            ),
            analysis=None,
            pre_windows=(
                BaselineWindowEvidence("session-001:pre:1", 0.5, 2.5, "locally_stable",
                    (BaselineSample(1.5, 10.0, pre_start, pre_mid),
                     BaselineSample(2.5, 10.0, pre_mid, pre_end))),
                BaselineWindowEvidence("session-001:pre:2", 3.5, 5.5, "locally_stable",
                    (BaselineSample(4.5, 10.0, pre2_start, pre2_mid),
                     BaselineSample(5.5, 10.0, pre2_mid, pre2_end))),
            ),
            post_windows=(
                BaselineWindowEvidence("session-001:post:1", 6.5, 8.5, "locally_stable",
                    (BaselineSample(7.5, 10.0, post_start, post_mid),
                     BaselineSample(8.5, 10.0, post_mid, post_end))),
                BaselineWindowEvidence("session-001:post:2", 8.6, 9.6, "locally_stable",
                    (BaselineSample(9.1, 10.0, post2_start, post2_mid),
                     BaselineSample(9.6, 10.0, post2_mid, post2_end))),
            ),
        )
        return MeasurementResult(
            result_id="result-001", interval=TimeInterval(10.0, 15.0), status=MeasurementStatus.COMPLETE,
            gross_energy=EnergyQuantity(50.0, EnergyKind.MEASURED, "emi-counter", "cpu_package"),
            baseline_energy=EnergyQuantity(50.0, EnergyKind.DERIVED,
                                           "session_baseline_power_times_counter_interval", "cpu_package"),
            incremental_energy=EnergyQuantity(0.0, EnergyKind.DERIVED,
                                              "gross_minus_session_baseline", "cpu_package"),
            attribution=None,
            baseline=BaselineSnapshot(10.0, "emi-counter", "cpu_package", "session-001",
                                      "profile-001", stability="stable", protocol_version="protocol-v2-test"),
            start_reading=start, end_reading=end,
            workload_usage=None, baseline_session=evidence, session_id="session-001",
            workload_id="workload-001", method="emi-counter", domain="cpu_package",
            run_id="run-001", protocol_version="protocol-v2-test",
            configuration={"seed": 7},
        )

    def test_round_trip_retains_raw_readings_and_replays_verified_result(self):
        with TemporaryDirectory() as temp_dir:
            store = CanonicalRunStore(temp_dir)
            store.create_run(self.manifest())
            result = self.result()
            store.append_result(result)

            records = store.replay("run-001")
            raw = [record for record in records
                   if record["record_type"] in {"raw_counter_reading", "baseline_power_observation"}]
            derived = next(record for record in records
                           if record.get("record_type") == "measurement_result")
            self.assertEqual(len(raw), 10)
            self.assertEqual(derived["result"]["result_id"], result.result_id)
            pre_raw = next(record for record in raw if record.get("window_id") == "session-001:pre:1")
            self.assertEqual(pre_raw["reading"]["counter_start"]["raw_value"], 100)
            self.assertEqual(pre_raw["reading"]["counter_end"]["raw_value"], 200)
            self.assertEqual(len(derived["raw_observation_refs"]), 10)
            replayed = store.replay_measurement("run-001", "result-001")
            self.assertEqual(replayed["gross_energy_j"], 50.0)
            self.assertEqual(replayed["baseline_energy_j"], 50.0)
            self.assertEqual(replayed["incremental_energy_j"], 0.0)
            self.assertEqual(replayed["baseline_samples_replayed"], 8)
            self.assertTrue(replayed["baseline_analysis_replayed"])
            self.assertTrue(all(replayed["matches_recorded"].values()))

            exported = list(csv.DictReader(store.export_csv("run-001").splitlines()))
            self.assertEqual(len(exported), 1)
            self.assertEqual(exported[0]["schema_version"], "casualwatt.measurement-result.csv/1")
            self.assertEqual(exported[0]["result_id"], "result-001")
            self.assertEqual(json.loads(exported[0]["start_reading_json"])["raw_unit"], "pWh")
            self.assertEqual(json.loads(exported[0]["start_reading_json"])["wall_time_utc"],
                             "2026-12-02T12:00:10Z")

    def test_duplicate_result_id_is_rejected_without_appending(self):
        with TemporaryDirectory() as temp_dir:
            store = CanonicalRunStore(temp_dir)
            store.create_run(self.manifest())
            store.append_result(self.result())
            before = (Path(temp_dir) / "run-001" / "journal.jsonl").read_bytes()
            with self.assertRaisesRegex(ValueError, "already stored"):
                store.append_result(self.result())
            self.assertEqual((Path(temp_dir) / "run-001" / "journal.jsonl").read_bytes(), before)

    def test_replay_detects_modified_journal_record(self):
        with TemporaryDirectory() as temp_dir:
            store = CanonicalRunStore(temp_dir)
            store.create_run(self.manifest())
            store.append_result(self.result())
            path = Path(temp_dir) / "run-001" / "journal.jsonl"
            lines = path.read_text(encoding="utf-8").splitlines()
            changed = json.loads(lines[0])
            changed["reading"]["raw_value"] = 9999
            lines[0] = json.dumps(changed)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                store.replay("run-001")

    def test_manifest_rejects_path_traversal_identifier(self):
        with self.assertRaisesRegex(ValueError, "safe path"):
            RunManifest(
                run_id="../escape", experiment_id="e", protocol_version="p",
                created_at_utc="now", software_commit="c", host_fingerprint="h",
                platform="Windows", platform_version="fixture", source={"method": "fake"},
            )

    def test_artifact_is_content_addressed_and_hash_checked_on_replay(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = CanonicalRunStore(root / "store")
            store.create_run(self.manifest())
            source = root / "trace.json"
            source.write_text('{"sample": 1}', encoding="utf-8")
            ref = store.append_artifact("run-001", "trace-001", source, media_type="application/json")
            self.assertEqual(ref["record_type"], "artifact_reference")
            records = store.replay("run-001")
            stored = root / "store" / "run-001" / "artifacts" / ref["sha256"]
            self.assertTrue(stored.is_file())
            self.assertEqual(records[0]["sha256"], ref["sha256"])

            stored.write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "artifact content hash mismatch"):
                store.replay("run-001")

    def test_incomplete_transaction_is_visible_then_explicitly_aborted(self):
        with TemporaryDirectory() as temp_dir:
            store = CanonicalRunStore(temp_dir)
            run_dir = store.create_run(self.manifest())
            path = run_dir / "journal.jsonl"
            partial, _ = store._seal({
                "record_type": "raw_counter_reading", "transaction_id": "tx-partial",
                "observation_id": "orphan",
            }, "0" * 64)
            store._append_line(path, partial)
            with self.assertRaisesRegex(ValueError, "incomplete transaction"):
                store.replay("run-001")

            aborted = store.abort_incomplete_transaction("run-001", "test interruption")
            records = store.replay("run-001")
            self.assertEqual(aborted["record_type"], "transaction_abort")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["record_type"], "transaction_abort")

    def test_evaluation_record_is_append_only_and_requires_output_artifact(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = CanonicalRunStore(root / "store")
            store.create_run(self.manifest())
            output = root / "output.txt"
            output.write_text("model output", encoding="utf-8")
            store.append_artifact("run-001", "output-001", output, media_type="text/plain")
            evaluation = EvaluationRecord(
                evaluation_id="evaluation-001", experiment_id="experiment-001",
                run_id="run-001", workload_id="workload-001", task_id="task-001",
                dataset_id="dataset-001", dataset_revision="rev-1", split="test",
                scorer_id="exact-match", scorer_version="1", outcome=EvaluationOutcome.CORRECT,
                raw_output_artifact_id="output-001",
            )
            store.append_evaluation(evaluation)
            records = store.replay("run-001")
            stored = next(record for record in records if record["record_type"] == "evaluation_record")
            self.assertEqual(stored["evaluation"]["raw_output_artifact_id"], "output-001")

            missing = EvaluationRecord(
                evaluation_id="evaluation-002", experiment_id="experiment-001",
                run_id="run-001", workload_id="workload-002", task_id="task-002",
                dataset_id="dataset-001", dataset_revision="rev-1", split="test",
                scorer_id="exact-match", scorer_version="1", outcome=EvaluationOutcome.INCORRECT,
                raw_output_artifact_id="not-stored",
            )
            with self.assertRaisesRegex(ValueError, "unstored artifact"):
                store.append_evaluation(missing)

            unsafe = replace(evaluation, evaluation_id="evaluation-unsafe", run_id="../escape")
            with self.assertRaisesRegex(ValueError, "safe path"):
                store.append_evaluation(unsafe)


if __name__ == "__main__":
    unittest.main()
