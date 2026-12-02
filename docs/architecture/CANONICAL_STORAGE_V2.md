# Canonical run storage v2 — first slice

## Contract

`RunManifest` is supplied by the caller and written once to `manifest.json`.
It carries the run, experiment, protocol, software revision, OS and version,
energy source description, hardware description, configuration and a
privacy-safe host fingerprint. The
storage adapter never discovers or records machine identifiers on its own.
`run_id` is restricted to a single safe path component.

`CanonicalRunStore` writes structured records to `journal.jsonl`. Counter
boundary readings and baseline power observations are separate records from
the versioned `measurement_result`; the result references the raw observation
IDs. For power derived from a cumulative counter, each baseline sample retains
both source readings (including raw value/unit and backend version) and its
derived power value. EMI and RAPL adapters record an ISO-8601 UTC wall-clock
timestamp beside each host monotonic timestamp; this is a host-clock correlation,
not the EMI driver's timestamp or proof of clock accuracy. Sampling provenance
unavailable from a sampler remains absent; storage does not synthesize it.

Every journal record includes the previous record hash and a SHA-256 digest of
its canonical JSON payload. `replay()` checks line completeness, chain order and
record digests before returning records. This detects content changes when the
journal is checked; it is not a signature, identity proof, or protection against
an attacker who can rewrite the whole journal and recompute its hashes. The API
exposes append and verified replay, not update or delete. A result ID cannot be
appended twice to the same run.

`append_artifact()` copies a caller-selected file into content-addressed storage
under its SHA-256 name and appends a reference containing its ID, media type,
digest and size. Replay verifies the copied bytes against that reference; the
original filesystem path and name are not recorded.

## Limits and next slice

`replay_measurement()` verifies that baseline power samples match their
counter-interval readings, then recalculates gross, baseline and signed
incremental joules from the archived counter edges and recorded eligible
baseline snapshot. New records also contain the exact baseline analyzer and
adaptive acquisition configuration, so `replay_measurement()` reruns the
pre/post eligibility analysis from preserved power observations and compares
the resulting stable snapshot with the one used by the original result. It
compares the energy values with the stored result. The
explicit `measurement_results_csv()` exporter emits schema
`casualwatt.measurement-result.csv/1`; nested evidence remains in JSON cells and
the format does not depend on the historical P5 columns. Replay does not
reconstruct a typed result. Older records without serialized analyzer
configuration remain readable but permit only energy arithmetic replay. A
transaction marker commits result/artifact batches; interrupted complete-line
batches are rejected and can be marked aborted without changing prior journal
rows. A torn final line is rejected and cannot yet be repaired automatically.
The storage format is versioned independently from historical CSV schemas.

The unit tests use temporary directories and synthetic records. They establish
serialization, append behavior, raw-counter provenance retention and tamper
detection only; they do not validate hardware or metrological accuracy.
