"""Tests for canonical run manifests and append-only journal integrity."""
import json
import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cwEnergyModular.architecture_v2.domain import (
    BaselineSample, BaselineSessionEvidence, BaselineSnapshot, BaselineWindowEvidence,
    EnergyKind, EnergyQuantity, EnergyReading, MeasurementResult, MeasurementStatus,
    TimeInterval,
)
from cwEnergyModular.architecture_v2.storage import CanonicalRunStore, RunManifest


class CanonicalRunStoreTests(unittest.TestCase):
    def manifest(self):
        return RunManifest(
            run_id="run-001", experiment_id="experiment-001",
            protocol_version="protocol-v2-test", created_at_utc="2026-12-02T12:00:00Z",
            software_commit="abc123", host_fingerprint="privacy-safe-test-id",
            platform="Windows", hardware={"cpu": "fixture"},
            configuration={"seed": 7},
        )

    def result(self):
        def reading(value, timestamp, raw):
            return EnergyReading(value, timestamp, "emi-counter", "cpu_package", "pkg0",
                                 raw_value=raw, raw_unit="pWh", backend_version="fake/1")

        start, end = reading(100.0, 10.0, 1000), reading(150.0, 15.0, 1500)
        pre_start, pre_end = reading(10.0, 1.0, 100), reading(20.0, 2.0, 200)
        post_start, post_end = reading(20.0, 7.0, 200), reading(30.0, 8.0, 300)
        evidence = BaselineSessionEvidence(
            session_id="session-001", profile_id="profile-001",
            pre_window=BaselineWindowEvidence(
                "session-001:pre", 0.5, 2.0, "locally_stable",
                (BaselineSample(2.0, 10.0, pre_start, pre_end),),
            ),
            post_window=BaselineWindowEvidence(
                "session-001:post", 6.5, 8.0, "locally_stable",
                (BaselineSample(8.0, 10.0, post_start, post_end),),
            ),
            analysis=None,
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
            raw = [record for record in records if record["record_type"] != "measurement_result"]
            derived = records[-1]
            self.assertEqual(len(raw), 4)
            self.assertEqual(derived["result"]["result_id"], result.result_id)
            pre_raw = next(record for record in raw if record.get("window_id") == "session-001:pre")
            self.assertEqual(pre_raw["reading"]["counter_start"]["raw_value"], 100)
            self.assertEqual(pre_raw["reading"]["counter_end"]["raw_value"], 200)
            self.assertEqual(len(derived["raw_observation_refs"]), 4)
            replayed = store.replay_measurement("run-001", "result-001")
            self.assertEqual(replayed["gross_energy_j"], 50.0)
            self.assertEqual(replayed["baseline_energy_j"], 50.0)
            self.assertEqual(replayed["incremental_energy_j"], 0.0)
            self.assertEqual(replayed["baseline_samples_replayed"], 2)
            self.assertTrue(all(replayed["matches_recorded"].values()))

            exported = list(csv.DictReader(store.export_csv("run-001").splitlines()))
            self.assertEqual(len(exported), 1)
            self.assertEqual(exported[0]["schema_version"], "casualwatt.measurement-result.csv/1")
            self.assertEqual(exported[0]["result_id"], "result-001")
            self.assertEqual(json.loads(exported[0]["start_reading_json"])["raw_unit"], "pWh")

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
                platform="Windows",
            )


if __name__ == "__main__":
    unittest.main()
