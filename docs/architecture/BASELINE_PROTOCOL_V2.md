# Session baseline v2 — analysis protocol

## Implemented scope

The pure analyzer is implemented in cwEnergyModular/architecture_v2/baseline.py.
It consumes already-acquired windows matched by session, method and energy
domain. `analyze()` remains the single-window-per-phase compatibility API;
`analyze_blocks()` accepts ordered, non-overlapping pre and post block tuples.

The analyzer does not open hardware, collect samples, or extend a window.
Bounded adaptive collection is a separate acquisition-stage responsibility and
must not be implied by this analysis module.

## Inputs and eligibility

Each window records:
- unique window identifier;
- monotonic start/end bounds;
- ordered power observations in watts.

Observations must be finite, non-negative, strictly time-ordered, and inside
the declared bounds. Both windows must meet the configured minimum sample
count and duration. The protocol thresholds are explicit constructor inputs;
the analyzer does not silently select machine-dependent thresholds.

## Estimator and diagnostics

For each window:
- central power estimate: sample median;
- variability diagnostic: sample standard deviation divided by sample mean,
  expressed as CV percent;
- robust dispersion: median absolute deviation (MAD).

The session estimate is the arithmetic midpoint of the pre- and post-window
medians. Pre/post drift is the absolute difference of those medians divided by
the greater of their absolute midpoint and the configured positive power floor.

A single-window candidate is stable only when both windows meet the
sample/duration minima, both CV values are defined and within the configured
limit, and pre/post drift is within the configured limit. In block mode, every
block must meet the minima; phase central values are medians of block medians,
variability and pre/post drift limits are applied. Every block must also have a
defined within-window CV within the configured limit. A one-block phase uses
its within-window CV for the phase gate. A zero-mean window has undefined CV
and is not accepted as stable by this protocol.

The returned estimator standard error is computed from robust MAD-based
standard errors. In block mode, within-block and between-block components are
combined for each phase before the pre/post midpoint is formed.
This is a statistical estimator component only: it is not sensor calibration
uncertainty, accuracy, or a complete metrological uncertainty budget.

## Integration rule

Only a snapshot marked stable should be eligible for incremental-energy
calculation. The measurement service additionally checks session, method and
domain identity. Keep the diagnostics and reasons with the experiment record;
do not reduce the result to a bare baseline wattage.

## Not yet validated

Thresholds have not been established by a multi-machine pilot. The algorithm
has deterministic unit tests but has not been run against live EMI/RAPL data
or an independent reference meter. The next research step is a pre-registered
pilot to estimate repeatability, background drift, duration effects and
uncertainty coverage, then freeze a protocol version and thresholds.
