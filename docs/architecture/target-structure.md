# CasualWatt — target structure

**Tipo:** vista di struttura (Fase A dell'ADD v2).
**Baseline di riferimento:** `main-integration` a `36098478`; worktree `architecture/rebuild-v2` (`d484f822c`).
**Data:** 2 dicembre 2026.
**Stato:** documento di architettura. Nessuna modifica a codice, test o dataset.

> L'albero obiettivo è quello di `ricerche/architettura software.md` §4 (v0.1),
> aggiornato dal Blueprint v0.3 dopo audit. Non si creano moduli vuoti per
> riempire cartelle (`architettura software.md` §4, coda). Lo stato per cartella
> è verificato sul worktree `rebuild-v2`.

## 1. Albero obiettivo

```
casualwatt/
│
├── pyproject.toml
├── README.md
├── CHANGELOG.md
│
├── src/
│   └── casualwatt/
│       │
│       ├── __init__.py
│       ├── cli.py
│       ├── api.py
│       │
│       ├── core/            # modelli, contratti, enum, eccezioni, config, orchestrator
│       ├── system/          # detection, hardware, process_tree, cpu/gpu/memory monitor, environment
│       ├── measurement/     # engine, registry, normalization, integration, counter_math, providers/
│       ├── calibration/     # baseline, statistics, stability, extended_baseline, diagnostics
│       ├── attribution/     # engine, incremental, cpu_allocation, gpu_allocation, uncertainty
│       ├── workloads/       # base, ollama, process, python_script, api_client, agent_workflow
│       ├── llm_evaluation/  # runner, models, datasets, benchmarks/, scoring/, token_metrics, adapters/
│       ├── cloud/           # ecologits_adapter, analytical_model, network, model_registry
│       ├── validation/      # reference_tools, comparison, error_metrics, acceptance
│       ├── analytics/       # descriptive, confidence_intervals, paired_tests, pareto, efficiency
│       ├── storage/         # repository, sqlite_store, raw_logger, exporters/
│       └── reporting/       # report_builder, tables, plots
│
├── tests/                   # unit, integration, hardware, scientific, regression, fixtures
├── docs/                    # architecture, methodology, adr, protocols
└── experiments/             # configurations, sample_results
```

## 2. Stato attuale per cartella (worktree `rebuild-v2`)

La tabella distingue ciò che esiste come **codice** da ciò che esiste solo come
**documento** o non esiste ancora. «Parziale» significa che una responsabilità è
coperta ma non nell'organizzazione finale.

| Cartella target | Stato attuale | Evidenza (file:line) |
|---|---|---|
| `core/` (modelli, contratti) | **Parziale** — layer DI legacy `core/contracts/` + `core/models/` (Fase 4, 21-11); dominio v2 in `architecture_v2/domain.py` | `core/contracts/acquisition.py`; `architecture_v2/domain.py:1-375` |
| `system/` (process tree, monitor) | **Parziale** — `energy/process_tree.py` riusato dall'adapter v2; niente `system/` unificato | `adapters/windows_process_tree.py:10-16` |
| `measurement/` (engine, providers) | **Parziale** — `architecture_v2/service.py` + `adapters/{windows_emi,linux_rapl}.py`; manca `registry`/`normalization` dedicati | `service.py:35-183`, `adapters/factory.py:37-64` |
| `calibration/` (baseline) | **Parziale** — `architecture_v2/{baseline,acquisition,baseline_session}.py`; manca `extended_baseline`/`diagnostics` v2 | `baseline.py:105-271`, `acquisition.py:124-232`, `baseline_session.py:37-139` |
| `attribution/` | **Parziale** — logica in `service.py:244-275`; manca scomposizione per estimand (Fase D) | `service.py:244-275` |
| `workloads/` | **Parziale** — `workload.py` (lifecycle) + `observation.py`; `inference.py` (OllamaBackend), `harness.py` (LM Evaluation Harness) | `workload.py:26-68`, `observation.py:46-145`, `inference.py`, `harness.py` |
| `llm_evaluation/` | **Parziale** — `evaluation.py` (record indipendente) + `scoring.py` (scorer robusto ADR-019) | `evaluation.py:20-210`, `scoring.py` |
| `cloud/` | **Presente (Fase G)** — `cloud/{ecologits,analytical,network}.py`, stimandi `modelled` separati | `cloud/ecologits.py`, `cloud/analytical.py`, `cloud/network.py` |
| `validation/` | **Parziale** — `validation.py` (confronto intervalli); manca `reference_tools`/`acceptance` | `validation.py:85-116` |
| `analytics/` | **Parziale** — `paired_statistics.py`, `pareto.py`, `derivation.py` (per-token) | `paired_statistics.py:90-192`, `pareto.py:51-92`, `derivation.py` |
| `storage/` | **Parziale** — `storage.py` (journal) + `export.py`; manca `sqlite_store`/`raw_logger` separati | `storage.py:81-530`, `export.py:13-42` |
| `reporting/` | **Non iniziato** — report builder/tables/plots non implementati | — |
| `measurement/` (providers) | **Presente (Fase E)** — `adapters/{windows_emi,linux_rapl,windows_pawnio,gpu,gpu_secondary}.py` + `capability.py` | `adapters/`, `capability.py` |
| `attribution/` | **Presente (Fase D)** — `attribution.py` (CPU busy-time share, proxy) | `attribution.py`, `service.py:244` |
| `cli.py` / `api.py` (entry points) | **Presente (Fase B)** — `cli.py` (vertical slice); wiring opt-in `--v2-slice` in `main.py` (Fase B.2) | `cli.py`, `main.py` |
| `tests/` | **Presente** — 25 file `tests/test_*_v2.py` + `test_equivalence_v2.py`, `test_main_v2_wiring.py` | — |
| `docs/architecture/` | **Presente** — 10 specifiche + ADD; `adr/` creato in Fase A | questa cartella |
| `experiments/` | **Non presente** come cartella unificata; artefatti in `experiment_results/` | — |

## 3. Regola di evoluzione

- Non si implementano tutti i file subito: la struttura è **finale desiderata**,
  da raggiungere per slice (`architettura software.md` §4; `AGENTS.md` riga 28).
- Ogni slice è indipendente e non dichiara validazione scientifica prima che
  l'evidenza esista (`ARCHITECTURE_V2.md` §10).
- La direzione di dipendenza `domain ← application ← adapters ← entry points`
  preclude a `domain`/`application` l'import di OS, SDK vendor, GUI, database,
  framework di benchmark (`AGENTS.md` riga 19).
- Il codice legacy può essere wrappato durante la migrazione, ma le nuove feature
  non dipendono da schema CSV storico o stato singleton (`AGENTS.md` riga 24).

## 4. Endpoint di produzione (stato)

Dalla Fase B.2 il percorso di produzione ha un wiring **opt-in**: `main.py`
accetta `--v2-slice` e delega gli argomenti successivi al CLI v2
(`cwEnergyModular.architecture_v2.cli`). Il percorso legacy resta il default; il
flag non cambia alcun comportamento esistente. Il composition root
`runner.py:48` resta la via programmatica per un uso librario.

## 5. Specifiche di ambito (02-12-2026)

- `PROVIDERS_V2.md` — capability matrix provider multipiattaforma (ambito 1).
- `CLOUD_ENERGY_V2.md` — modello cloud `modelled` (ambito 2).
- `EVALUATION_HARNESS_V2.md` — benchmark SLM/LLM e robustezza valutatore (ambiti 3–4).
- `sources-matrix.md` — tracciabilità fonte→metodologia→componente→verifica.
- `adr/ADR-001..020` — decision record.

## 6. Mappatura `architecture_v2` → `src/casualwatt/` (senza spostamento fisico)

La struttura `src/casualwatt/` resta l'obiettivo finale; **non** si spostano i file
perché romperebbe i test esistenti (2339 node id). La mappatura dichiara dove ogni
modulo v2 attuale andrà collocato nella struttura target.

| Modulo v2 attuale (`cwEnergyModular/architecture_v2/`) | Destinazione target (`src/casualwatt/`) |
|---|---|
| `domain.py` | `core/models.py`, `core/enums.py` |
| `ports.py` | `core/contracts/` |
| `service.py` | `measurement/engine.py` |
| `runner.py` | `measurement/orchestrator.py` |
| `baseline.py`, `acquisition.py`, `baseline_session.py` | `calibration/` |
| `derivation.py` | `analytics/efficiency.py` |
| `attribution.py` | `attribution/engine.py` |
| `storage.py`, `export.py` | `storage/` |
| `evaluation.py` | `llm_evaluation/runner.py` |
| `scoring.py` | `llm_evaluation/scoring/` |
| `inference.py` | `workloads/ollama.py` |
| `harness.py` | `llm_evaluation/adapters/lm_harness.py` |
| `capability.py` | `measurement/capability.py` |
| `adapters/windows_emi.py`, `linux_rapl.py`, `windows_pawnio.py` | `measurement/providers/` |
| `adapters/gpu.py`, `gpu_secondary.py` | `measurement/providers/gpu/` |
| `adapters/windows_process_tree.py`, `observation.py` | `system/process_tree.py` |
| `cloud/{ecologits,analytical,network}.py` | `cloud/` |
| `paired_statistics.py`, `pareto.py` | `analytics/` |
| `validation.py` | `validation/comparison.py` |
| `cli.py` | `cli.py` |