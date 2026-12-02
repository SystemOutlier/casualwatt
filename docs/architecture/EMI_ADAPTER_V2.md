# Windows EMI adapter — v2 contract

## Status

The first platform adapter is implemented in
cwEnergyModular/architecture_v2/adapters/windows_emi.py. It wraps the existing
EMI backend on main-integration; it does not replace or rewrite that backend.

## Mapping

- Legacy backend: EMICounterBackend.read_domains().
- One call returns a domain map; the adapter selects the metadata-resolved pkg
  entry, whose tuple is (cumulative_j, driver_timestamp_100ns, raw_pWh).
- v2 method: emi-counter.
- v2 domain: cpu_package.
- Raw unit: pWh; raw count is retained as received.
- Acquisition timestamp: injected/default Python monotonic clock, sampled after
  the IOCTL call. The EMI timestamp is not converted into Python monotonic time:
  the shared clock epoch has not been demonstrated.
- Counter identity: device path + hardware metadata + channel name/unit.
- Uncertainty: None until a defensible counter uncertainty model is established.

## Failure behavior

Unavailable backend, failed read, or absent PKG domain raises
EnergySourceUnavailable. It never converts an error into a 0-J observation.
A true cumulative zero is valid. The adapter delegates close() to the backend.

## Test boundary

The adapter tests use a fake backend and verify mapping, raw-unit preservation,
zero-vs-failure semantics, identity availability, and resource close behavior.
They do not test Windows IOCTLs, driver availability, timestamp accuracy,
counter reset/wrap behavior, or agreement with an external power meter.

## Follow-up validation required

1. Confirm repeated EMI samples are monotonic under ordinary load.
2. Exercise suspend/resume and device reopen; identify how backend counter
   discontinuities propagate to v2 invalid-window detection.
3. Characterize IOCTL latency and its contribution to workload window boundaries.
4. Compare package energy against an independent instrument over idle, CPU load,
   short and long workloads, and repeat sessions.
5. Test supported Windows hardware and explicitly record unsupported cases.
