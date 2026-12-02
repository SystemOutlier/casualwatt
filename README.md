# CasualWatt

CasualWatt is a reproducible framework for measuring, deriving and analysing the computational and energy cost of workloads, with a primary research use case in local SLM/LLM inference and a separately qualified path for cloud services.

## Architecture v2

The active redesign is documented in [Architecture v2](docs/architecture/ARCHITECTURE_V2.md). It starts from a typed scientific domain and ports-and-adapters modular monolith. The new architecture does not treat the historical P5 CSV layout as a canonical contract.

Core principles:
- measured, derived, attributed, modelled and external-reference quantities are semantically distinct;
- gross energy, baseline energy, incremental energy and workload allocation are retained separately;
- the energy acquisition source is independent of workload execution and answer scoring;
- raw observations are immutable; derived records carry provenance and algorithm versions;
- platform support is capability-based, not inferred from the operating-system name;
- historical data remain readable through optional importers, not by constraining new domain models.

## Project status

The redesign is incremental. Existing platform-specific measurement implementations are evidence and potential adapters, not architectural constraints. Each adapter must pass independent hardware validation before it can be considered production-ready.

## Development

See [AGENTS.md](AGENTS.md) for the new engineering rules. Python package and test commands will be documented alongside each implemented slice.
