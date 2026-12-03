# CasualWatt — overview dell'architettura v2

**Tipo:** consolidamento della vista di sintesi (Fase A dell'ADD v2).
**Baseline di riferimento:** `main-integration` a `36098478`; worktree di lavoro `architecture/rebuild-v2` (`d484f822c`).
**Data:** 2 dicembre 2026.
**Stato:** documento di architettura. Nessuna modifica a codice, test, dataset o riferimenti congelati.

> Nota di metodo. Questo documento consolida la vista di sintesi già presente in
> `ARCHITECTURE_V2.md` §1–2 e la ricompone con ancoraggi verificati sul worktree
> `rebuild-v2`. Dove un numero citato altrove diverge dal codice verificato, il
> documento riporta il valore verificato e dichiara la divergenza (cfr. §6).

## 1. Obiettivo della ricerca

CasualWatt v2 risponde a due domande distinte senza confonderle:

1. quale energia e quali risorse computazionali ha consumato un sistema/carico di
   lavoro definito in un intervallo riproducibile;
2. quale qualità ha raggiunto quel carico e quale è il costo per risultato corretto.

Il benchmark definisce task, prompt, configurazione modello/runtime e correttezza.
CasualWatt misura il confine energia/prestazioni e vi associa le osservazioni. La
correttezza non è mai incorporata nel misuratore energetico
(`AGENTS.md` righe 8, 19; `ARCHITECTURE_V2.md` §1).

La comparazione primaria SLM/LLM riporta accuratezza per task/dominio, energia per
richiesta, energia per risposta corretta, latenza, TTFT, throughput, memoria di
picco e costo monetario dove affidabile, con soglie di qualità pre-dichiarate e
analisi di Pareto invece di un punteggio composito arbitrario. Se nessuna risposta
è corretta, l'energia per risposta corretta è **indefinita**, non zero né infinito
mascherato da numero finito (`pareto.py:40-41`).

## 2. Stile architetturale

Modular monolith con confini esagonali (Ports & Adapters). La dipendenza è verso
l'interno:

```
Entry points (CLI / API / GUI / experiment runner)
                 |
          Application use cases
                 |
        Pure scientific domain
                 |
        Ports / capability contracts
                 |
      Platform, runtime and storage adapters
```

`domain` e `application` devono essere importabili senza API di Windows, sysfs di
Linux, NVML, AMD SMI, Ollama, client HTTP, database o librerie di benchmark
(`AGENTS.md` riga 19; `ARCHITECTURE_V2.md` §2). Nel codice verificato il dominio è
`architecture_v2/domain.py` (nessun import di piattaforma: solo `dataclasses`,
`datetime`, `enum`, `math`, `typing`, `domain.py:1-7`) e le porte sono
`architecture_v2/ports.py` (solo `typing.Protocol` e tipi di dominio,
`ports.py:1-3`).

### Bounded contexts

- **Measurement:** osservazioni di contatore, campioni di potenza, intervalli di
  tempo, domini energetici, calibrazione e incertezza.
- **Workload:** identità della process tree, ciclo di vita, runtime, modello e
  metadati di richiesta.
- **Attribution:** misura diretta di processo dove supportata; altrimenti modelli
  di allocazione espliciti con assunzioni e incertezza.
- **Evaluation:** dataset, task di benchmark, normalizzazione risposte, scoring,
  adjudication umana e analisi statistica.
- **Experiment:** protocollo, randomizzazione, ripetizioni, warm-up, controlli,
  esclusioni e run manifest.
- **Persistence/provenance:** osservazioni grezze immutabili, record derivati
  versionati, artefatti e manifest.
- **Reporting:** trade-off energia/qualità, frontiera di Pareto, incertezza e
  copertura.

## 3. Semantica dell'energia (obbligatoria)

Ogni grandezza ha un `EnergyKind` e un dominio fisico/computazionale dichiarato
(`domain.py:9-14`): `measured`, `derived`, `attributed`, `modelled`,
`external_reference`. Si tengono distinti:

- `E_gross`: energia osservata nel dominio dichiarato sull'intervallo di misura
  (`service.py:139-140`, `EnergyKind.MEASURED`);
- `E_baseline`: potenza di baseline integrata sull'intervallo comparabile
  (`service.py:166-172`, `EnergyKind.DERIVED`);
- `E_incremental = E_gross − E_baseline`: differenza **firmata**; i negativi
  restano visibili (`service.py:174-177`, `domain.py` non clampa; `AGENTS.md`
  regola 5);
- `E_attributed`: allocazione a un processo con modello dichiarato
  (`service.py:270-274`, `EnergyKind.ATTRIBUTED`).

Una quota di tempo CPU non è misura diretta di energia di processo: porta
denominatore, metodo, assunzione, copertura e incertezza/limiti
(`service.py:270-274`, la nota esplicita «allocation proxy, not direct
process-level energy measurement»). Non si alloca se le osservazioni richieste
sono mancanti o incoerenti (`service.py:252-268`). I domini sovrapponibili non si
sommano (`AGENTS.md` regola 7; `ARCHITECTURE_V2.md` §3).

## 4. Flusso della sessione energetica (v2)

```
MeasurementRunner.run (runner.py:48)
  → create_energy_source (factory.py:37)        [EMI Windows | RAPL Linux]
  → BaselineSessionWorkflow.begin (baseline_session.py:75)   [blocchi pre]
  → WorkloadLifecycleAdapter (workload.py:26)  [prepare→start→completion→cleanup]
  → MeasurementService.execute (service.py:46)
        read counter start → workload → read counter end
        E_gross, E_baseline (solo se stabile), E_incremental firmato, attribution
  → BaselineSessionWorkflow.finish (baseline_session.py:95)  [blocchi post]
  → CanonicalRunStore.append_result (storage.py:102)  [journal hash-chained]
  → export_csv (export.py:23)            [schema casualwatt.measurement-result.csv/1]
```

Dettaglio della pipeline a 9 fasi in `ARCHITECTURE_V2.md` §4; dettaglio del
protocollo di baseline in `BASELINE_PROTOCOL_V2.md` e
`BASELINE_ACQUISITION_V2.md`.

## 5. Stato realizzato vs. progettato

Stato verificato nel worktree `rebuild-v2` (ancoraggi `file:riga`):

- **Dominio e porte:** `domain.py`, `ports.py` — immutabili, senza dipendenze di
  piattaforma.
- **Servizio di misura:** `service.py` — `MeasurementService.execute` coordina
  sorgente, baseline e observer; `_attribute` (`service.py:244`) alloca per quota
  di tempo CPU dichiarata come proxy.
- **Composition root:** `runner.py` — `MeasurementRunner.run` (`runner.py:48`)
  crea e chiude la sorgente per run; **non è chiamato da alcun entry point di
  produzione** (nessun `main.py`, `benchmark_v4.py`, `benchmark_unified.py`,
  `tools/`, GUI importa `architecture_v2`).
- **Baseline session-matched:** `baseline.py`, `acquisition.py`,
  `baseline_session.py` — analizzatore pre/post, collector adattivo, workflow
  monouso.
- **Persistenza canonica:** `storage.py` — journal JSONL hash-chained,
  `replay_measurement`, `export_csv`; **la riga finale troncata è rifiutata e non
  riparabile automaticamente** (`storage.py:142-143`).
- **Export:** `export.py` — `RESULT_CSV_COLUMNS` 24 colonne (`export.py:13`),
  schema `casualwatt.measurement-result.csv/1`.
- **Valutazione indipendente:** `evaluation.py` — join solo su
  `(run_id, workload_id)` (`evaluation.py:131-138`).
- **Statistica appaiata:** `paired_statistics.py` — bootstrap task-clustered,
  seed `20261202`, 4000 ricampionamenti (`paired_statistics.py:90-96`).
- **Pareto:** `pareto.py` — rifiuta ECPC se accuratezza 0 (`pareto.py:40-41`).
- **Validazione sorgenti:** `validation.py` — differenza firmata,
  `source_independence` non verificato (`validation.py:61`, `:85`).
- **Adapter di piattaforma:** `adapters/windows_emi.py` (`emi-counter`,
  `cpu_package`), `adapters/linux_rapl.py` (`rapl`),
  `adapters/factory.py` (import lazy dei backend legacy, nessun fallback a un
  altro sensore, `factory.py:46-48`).

**Fatto di wiring:** `architecture_v2` è una libreria + composition root esercitata
solo dai 16 file `tests/test_*_v2.py`. Il wiring CLI/API è rinviato alla Fase B,
dopo il gate della vertical slice (ADD §9, decisione 1).

## 6. Divergenze fra piano e codice verificato

Il piano ADD (§1.2, §3) e l'handover citano `CSV_COLUMNS` a 174 nomi. Nel worktree
`rebuild-v2` il valore committato (`d484f822c`) è **182** nomi
(`casualwatt_csv_export.py:17`, definizione; conteggio AST verificato). Le 8
colonne aggiunte rispetto a 174 sono le colonne TTFT/provenienza token
(`token_provenance`, `gpu_energy_attributed_raw_j` e le derivate per token/cloud in
coda allo schema). Il valore 174 è la fotografia di `main-integration` a
`36098478`; il worktree `rebuild-v2` porta lo schema a 182. Gli altri conteggi
dello schema P5 coincidono: `BLOCK_SUMMARY_COLUMNS` 36 (`:217`),
`POINT_SUMMARY_COLUMNS` 19 (`:234`), `RUN_METADATA_COLUMNS` 30 (`:348`).

Coerenza con il criterio di completamento della Fase A (ADD §10): i documenti
citano il valore **verificato** (182) e dichiarano la divergenza, invece di
ripetere un numero non verificato sul worktree.

## 7. Documenti correlati

- `system-context.md` — attori, sistemi esterni e confini.
- `components.md` — catalogo consolidato dei bounded context.
- `target-structure.md` — albero `src/casualwatt/` obiettivo con stato attuale.
- `migration-plan.md` — mappatura attuale→target, fasi e diagramma architetturale.
- `adr/ADR-001..020` — decision record (indice in `adr/README.md`).
- `sources-matrix.md` — matrice fonte→metodologia→componente→verifica.
- Ambiti di innovazione integrati (ADD §6): `PROVIDERS_V2.md` (provider
  multipiattaforma, ambito 1), `CLOUD_ENERGY_V2.md` (EcoLogits/SweetSpot/
  TokenPowerBench/rete, ambito 2), `EVALUATION_HARNESS_V2.md` (backend di inferenza,
  LM Evaluation Harness, robustezza del valutatore, ambiti 3–4).
- Specifiche per componente: `EMI_ADAPTER_V2.md`, `BASELINE_ACQUISITION_V2.md`,
  `BASELINE_PROTOCOL_V2.md`, `CANONICAL_STORAGE_V2.md`, `EVALUATION_V2.md`,
  `PARETO_V2.md`, `SOURCE_VALIDATION_V2.md`, `STATISTICAL_COMPARISON_V2.md`.

## 8. Ambiti di innovazione integrati (02-12-2026)

L'ADD integra le innovazioni delle ricerche precedenti (ADD §6, matrice in
`sources-matrix.md`): provider multipiattaforma con capability matrix
(`PROVIDERS_V2.md`, ADR-016); modello cloud `modelled` separato
(`CLOUD_ENERGY_V2.md`, ADR-011/017); benchmark SLM/LLM con backend sostituibili e
LM Evaluation Harness (`EVALUATION_HARNESS_V2.md`, ADR-018); robustezza del
valutatore (ADR-019); distinzione accuratezza benchmark vs generalizzazione
(ADR-020). Ogni nuova funzionalità è collocata nel bounded context appropriato con
porte e adapter solo dove servono realmente: nessuna astrazione inutile.