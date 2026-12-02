# CasualWatt — engineering rules

These rules govern the new architecture from this revision onward. They replace the previous repository-specific workflow rules.

## Product and scientific principles
1. Prefer scientific validity, explicit assumptions, reproducibility and portability over compatibility with historical implementation details.
2. Never label an estimate, allocation, proxy or model output as a direct physical measurement.
3. Preserve raw observations. Derived values must identify their algorithm, inputs, version and uncertainty where estimable.
4. Keep gross, baseline, incremental, attributed, modelled and external-reference energy distinct.
5. Never clamp a negative measured or derived value to zero merely to make a report look plausible. Flag and explain it.
6. A missing measurement is not zero. Unsupported capability is not a successful measurement.
7. Avoid overlapping energy domains in totals. Record domain boundaries and aggregation rules.
8. Keep benchmark correctness/scoring independent from energy acquisition and performance telemetry.
9. Treat protocol changes as versioned scientific decisions. Do not silently rewrite old experiment records.
10. Prefer capability discovery and explicit unsupported states over platform-name assumptions.

## Architecture
- Modular monolith; dependency direction: domain <- application <- adapters <- entry points.
- Domain and application layers must not import operating-system, vendor SDK, GUI, database or benchmark-framework modules.
- Platform and vendor integrations implement ports. They must not own experiment policy.
- Runtime/process ownership is explicit. Observers do not kill processes they did not create.
- Hardware acquisition, derivation, attribution, scoring, persistence and reporting are separate responsibilities.
- Canonical persistence is versioned structured records; CSV is an export format, not the domain contract.
- Legacy code may be wrapped during migration, but new features must not depend on legacy CSV schemas or singleton state.

## Engineering workflow
- Work on a dedicated feature branch based on the explicitly selected project baseline.
- Make one conceptually coherent commit per architectural decision or implementation slice.
- Add deterministic tests with fakes for domain/application behavior; hardware tests are separately marked and report capability.
- Run the narrow tests first, then the relevant full suite. Report exact commands and outcomes; never imply tests ran if they did not.
- Do not delete historical evidence, datasets or experiments as cleanup without a separate retention decision.
- Never commit secrets, credentials, personal paths or machine-specific configuration.
- Stop and report when evidence contradicts an assumption; do not silently work around it.
