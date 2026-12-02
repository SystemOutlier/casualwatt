# Independent-source comparison v2

`compare_counter_intervals()` compares two cumulative-counter deltas over a
declared common physical boundary. It rejects identical method identifiers,
domain mismatches, boundary mismatches, identity changes within either source,
non-positive intervals and counter decreases. It returns the signed difference
(`primary - reference`), the relative difference against the absolute reference
energy, interval durations, and UTC start/end offsets where both adapters
provide timestamps. A zero reference energy has no relative percentage.

If all four interval edges provide uncertainty values, the function combines
them by root-sum-square. This assumes independent standard uncertainty
estimates at each edge and across the two sources. The result remains
descriptive: it has no pass/fail verdict, acceptance band, or method-selection
effect. Different method identifiers do not prove physical independence;
`source_independence` remains `unverified` and the experimenter must document
the reference instrument and its traceability. The function does not align or
shift intervals to improve agreement; the recorded time offsets and durations
expose the observed mismatch.

The tests use synthetic counter readings. No external reference meter was
connected for this software slice, so it establishes only comparison logic.
Physical validation still requires measurements from an independent instrument
on the same declared boundary, plus a preregistered acquisition and analysis
protocol. EMI/RAPL and a reference reading describe the same energy boundary;
they must not be added as separate energy domains.
