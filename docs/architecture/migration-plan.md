# Piano di migrazione — CasualWatt v2

**Tipo:** piano di migrazione (ADD v2 §3 tabella + §7 fasi).
**Baseline:** `main-integration` `36098478`; worktree `architecture/rebuild-v2` (`d484f822c`).
**Data:** 2 dicembre 2026.
**Stato:** documento di piano. Nessun codice.

## 1. Diagramma architetturale (target v2, con ambiti 1–4)

```mermaid
flowchart LR
    CLI[CLI / GUI / harness] --> App[Application orchestration]
    App --> Session[Measurement session]
    Session --> Base[Adaptive pre/post baseline]
    Session --> Workload[InferenceBackend: Ollama / cloud API / LM-Harness]
    Session --> Observer[Process observer]
    Session --> SourcePort[Energy source port]
    SourcePort --> EMI[Windows EMI]
    SourcePort --> PawnIO[PawnIO MSR]
    SourcePort --> RAPL[Linux RAPL / AMD energy]
    SourcePort --> NVML[NVML / DCGM]
    SourcePort --> AMD[ROCm SMI / hwmon / ADL]
    App --> Cloud[CloudEnergyEstimator: EcoLogits / SweetSpot / rete]
    App --> Domain[Typed estimands and quality status]
    App --> Store[Append-only raw journal + versioned result store]
    Store --> Export[CSV / JSON / Parquet exporters]
    Domain --> Evaluation[Independent scoring: Scorer + EvaluationRecord]
    Evaluation --> Stats[Paired bootstrap + Pareto]
```

La dipendenza resta verso il dominio: adapter ed entry point implementano le
porte; policy e trasformazioni non dipendono da OS, runtime, GUI o schema CSV
storico (`AGENTS.md` righe 18-20).

## 2. Mappatura attuale → target (da ADD §3)

| Componente attuale (file:line) | Azione | Rischio | Test di protezione |
|---|---|---|---|
| `energy/emi_backend.py` `EMICounterBackend` | **Preservare** (wrappato `adapters/windows_emi.py:17`) | Basso | `tests/test_*_v2.py` EMI fake |
| `energy/calculation.py:774` `CasualWattLocalEnergyProfiler` | **Preservare** per slice legacy; rifattorizzare in `derivation` v2 (Fase D) | Medio | suite legacy 2234 + replay `test_storage_v2` |
| `energy/acquisition.py:1138` `EnergySession` singleton | **Rifattorizzare** dietro factory/session context | Alto | `AcquisitionProvider` contract test |
| `benchmark_v4.py:1812` `run_block` | **Sviluppare** orchestratore v2 (`service.py`) parallelo | Alto | regression CSV P5 |
| `casualwatt_csv_export.py:17` `CSV_COLUMNS` (182 worktree; 174 main) | **Preservare** come exporter | Basso | `validate_csv` |
| `baseline_statistics.py` / `extended_baseline.py` | **Preservare**; v2 `baseline.py` successore | Basso | `test_*_v2` baseline |
| `evaluator.py` / `robust_evaluator.py` | **Preservare**; `evaluation.py` v2 record indipendente | Medio | test radice 308 |
| `architecture_v2/*` | **Preservare + completare** (wiring CLI in Fase B) | Basso | 16 file `test_*_v2.py` |
| `platform/cpu/{emi,pawnio,rapl}.py` | **Preservare**; allineare a `EnergySource` (Fase D/E) | Medio | contract test |

## 3. Fasi di migrazione (da ADD §7)

1. **Fase A — Consolidamento documentale.** Documenti + ADR-001..020 + matrice
   fonti. Gate: ADD completo, ADR versionati. **Nessun codice.**
2. **Fase B — Vertical slice EMI→Ollama→CSV.** Gate: replay raw, output v2,
   errori/unavailable espliciti, test contract/hardware separati.
3. **Fase C — Baseline v2.** Gate: test sintetici + campagna di ripetibilità.
4. **Fase D — Derivazione/attribuzione v2.** Gate: equivalenza numerica su
   scenari sintetici.
5. **Fase E — Provider multipiattaforma (ambito 1).** RAPL/Powercap, AMD energy,
   PawnIO, NVML/DCGM, ROCm SMI/hwmon/ADL, PowerJoular come riferimento. Gate:
   contract test per provider + capability matrix; nessun doppio conteggio.
6. **Fase F — Valutazione e reporting (ambiti 3–4).** `InferenceBackend`,
   LM Evaluation Harness, scorer robusto; Pareto/bootstrap; ECPC. Gate: replay da
   artefatti, analisi appaiata, distinzione benchmark/generalizzazione.
7. **Fase G — Modello cloud (ambito 2).** EcoLogits, SweetSpot (prefill/decoding),
   TokenPowerBench riferimento, rete separata. Gate: test sintetici; no somme fra
   perimetri; no accuratezza paper senza replica.
8. **Fase H — Ritiro legacy.** Solo dopo equivalenza/validazione; retention
   separata. Gate: differenze spiegate o equivalenza.

## 4. Vincoli

- Una slice per volta; la catena legacy resta operativa finché non c'è equivalenza.
- Nessun push/merge senza autorizzazione; no modifiche distruttive.
- Ogni fase ha gate verificabile; nessuna fase dépend da un gate aperto.
- Non si claim validazione scientifica prima dell'evidenza corrispondente
  (ADR-015).