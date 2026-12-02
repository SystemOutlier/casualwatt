# Statistical comparison protocol v2 — accuracy/energy trade-offs

**Status:** design decision for implementation and thesis protocol; not a claim of completed validation.  
**Applies to:** comparisons of model/runtime/quantization/scaffolding candidates on a fixed benchmark revision.  
**Implementation status:** the current summary exposes item-level Wilson intervals; the paired, task-clustered inference specified here is a planned extension and must not be reported as implemented until its API and tests exist.

## Decision

Use a **paired, task-clustered experimental design** as the primary comparison whenever candidates can be evaluated on the same benchmark items. Do not rank candidates from isolated averages or treat repeated generations of one item as independent benchmark items.

The estimand is the difference between candidate configurations under the same task set, scoring contract, measurement domain, and experimental protocol. Accuracy and energy remain separate outcomes; the primary decision surface is quality, energy per correct answer, and coverage—not a weighted composite score.

## Experimental unit and pairing

- The benchmark item/task is the resampling cluster. Repeated stochastic trials for the same task remain within that cluster.
- Each candidate receives the same task IDs, dataset revision/split, prompt/template version, scorer/version, decoding policy, and declared stopping rules.
- Pair candidate observations by task ID. A missing candidate/task pair is a coverage failure; do not silently use an unpaired subset for the primary comparison.
- Randomize candidate order within blocks or sessions. Record the randomization seed and actual execution order.
- Separate warm-up from scored runs. Warm-up energy and outputs are not included in scored aggregates, but warm-up policy and duration are recorded.
- Repeat across independent measurement sessions when the target claim concerns machine/session variability. Repetitions within one session estimate within-session variability only.
- Hardware, power mode, runtime, model artifact/hash, quantization, prompt, context length, generation limits, and software commit are fixed or explicitly treated as factors.

## Eligibility and exclusions

Predeclare task exclusions and reasons before examining candidate outcomes. Exclusions apply symmetrically to the paired task and are retained in the audit record. Abstention is not an exclusion: it is an attempted response, reduces coverage, and contributes its observed energy to energy-per-correct-answer. Scored accuracy uses correct/(correct + incorrect); all-attempt accuracy uses correct/(correct + incorrect + abstained). Report both.

A measurement enters energy aggregates only if it is complete for the selected energy basis and has the same declared method/domain as the comparison. Never replace unavailable energy with zero, a model prediction, or a value from a different domain. Gross and incremental energy are separate estimands and must be analyzed in separate tables/frontiers.

## Primary metrics

For each candidate and benchmark slice, report:

1. scored accuracy and 95% interval;
2. all-attempt accuracy and 95% interval;
3. scoring coverage and energy-measurement coverage;
4. mean energy per attempted request (J);
5. total energy / number of correct answers (J per correct answer; ECPC);
6. latency, TTFT, throughput, peak memory and monetary cost where the measurement is reliable;
7. energy method, domain, basis, baseline protocol, and quality status.

ECPC is undefined when the observed correct-answer count is zero. Do not encode it as zero or a finite sentinel. Accuracy and ECPC must be shown together: a low ECPC based on a very small success count can be misleading, while the Pareto frontier alone does not establish significance.

## Uncertainty and inferential comparison

- Wilson score intervals may be used for descriptive item-level binomial accuracy when independence is plausible. They are not a substitute for paired or clustered inference.
- The planned primary comparison is a paired bootstrap that resamples task clusters, preserving candidate pairing and all repeated trials within each sampled task. The bootstrap seed, number of resamples, interval method, and cluster definition must be recorded.
- Report confidence intervals for paired differences in accuracy and mean energy/request. For ECPC, recompute the ratio from each resampled aggregate; do not bootstrap precomputed per-item ratios.
- If a resample contains no correct answer for a candidate, its ECPC is undefined. Report the proportion of undefined bootstrap replicates and suppress an interval when the denominator instability makes it uninterpretable; do not silently discard a material fraction and present a falsely precise interval.
- When independent sessions/hardware are part of the target population, task-only resampling is insufficient. Use a hierarchical design (session/machine as higher-level clusters) or report the result as conditional on the tested machine/session.
- Predefine the primary contrasts and multiplicity handling for confirmatory claims. Exploratory Pareto analysis is descriptive and should be labeled as such.

## Baseline and measurement quality

Use the session-matched pre/post baseline protocol recorded in the run manifest. Incremental energy is eligible only when the baseline is stable and method/domain/session identity matches. Retain the signed difference; negative incremental values are diagnostics, not values to clamp.

Baseline CV and pre/post drift are gates, not a complete metrological uncertainty budget. Report raw blocks, acquisition status, duration, sample count, CV, drift, extension count, and rejection reasons. The estimator's uncertainty must not be described as sensor accuracy or as a 95% coverage interval unless independently demonstrated.

## Minimum reporting table

For every candidate/configuration and task category, include: task count; scored/attempted count; accuracy and interval; coverage; complete energy count/coverage; energy basis/method/domain; gross J/request; incremental J/request (if eligible); ECPC; undefined-ECPC rate; median and dispersion of latency; measurement failures/exclusions; session/machine count; protocol and software commit.

## Validation gates before thesis claims

1. **Software gate:** deterministic unit/property tests for pairing, missing pairs, exclusions, abstentions, zero-success samples, mixed domains, and reproducibility from a fixed seed.
2. **Protocol gate:** freeze dataset/scorer/configuration, randomization, warm-up, repetitions, primary metrics, and analysis before collecting confirmatory data.
3. **Repeatability gate:** run repeated sessions and quantify within-session and between-session dispersion.
4. **Reference gate:** compare the chosen energy boundary against an independent instrument where feasible; report agreement and limitations. Software tests do not validate the sensor.
5. **Claim gate:** distinguish software correctness, repeatability, agreement with reference, and external validity. A result on one machine is conditional, not universal.

## Thesis-ready rationale

Pairing controls task difficulty and reduces variance in model comparisons. Cluster resampling prevents repeated generations of the same item from artificially inflating sample size. Separate accuracy, coverage, and energy avoids hiding failure behind a scalar score. Complete-measurement eligibility prevents missing or invalid readings from biasing energy downward. Explicit protocol versions and raw evidence make the analysis reproducible and auditable.

This protocol is a design specification. It becomes an implemented capability only after the paired-analysis module, tests, and CI checks are merged into the working branch; it becomes an empirically validated protocol only after the local multi-session and reference experiments are performed and documented.
