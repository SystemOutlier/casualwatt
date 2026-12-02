"""Explicit, versioned exports from canonical architecture-v2 records."""
from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable, Mapping
from typing import Any

from .domain import MeasurementResult


RESULT_CSV_COLUMNS = (
    "schema_version", "result_id", "run_id", "session_id", "workload_id",
    "method", "domain", "protocol_version", "status", "interval_json",
    "gross_energy_json", "baseline_energy_json", "incremental_energy_json",
    "attribution_json", "baseline_json", "start_reading_json", "end_reading_json",
    "workload_usage_json", "baseline_session_json", "reasons_json", "workload_error",
    "errors_json", "metadata_json", "configuration_json",
)


def measurement_results_csv(results: Iterable[MeasurementResult | Mapping[str, Any]]) -> str:
    """Return a v2 CSV export; nested provenance remains canonical JSON cells."""
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=RESULT_CSV_COLUMNS, extrasaction="raise")
    writer.writeheader()
    for item in results:
        record = item.as_dict() if isinstance(item, MeasurementResult) else dict(item)
        row: dict[str, str] = {"schema_version": "casualwatt.measurement-result.csv/1"}
        for field in ("result_id", "run_id", "session_id", "workload_id", "method",
                      "domain", "protocol_version", "status", "workload_error"):
            value = record.get(field)
            row[field] = "" if value is None else str(value)
        for field in (
            "interval", "gross_energy", "baseline_energy", "incremental_energy",
            "attribution", "baseline", "start_reading", "end_reading", "workload_usage",
            "baseline_session", "reasons", "errors", "metadata", "configuration",
        ):
            row[f"{field}_json"] = _json_cell(record.get(field))
        writer.writerow(row)
    return output.getvalue()


def _json_cell(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":"))
