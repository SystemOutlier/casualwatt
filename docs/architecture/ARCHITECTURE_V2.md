# CasualWatt architecture v2

**Baseline:** `main-integration` at `36098478bd8c0cb7528ca13e455535d880e18c5a`  
**Design status:** target architecture and first domain/application slice  
**Migration style:** replace concepts deliberately; no P5 schema compatibility requirement

## 1. Research objective

CasualWatt must answer two different questions without conflating them:

1. What energy and computational resources did a defined system/workload consume during a reproducible interval?
2. What quality did that workload achieve, and what was the cost per correct result?

The benchmark defines tasks, prompts, model/runtime configuration and correctness. CasualWatt measures the energy/performance boundary and attaches observations to the workload. Scoring must never be embedded in the energy meter.

The primary SLM/LLM comparison reports accuracy by task/domain, energy per request, energy per correct answer, latency, TTFT, throughput, peak memory and monetary cost where reliable. It uses predeclared quality thresholds and Pareto analysis rather than an arbitrary single composite score. If no answer is correct, energy per correct answer is undefined, not zero or infinity disguised as a finite score.

## 2. Architectural style

Use a **modular monolith with hexagonal boundaries**:

```
Entry points (CLI / API / GUI / experiment runner)
                 |
          Application use cases
                 |
       Pure scientific domain
                 |
       Ports / capability contracts
                 |
     Platform, runtime and storage adapters
```

Dependency direction is inward. Domain/application code must be importable without Windows APIs, Linux sysfs, NVML, AMD SMI, Ollama, HTTP clients, databases or benchmark libraries.

### Bounded contexts

- **Measurement:** counter observations, power samples, time intervals, energy domains, calibration and uncertainty.
- **Workload:** process tree identity, lifecycle, runtime, model and request metadata.
- **Attribution:** direct process measurement where supported; otherwise explicit allocation models with assumptions and uncertainty.
- **Evaluation:** datasets, benchmark tasks, answer normalization, scoring, human adjudication and statistical analysis.
- **Experiment:** protocol, randomization, repetitions, warm-up, controls, exclusions and run manifest.
- **Persistence/provenance:** immutable raw observations, versioned derived records, artifacts and manifests.
- **Reporting:** energy-quality trade-offs, Pareto frontier, uncertainty and coverage.

## 3. Energy semantics — mandatory

Every quantity has a semantic kind and a declared physical/computational domain.

- **Measured:** directly read from a hardware counter or calibrated external instrument.
- **Derived:** computed from measured values, e.g. counter delta or gross minus baseline.
- **Attributed:** allocated to a process/workload using a declared proxy or physical partitioning.
- **Modelled:** predicted by an analytical or statistical model, including cloud estimates.
- **External reference:** independent instrument or dataset used for validation.

Keep these values distinct:
- (E_{gross}): energy observed in the declared domain over the measurement interval.
- (E_{baseline}): baseline power integrated over the comparable interval.
- (E_{incremental}=E_{gross}-E_{baseline}): signed difference; negative values remain visible.
- (E_{attributed}): a workload allocation from an explicitly named attribution model.

A CPU-time share allocation is not direct process energy measurement. It must include its denominator, method, assumption, coverage and uncertainty/limitations. Do not allocate if required observations are missing or inconsistent.

Energy domains must not be added if they overlap. For example, package energy and a CPU subdomain are not independent additive quantities. GPU board energy and GPU process allocation are different semantic levels. Cloud server energy and local client energy are separate boundaries.

## 4. Measurement pipeline

1. **Capability discovery:** enumerate available counters/sensors, domains, units, permissions, resolution, sampling characteristics and known limitations.
2. **Raw acquisition:** capture immutable counter readings or power samples with monotonic timestamps, wall-clock correlation, source identity and backend version.
3. **Window validation:** verify counter identity, monotonicity, reset/wrap behavior, timestamp ordering, coverage and sampling gaps.
4. **Energy derivation:** calculate counter deltas or integrate power samples; retain inputs and algorithm version.
5. **Baseline:** estimate a session-matched baseline using bounded pre/post observations, stability/drift checks and explicit uncertainty. Do not assume one fixed idle threshold is universal.
6. **Incremental energy:** calculate gross minus baseline only when the baseline is eligible; preserve signed results and reasons when unavailable.
7. **Attribution:** prefer direct domain/process counters where they genuinely exist; otherwise use explicitly qualified allocation models.
8. **Quality and uncertainty:** attach measurement quality, coverage, uncertainty budget and exclusions.
9. **Persistence/reporting:** store raw and derived records separately and render human-readable reports.

## 5. Platform and source strategy

- **Windows:** retain the EMI implementation as a candidate high-resolution CPU package counter adapter. Validate counter units, timestamp alignment, driver behavior, permissions, reset behavior and external reference agreement.
- **Linux:** implement RAPL/Powercap adapters where exposed; record the actual zone/domain and energy range. Do not assume every machine exposes the same zones or permissions.
- **GPU:** NVIDIA and AMD adapters are independent optional providers. Distinguish board/device telemetry from process-level attribution. Record sampling rate, utilization and missing-sample coverage.
- **External meter:** provide a reference adapter for whole-system energy. It is the preferred validation boundary when available.
- **Cloud:** remote server energy is modelled or provider-reported unless a provider supplies an auditable measurement. Local client energy, network energy and server energy are separate records.

