# CasualWatt — catalogo dei componenti

**Tipo:** vista componenti (Fase A dell'ADD v2).
**Baseline di riferimento:** `main-integration` a `36098478`; worktree `architecture/rebuild-v2` (`d484f822c`).
**Data:** 2 dicembre 2026.
**Stato:** documento di architettura. Nessuna modifica a codice, test o dataset.

> Ogni riga è ancorata a `file:riga` verificato sul worktree `rebuild-v2`. I
> conteggi dello schema CSV sono verificati via AST (cfr. `overview.md` §6 per la
> divergenza `CSV_COLUMNS` 174→182).

## 1. Mappa dei bounded context

| Bounded context | Modulo/i v2 | Responsabilità | Dipendenze consentite |
|---|---|---|---|
| Measurement (dominio) | `domain.py` | Tipi immutabili, `EnergyKind`, `EnergyReading`, `Attribution`, `MeasurementResult` | solo stdlib (`domain.py:1-7`) |
| Measurement (porte) | `ports.py` | `Clock`, `EnergySource`, `BaselineProvider`, `WorkloadObserver` | `domain` (`ports.py:3`) |
| Measurement (servizio) | `service.py` | `MeasurementService.execute`, allocazione per quota CPU | `domain`, `ports`, `baseline_session` (`service.py:7-13`) |
| Workload | `workload.py`, `observation.py` | Ciclo di vita prepare/start/completion/cleanup; osservazione process tree | `domain` (`workload.py`, `observation.py:8`) |
| Attribution | `service.py:244` (`_attribute`) | Allocazione `cpu_busy_time_proportional_allocation` dichiarata proxy | `domain` |
| Baseline | `baseline.py`, `acquisition.py`, `baseline_session.py` | Analisi pre/post, collector adattivo, workflow monouso | `domain`, `baseline` (`baseline_session.py:12-13`) |
| Persistence/provenance | `storage.py` | `RunManifest`, `CanonicalRunStore` (journal hash-chained, replay, export) | `domain`, `baseline`, `evaluation`, `export` (`storage.py:15-18`) |
| Reporting (export) | `export.py` | `RESULT_CSV_COLUMNS` (24), `measurement_results_csv` | `domain` (`export.py:10`) |
| Evaluation | `evaluation.py` | `EvaluationRecord`, `summarize_evaluations` (join su ID) | `domain` (`evaluation.py:9`) |
| Reporting (statistica) | `paired_statistics.py`, `pareto.py` | Bootstrap task-clustered; frontiera di Pareto | solo stdlib (`paired_statistics.py:8-11`, `pareto.py:4-6`) |
| Validation | `validation.py` | Confronto descrittivo di intervalli, differenza firmata | `domain` (`validation.py:8`) |
| Composition root | `runner.py` | Crea e chiude la sorgente per run; orchestra service + workflow | `adapters.factory`, `baseline_session`, `service`, `workload` (`runner.py:7-12`) |
| Adapter energia | `adapters/windows_emi.py`, `adapters/linux_rapl.py`, `adapters/factory.py` | Implementano `EnergySource` wrappando backend legacy | `ports`, `domain`, `adapters.errors` (`windows_emi.py:12-14`) |
| Adapter process tree | `adapters/windows_process_tree.py` | Implementa `WorkloadObserver` riusando `energy/process_tree.py` | `observation`, `energy.process_tree` (import statico, `:10-16`) |
| **Cloud/Modelled energy** (ambito 2) | previsto Fase G (`cloud/` target) | Stimandi `modelled`: EcoLogits, SweetSpot prefill/decoding, rete; mai sommati al locale | `domain` (`EnergyKind.MODELLED`); vedi `CLOUD_ENERGY_V2.md`, ADR-011/017 |
| **Inference/Benchmark** (ambiti 3–4) | `evaluation.py` + previsto Fase F (`llm_evaluation/` target) | Backend sostituibili, LM Evaluation Harness, scorer robusto; join su ID | `domain` (`evaluation.py:20-210`); vedi `EVALUATION_HARNESS_V2.md`, ADR-018/019/020 |

## 2. Dettaglio per componente (con ancoraggi)

### 2.1 Dominio (`domain.py`)

- `EnergyKind` (`:9-14`): `measured`, `derived`, `attributed`, `modelled`,
  `external_reference`.
- `MeasurementStatus` (`:16-20`): `complete`, `incomplete`, `invalid`,
  `workload_failed`.
- `EnergyReading` (`:58-90`): validazione finitezza e **timestamp UTC-aware**
  obbligatorio (`:78-88`); timestamp naive sollevano errore di validazione.
- `BaselineSnapshot` (`:106-124`), `Attribution` (`:269-279`, `share ∈ [0,1]`),
  `MeasurementResult` (`:282-375`) con `as_dict` (`:306`).
- Vincolo: nessun import di piattaforma (`:1-7`).

### 2.2 Porte (`ports.py`)

- `Clock` (`:5-8`): `monotonic()`, `sleep()`.
- `EnergySource` (`:10-12`): `read() -> EnergyReading` per dominio esplicito e
  non sovrapponibile.
- `BaselineProvider` (`:14-16`): `current(session_id, method, domain)`.
- `WorkloadObserver` (`:18-21`): `begin()`/`finish()`; osserva, non possiede né
  termina processi.

### 2.3 Servizio di misura (`service.py`)

- `MeasurementRequest` (`:16-33`): identità di workload/method/domain/session.
- `MeasurementService.execute` (`:46-183`): legge contatore start, esegue il
  workload, legge contatore end; calcola `E_gross` (`:139`), `E_baseline` solo se
  stabile (`:154-172`), `E_incremental` firmato (`:174-177`).
- `_attribute` (`:244-275`): quota `workload_cpu_s / system_busy_cpu_s`
  (`:269`), `EnergyKind.ATTRIBUTED`, nota «allocation proxy, not direct
  process-level energy measurement» (`:273`).
- Regole: baseline instabile mai sottratta (`:159-161`); lettura incompleta →
  `INCOMPLETE` senza incrementale (`:116-122`).

### 2.4 Workload (`workload.py`, `observation.py`)

- `WorkloadLifecycleAdapter` (`workload.py:26-68`): prepare/start/completion/
  cleanup; `cleanup` gira anche se `prepare` fallisce; **non crea/termina/
  possiede processi** (`:29-31`).
- `ProcessTreeUsageObserver` (`observation.py:46-145`): deriva delta CPU-time da
  snapshot stessa-identità; **non inferisce contatori mancanti come zero**
  (`:50-51`); stati espliciti per identità/provenienza incoerente, CPU-time
  mancante/non monotono, processo terminato.

### 2.5 Baseline (`baseline.py`, `acquisition.py`, `baseline_session.py`)

- `SessionBaselineAnalyzer.analyze_blocks` (`baseline.py:187-271`): mediana per
  fase, CV fra blocchi, drift pre/post, incertezza = errore standard robusto
  dell'estimatore a due finestre (non budget metrologico completo, `:106-110`).
- `CumulativeCounterPowerSampler` (`acquisition.py:23-82`): potenza media da
  delta-J / delta-tempo monotono; **reset/decremento solleva errore, non clampa**
  (`:62-63`, `:81-82`).
- `AdaptiveBaselineWindowCollector` (`acquisition.py:124-232`): raccoglie fino a
  stabilità di coda o limite temporale.
- `BaselineSessionWorkflow.begin/finish` (`baseline_session.py:75-139`): workflow
  monouso pre/post, blocchi ripetuti, finestre non sovrapposte.

### 2.6 Persistenza (`storage.py`)

- `RunManifest` (`:33-78`): host fingerprint **fornito dal chiamante**, mai
  raccolto automaticamente (privacy-safe, `:34`).
- `CanonicalRunStore` (`:81-530`): `create_run` (`:88`), `append_result`
  (`:102`), `replay` (`:131`), `replay_measurement` (`:246`), `export_csv`
  (`:379`), `append_evaluation` (`:385`), `abort_incomplete_transaction`
  (`:481`).
- **Riga finale troncata rifiutata e non riparabile automaticamente**:
  `replay` solleva «incomplete journal line» a `:142-143`.

### 2.7 Export (`export.py`)

- `RESULT_CSV_COLUMNS` 24 colonne (`:13-20`); `measurement_results_csv`
  (`:23-42`) con schema `casualwatt.measurement-result.csv/1`.

### 2.8 Evaluation (`evaluation.py`)

- `EvaluationRecord` (`:20-81`), `EvaluationSummary` (`:85-110`),
  `summarize_evaluations` (`:113-210`): join **solo** su `(run_id, workload_id)`
  (`:131-138`); misure incomplete/invalid non entrano negli aggregati
  (`:173-180`).

### 2.9 Statistica e Pareto (`paired_statistics.py`, `pareto.py`)

- `compare_paired_candidates` (`paired_statistics.py:90-192`): bootstrap
  task-clustered, seed `20261202` (`:95`), 4000 ricampionamenti (`:96`).
- `ParetoCandidate` (`pareto.py:10-41`): **rifiuta ECPC se accuratezza 0**
  (`:40-41`); `pareto_frontier` (`:51-92`).

### 2.10 Validazione (`validation.py`)

- `compare_counter_intervals` (`:85-116`): differenza **firmata** (`:93`),
  `source_independence` = non verificato (`:61`), nessuna soglia decisionale.

### 2.11 Composition root (`runner.py`)

- `MeasurementRunner.run` (`:48-83`): crea la sorgente via factory, la chiude nel
  `finally`, conserva gli errori di chiusura nel risultato.
- **Non chiamato da alcun entry point di produzione** (nessun import di
  `architecture_v2` da `main.py`, `benchmark_v4.py`, `benchmark_unified.py`,
  `tools/`, GUI).

### 2.12 Adapter di piattaforma (`adapters/`)

- `factory.create_energy_source` (`:37-64`): selezione lazy per OS; importa
  `EMICounterBackend` (`:53`) / `RAPLBackend` (`:59`); **nessun fallback** a un
  altro sensore (`:46-48`); `UnsupportedEnergyPlatform` (`:14`).
- `WindowsEMIEnergySource` (`windows_emi.py:17-72`): `method=emi-counter`
  (`:25`), `domain=cpu_package` (`:26`); timestamp UTC (`:75-76`).
- `LinuxRAPLEnergySource` (`linux_rapl.py:13-83`): `method=rapl` (`:22`).
- `WindowsProcessTreeUsageObserver` (`windows_process_tree.py:41-97`): **unico
  adapter con import statico legacy diretto** (`energy.process_tree`, `:10-16`).

## 3. Mappatura attuale → target (azione e rischio)

| Componente attuale (file:line) | Responsabilità attuale | Azione | Rischio | Test di protezione |
|---|---|---|---|---|
| `energy/emi_backend.py` `EMICounterBackend` | Lettura EMI Windows via IOCTL | **Preservare** (wrappato da `adapters/windows_emi.py:17`) | Basso: adapter duck-typed | `tests/test_*_v2.py` EMI fake |
| `energy/calculation.py:774` `CasualWattLocalEnergyProfiler` | Profilo causale per riga (F.0–F.17) | **Preservare** per slice legacy; **rifattorizzare** in `derivation` v2 in Fase D | Medio: formule congelate | suite legacy 2234 + `test_storage_v2` replay |
| `energy/acquisition.py:1138` `EnergySession` singleton | Acquisizione + campioni + GPU + baseline | **Rifattorizzare**: incapsulare dietro factory/session context | Alto: singleton globale | `AcquisitionProvider` contract test |
| `benchmark_v4.py:1812` `run_block` | Sequenza P1.5 | **Sviluppare** orchestratore v2 (`service.py`) parallelo; legacy resta finché non c'è equivalenza | Alto: 3600 righe | regression CSV P5 |
| `casualwatt_csv_export.py:17` `CSV_COLUMNS` (182) | Schema P5 | **Preservare** come exporter; **non** estendere il dominio | Basso | `validate_csv` |
| `baseline_statistics.py` / `extended_baseline.py` | Statistica baseline | **Preservare**; v2 `baseline.py` è il successore | Basso | `test_*_v2` baseline |
| `evaluator.py` / `robust_evaluator.py` | Valutazione risposta | **Preservare**; `evaluation.py` v2 è il record indipendente | Medio | test radice 308 |
| `architecture_v2/*` | Dominio v2 | **Preservare + completare** (manca wiring CLI) | Basso | 16 file `test_*_v2.py` |
| `platform/cpu/{emi,pawnio,rapl}.py` | Adapter CPU v2 | **Preservare**; allineare a `EnergySource` in Fase D | Medio | contract test |

## 4. Documenti di dettaglio per singolo componente

- `EMI_ADAPTER_V2.md` — contratto dell'adapter EMI Windows.
- `BASELINE_ACQUISITION_V2.md` — acquisizione adattiva della finestra di baseline.
- `BASELINE_PROTOCOL_V2.md` — protocollo di analisi pre/post.
- `CANONICAL_STORAGE_V2.md` — storage canonico e replay.
- `EVALUATION_V2.md` — contratto di valutazione del workload.
- `PARETO_V2.md` — analisi di Pareto.
- `SOURCE_VALIDATION_V2.md` — confronto fra sorgenti indipendenti.
- `STATISTICAL_COMPARISON_V2.md` — protocollo di confronto statistico appaiato.
- `PROVIDERS_V2.md` — capability matrix provider multipiattaforma (ambito 1, ADR-016).
- `CLOUD_ENERGY_V2.md` — sottosistema cloud/modelled (ambito 2, ADR-011/017).
- `EVALUATION_HARNESS_V2.md` — backend inferenza, harness, robustezza valutatore (ambiti 3–4, ADR-018/019/020).
- `sources-matrix.md` — matrice fonte→metodologia→componente→verifica.
- `adr/ADR-001..020` — decision record.