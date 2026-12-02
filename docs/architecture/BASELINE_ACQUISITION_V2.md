# Bounded adaptive baseline acquisition v2

## Scope and separation

The collector in cwEnergyModular/architecture_v2/acquisition.py acquires one
power window. It does not own the platform sensor, start or stop the workload,
choose the pre/post placement, or declare the complete session baseline stable.
The caller must acquire a pre-workload window and a post-workload window with
the same session, method, and domain, then pass both to SessionBaselineAnalyzer.

## Sampling and stopping

The collector receives a callable sampler returning watts. Configuration sets:
- minimum and hard maximum window duration;
- target sample period;
- minimum total samples;
- number of consecutive tail samples used for a local stability diagnostic;
- maximum sample CV accepted for that tail.

Sampling continues until minimum duration and sample count are reached and
the most recent tail meets the CV limit, or until the hard maximum duration
is reached. A zero-mean tail has undefined CV and cannot trigger early stop.
Sampler execution time is included in the observed elapsed time; sleep is
reduced by the time already spent in the sampler to approximate the configured
sample period. The actual monotonic timestamps are retained.

The acquisition result reports locally_stable or max_duration_reached, tail CV,
sample count, and explicit reasons. locally_stable describes only the short
trailing sample block. It is not a statement that the pre/post baseline is
stable: the session analyzer separately evaluates each full window and
pre/post drift.

## Error and hardware boundary

A sampler returning a negative or non-finite value raises an error; it is not
silently treated as zero or discarded. The caller should preserve the failed
acquisition and error in the session record and must not manufacture a valid
baseline from it.

The deterministic tests use an injected clock and fake sampler. They verify
stopping behavior and bounds without sleeping or requiring Windows EMI/RAPL.
They do not establish the real sensor sample rate, measurement accuracy,
driver reliability, or threshold validity.

## Protocol tuning and validation

The current settings are parameters, not scientifically validated universal
constants. Before a release protocol is frozen, run a multi-machine pilot
with independent power reference measurements. Record acquisition overhead,
sample period distribution, tail false-stability rate, pre/post drift,
reproducibility, and missing/failed samples. Then version and preregister the
thresholds and analysis plan.