Adapters advertise capabilities. Unsupported hardware is an explicit result, not a fabricated fallback.

## 6. Baseline protocol direction

Baseline is a property of a measurement session and declared energy domain, not a universal constant. The intended protocol uses pre- and post-workload observations, bounded adaptive acquisition, robust summaries, stability and drift diagnostics, and a session profile identifier. It must distinguish:
- stable baseline;
- unstable/transient baseline;
- insufficient observations;
- unavailable baseline source.

The baseline estimate and its uncertainty propagate into incremental-energy uncertainty. The policy must define what happens when pre/post estimates disagree, when workload duration is long, or when background activity is detected. Thresholds must be justified by pilot data and frozen per protocol version, not guessed per run.

Historical baseline protocols remain historical evidence. New experiments record their own protocol identifier and full raw windows.

## 7. Canonical data and persistence

The canonical record is not a CSV row. Use a versioned run manifest plus append-only structured records:

- `RunManifest`: experiment/protocol version, host fingerprint (privacy-safe), OS/kernel, hardware, driver/runtime/model versions, configuration, benchmark and dataset revisions, seeds and timestamps.
- `RawObservation`: source ID, domain, quantity/unit, raw value, monotonic and wall-clock timestamps, counter identity, backend version and quality flags.
- `WorkloadEvent`: workload/process identity, lifecycle events, model/runtime/request metadata and token counts.
- `DerivedMeasurement`: interval, gross/baseline/incremental quantities, formulas, input references, uncertainty and quality.
- `AttributionRecord`: target workload, amount, method, basis, assumptions, coverage and uncertainty.
- `EvaluationRecord`: task/question ID, answer reference, scoring method/version, correctness and adjudication.
- `ArtifactReference`: logs, traces, raw exports, external references and hashes.

Raw observations are immutable. Reprocessing creates new derived records that reference the original inputs and derivation version. CSV, Parquet and JSONL are export/storage adapters chosen for use cases, not the domain model. Historical P5 files may be imported by a one-way legacy importer; new code must not depend on their column layout.

## 8. SLM/LLM experiment architecture

The experiment orchestrator coordinates independent ports:
- model/runtime adapter (Ollama, local inference engine, remote API);
- benchmark adapter (e.g. lm-evaluation-harness and task-specific suites);
- scorer (Accuracy, Exact Match, F1, Pass@1, instruction compliance; human review where needed);
- energy measurement service;
- performance/memory observer;
- statistical analysis/reporting.

Use identical task sets, prompt policy, decoding parameters and comparable hardware conditions where the research question requires it. Record model size as a continuous variable alongside quantization, active parameters for MoE, context, input/output tokens, batch size and runtime. Keep language/task strata separate. Predeclare primary metrics, exclusions, sample-size rationale and analysis. Use paired comparisons where appropriate, confidence intervals, effect sizes and multiplicity-aware interpretation.

Report at least:
`accuracy`, `energy_per_request_j`, `energy_per_correct_answer_j`, `latency`, `ttft`, `tokens_per_second`, `peak_memory_bytes`, uncertainty and coverage. Apply a minimum acceptable quality threshold, then compare candidates on the Pareto frontier.

## 9. Validation strategy

Validation is layered and cannot be collapsed into one green test suite:

1. **Domain tests:** units, finite values, invariants, signed energy, serialization and semantic kinds.
2. **Application tests:** deterministic fakes, failures, cancellation, missing baselines and source changes.
3. **Adapter conformance:** common contract suite per counter/provider.
4. **Metrological validation:** comparison against an independent instrument, bias, repeatability, reproducibility, linearity/range, resolution, drift and uncertainty.
5. **Operational validation:** supported hardware coverage, permissions, resource cleanup and failure reporting.
6. **Scientific validation:** independent benchmark scoring, human agreement where relevant, sample-size/power and statistical uncertainty.
7. **Cross-platform validation:** repeat on multiple real Windows/Linux machines; report capability and limitations per machine.

A unit test with a fake proves software logic only. It does not validate a hardware sensor.

## 10. Migration plan

A. Establish this domain and canonical run schema.  
B. Implement EMI adapter and conformance tests; compare with external reference.  
C. Implement session baseline v2 and uncertainty propagation.  
D. Implement Linux RAPL and GPU providers through the same ports.  
E. Implement workload lifecycle/process-tree observation and explicit attribution strategies.  
F. Implement canonical persistence, experiment orchestration and independent scoring adapters.  
G. Add cloud/network modelled estimates with separate boundaries.  
H. Build reporting and legacy import/export tools; retire old production paths only after equivalence and validation evidence.

Each slice must be independently testable and must not claim scientific validation before its corresponding evidence exists.
