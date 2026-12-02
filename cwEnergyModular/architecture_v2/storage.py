"""Versioned append-only JSONL persistence for architecture-v2 runs."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from threading import RLock
from typing import Any, Mapping

from .domain import MeasurementResult


_GENESIS = "0" * 64
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


@dataclass(frozen=True, slots=True)
class RunManifest:
    """Caller-supplied run context; host identifiers are never collected here."""

    run_id: str
    experiment_id: str
    protocol_version: str
    created_at_utc: str
    software_commit: str
    host_fingerprint: str
    platform: str
    hardware: Mapping[str, Any] = field(default_factory=dict)
    configuration: Mapping[str, Any] = field(default_factory=dict)
    schema_version: str = "casualwatt.run-manifest/1"

    def __post_init__(self):
        for name in ("run_id", "experiment_id", "protocol_version", "created_at_utc",
                     "software_commit", "host_fingerprint", "platform", "schema_version"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        if not _RUN_ID.fullmatch(self.run_id):
            raise ValueError("run_id must be a safe path component")
        object.__setattr__(self, "hardware", dict(self.hardware))
        object.__setattr__(self, "configuration", dict(self.configuration))

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "experiment_id": self.experiment_id,
            "protocol_version": self.protocol_version,
            "created_at_utc": self.created_at_utc,
            "software_commit": self.software_commit,
            "host_fingerprint": self.host_fingerprint,
            "platform": self.platform,
            "hardware": dict(self.hardware),
            "configuration": dict(self.configuration),
        }


class CanonicalRunStore:
    """Persist immutable manifests and hash-chained observation/result records."""

    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root)
        self._lock = RLock()

    def create_run(self, manifest: RunManifest) -> Path:
        run_dir = self.root / manifest.run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / "manifest.json"
        payload = _canonical_json(manifest.as_dict()) + b"\n"
        try:
            with path.open("xb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError as exc:
            raise FileExistsError(f"run manifest already exists: {manifest.run_id}") from exc
        return run_dir

    def append_result(self, result: MeasurementResult) -> tuple[str, ...]:
        if not result.run_id or not _RUN_ID.fullmatch(result.run_id):
            raise ValueError("result must have a safe run_id")
        run_dir = self.root / result.run_id
        manifest_path = run_dir / "manifest.json"
        journal_path = run_dir / "journal.jsonl"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"run manifest not found: {result.run_id}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("run_id") != result.run_id:
            raise ValueError("manifest run_id does not match result")
        if manifest.get("protocol_version") != result.protocol_version:
            raise ValueError("manifest protocol_version does not match result")
        with self._lock:
            existing = self.replay(result.run_id)
            if any(row.get("record_type") == "measurement_result"
                   and row.get("result_id") == result.result_id for row in existing):
                raise ValueError(f"result_id already stored: {result.result_id}")
            previous_hash = existing[-1]["record_hash"] if existing else _GENESIS
            events, result_refs = self._raw_events(result)
            hashes: list[str] = []
            for event in events:
                envelope, previous_hash = self._seal(event, previous_hash)
                self._append_line(journal_path, envelope)
                hashes.append(envelope["record_hash"])
            result_record = {
                "record_type": "measurement_result",
                "schema_version": "casualwatt.measurement-result/1",
                "result_id": result.result_id,
                "raw_observation_refs": result_refs,
                "result": result.as_dict(),
            }
            envelope, _ = self._seal(result_record, previous_hash)
            self._append_line(journal_path, envelope)
            hashes.append(envelope["record_hash"])
            return tuple(hashes)

    def replay(self, run_id: str) -> tuple[dict[str, Any], ...]:
        if not _RUN_ID.fullmatch(run_id):
            raise ValueError("run_id must be a safe path component")
        path = self.root / run_id / "journal.jsonl"
        if not path.exists():
            return ()
        records: list[dict[str, Any]] = []
        previous_hash = _GENESIS
        with path.open("rb") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.endswith(b"\n"):
                    raise ValueError(f"incomplete journal line {line_number}")
                try:
                    record = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError(f"invalid journal line {line_number}") from exc
                claimed_hash = record.pop("record_hash", None)
                if record.get("previous_hash") != previous_hash:
                    raise ValueError(f"journal chain mismatch at line {line_number}")
                expected_hash = sha256(_canonical_json(record)).hexdigest()
                if claimed_hash != expected_hash:
                    raise ValueError(f"journal hash mismatch at line {line_number}")
                record["record_hash"] = claimed_hash
                previous_hash = claimed_hash
                records.append(record)
        return tuple(records)

    @staticmethod
    def _raw_events(result: MeasurementResult):
        records: list[dict[str, Any]] = []
        refs: list[str] = []
        if result.start_reading is not None:
            records.append({"record_type": "raw_counter_reading", "schema_version": "casualwatt.raw-observation/1",
                            "observation_id": f"{result.result_id}:counter-start", "role": "counter_start",
                            "reading": result.as_dict()["start_reading"]})
            refs.append(f"{result.result_id}:counter-start")
        if result.end_reading is not None:
            records.append({"record_type": "raw_counter_reading", "schema_version": "casualwatt.raw-observation/1",
                            "observation_id": f"{result.result_id}:counter-end", "role": "counter_end",
                            "reading": result.as_dict()["end_reading"]})
            refs.append(f"{result.result_id}:counter-end")
        if result.baseline_session is not None:
            baseline = result.as_dict()["baseline_session"]
            for phase in ("pre_window", "post_window"):
                window = baseline[phase]
                for index, sample in enumerate(window["samples"]):
                    observation_id = f"{result.result_id}:{window['window_id']}:{index}"
                    records.append({"record_type": "baseline_power_observation",
                                    "schema_version": "casualwatt.raw-observation/1",
                                    "observation_id": observation_id, "window_id": window["window_id"],
                                    "reading": sample})
                    refs.append(observation_id)
        return records, refs

    @staticmethod
    def _seal(payload: dict[str, Any], previous_hash: str):
        record = {**payload, "previous_hash": previous_hash}
        digest = sha256(_canonical_json(record)).hexdigest()
        return {**record, "record_hash": digest}, digest

    @staticmethod
    def _append_line(path: Path, record: dict[str, Any]) -> None:
        data = _canonical_json(record) + b"\n"
        descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        try:
            offset = 0
            while offset < len(data):
                offset += os.write(descriptor, data[offset:])
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
