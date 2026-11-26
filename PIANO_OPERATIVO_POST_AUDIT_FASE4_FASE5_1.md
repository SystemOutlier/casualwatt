# CASUALWATT — PIANO OPERATIVO POST-AUDIT FASE 4 / FASE 5.1

**Data**: 2026-11-22  
**Riferimento**: Audit Master Post-Fase 4 / Fase 5.1 (completato 2026-11-22 15:34)  
**Stato repository**: Branch `emenda-8`, HEAD `e5cb622f1`, 7 file modificati, 40+ non tracciati  
**Modalità**: READ-ONLY — Nessuna modifica eseguita, nessun test runnato (eccetto `--collect-only` e `_verify_equiv.py`)

---

## 1. SINTESI DELLO STATO ATTUALE

### 1.1 Architettura Fase 4 — VERIFICATA
- **Separazione completa**: `core/contracts/acquisition.py` (protocollo) → `energy/acquisition.py` (acquisizione) → `energy/calculation.py` (calcolo)
- **Adapter DI**: `_EnergySessionAsProvider` implementa `AcquisitionProvider` delegando a singleton `SESSION`
- **Equivalenza numerica**: 8 scenari × 65 campi = 520 confronti, **0 differenze**
- **Re-export compatibilità**: `energy_session.py` e `local_energy.py` sono thin wrapper

### 1.2 Criticità Bloccanti (3/5)
| # | Criticità | Tipo | Stato |
|---|-----------|------|-------|
| 1 | Anello 4 P4.9: definizione ambigua | Metodologico | **BLOCCANTE / DECISIONE APPROVATA (Opzione A)** |
| 2 | Piano P4.4 non versionato | Procedurale | **BLOCCANTE / DECISIONE APPROVATA (plan_history/)** |
| 5 | Campione P6.7 incompleto (0 annotazioni umane) | Scientifico/Operativo | **BLOCCANTE / DECISIONE APPROVATA (annotazioni reali)** |

### 1.3 Criticità Tecniche Minori (2/5)
| # | Criticità | Tipo | Stato |
|---|-----------|------|-------|
| 3 | Background Monitor: vocabolario/artefatti discordanti | Codice | **PARZIALMENTE VERIFICATO** |
| 4 | `baseline_backend` assente in serializzazione | Codice | **PARZIALMENTE VERIFICATO** |

### 1.4 Rischio Architetturale Residuo
- **Accessi a membri privati GPU** in `calculation.py`: `self.session._gpu` (2×), `_gpu_idle_identity`, `_gpu_identity()` — non coperti da `AcquisitionProvider`

### 1.5 Test Suite
- 2072 test raccolti (`--collect-only`)
- 4 skip noti (3 RAPL Linux, 1 `ecologits`)
- 39 fallimenti storici `warmup_convergent` (da riverificare: funzione esiste in `machine_state.py:229`)
- Preflight P4.4 fallisce (atteso: percorso mutato)

---

## 2. MATRICE DELLE CRITICITÀ

| Criticità | Problema | File Chiave | Decisione | Stato |
|-----------|----------|-------------|-----------|-------|
| **1. Anello 4** | Due definizioni contraddittorie nel protocollo congelato | `protocollo_v4_20261024.md` (righe 240, 2475, 2506, 2921, 3036), `validation_chain.py`, `human_calibration_gate.py` | **APPROVATA: Opzione A** — Anello 4 = sottrazione P4.5 (`bias_declared`); Gate umano = Gate 2 separato | **RISOLTA / DA IMPLEMENTARE** |
| **2. Piano P4.4** | `git_head` stantio, preflight fallisce ad ogni commit | `experiment_results/p44_gate_20261109/plan.json`, `tools/run_gate_p44.py`, `tests/test_preflight_gate_p44.py` | **APPROVATA: plan_history/ append-only** — copie fisiche, piano originale conservato | **RISOLTA / DA IMPLEMENTARE** |
| **3. Background Monitor** | Vocabolario `stable/unstable` vs `BACKGROUND_*`, schema JSON eterogeneo | `background_monitor.py`, `validation_chain.py`, `benchmark_v4.py`, `results/background_monitor.json` | Non richiesta — Correzione tecnica | **DA IMPLEMENTARE** |
| **4. baseline_backend** | Campo protocollo P1.3 non serializzato | `core/contracts/acquisition.py`, `energy/acquisition.py`, `energy/calculation.py`, `casualwatt_csv_export.py` | **APPROVATA con riserva** — Campo introdotto, ma NON coincide automaticamente con `source_method`; verificare semantica sorgenti/fallback prima | **DA IMPLEMENTARE (con verifica preliminare)** |
| **5. P6.7** | Campione 40 item senza annotazioni umane reali | `human_calibration_gate.py`, `human_calibration_sample.jsonl`, `compute_annotator_agreement.py` | **APPROVATA** — Annotazioni umane reali, cieche, 2 annotatori + adjudication obbligatoria | **RISOLTA / LAVORO UMANO RICHIESTO** |

---

## 3. DECISIONI DELL'AUTORE — APPROVATE (2026-11-22)

### 3.1 Decisione 1 — Anello 4 P4.9: **OPZIONE A APPROVATA**

**Definizione canonica**: Anello 4 = **Sottrazione load-versus-control P4.5** (`bias_declared`)

**Conseguenze**:
- `energy_chain_status` (Gate 1, P4.9) e `scoring_status` (Gate 2, P6.7) **devono rimanere indipendenti**
- Una campagna può avere `energy_chain_status = validated` ma `scoring_status = gated`
- La validazione del giudice umano (P6.7) è **Gate 2 separato**, non Anello 4

**Interventi documentali richiesti** (correzione tracciabile, no alterazione storico emende):
- `protocollo_v4_20261024.md` righe 240-242, 3036-3038: marcare come deprecata la definizione "anello 4 = validazione giudice"
- Mantenere intatta la Tabella correttiva (righe 2921-2956) che già dichiara l'errore
- Non riscrivere `validation_chain.py` (già allineato a Opzione A)

---

### 3.2 Decisione 2 — Versionamento Piano P4.4: **PLAN_HISTORY/ APPROVATO**

**Principio**: Versionamento append-only tramite `experiment_results/plan_history/`

**Implementazione**:
- **Copie fisiche** (no symlink) per compatibilità Windows 11
- Piano originale `p44_gate_20261109/plan.json` **conservato integralmente** (no modifica retroattiva)
- Ogni nuova versione: `plan_YYYYMMDD_<git_head_short>.json` in `plan_history/`
- File indice: `plan_history/index.json` mappa `campaign_id → plan_file`

**Campi obbligatori per versione**:
- `plan_id`, `git_head` (SHA completo), `parent_plan_id`, `runner_sha256`
- `measurement_paths` (da `PERCORSO_MISURA` in `run_gate_p44.py:361`)
- `created_at` (ISO 8601), `author`, `notes`

**Guardia preflight** (`run_gate_p44.py`):
- Verifica esistenza piano referenziato in `plan_history/`
- Confronta `git_head` solo per percorsi in `measurement_paths`
- Se percorsi mutati → richiede nuova versione (non fallimento silenzioso)

---

### 3.3 Decisione 3 — P6.7 Annotazioni Umane: **CONFERMATA**

**Obbligo**: Annotazioni umane **reali, indipendenti, cieche** — 40 item stratificati (14 number, 13 short_text, 13 free_text), 2 annotatori, adjudication disaccordi

**Vietato**: Fixture, annotazioni sintetiche, giudizi LLM come sostituto

**Prerequisito**: Istruzioni e regole di annotazione **congelate prima** della raccolta

**Flusso artefatti confermato**:
1. Manifest fase 0 = `calibration_sample_template()` popolato → commitato
2. `compute_annotator_agreement.py` → `human_calibration_agreement_report.json` + `human_calibration_judge_comparison.json`
3. `calibration_gate_summary.py` → `calibration_gate_summary.json` con `integrated_status`

---

### 3.4 Decisione 4 — `baseline_backend`: **APPROVATA CON RISERVA**

**Campo introdotto**: Sì, in `AcquisitionProvider` → `LocalEnergyResult` → CSV

**Riserva critica**: **NON si assume coincida automaticamente con `source_method`**

**Verifiche preliminari obbligatorie prima implementazione**:
1. Semantica di tutte le sorgenti (EMI, PawnIO, RAPL, energy-file)
2. Comportamento fallback (cambio backend durante sessione)
3. Cambio backend tra calibrazione e misura
4. Campo deve identificare **sorgente effettivamente usata per la baseline**

**Nessuna modifica** a formule energetiche, calibrazione, attribuzione.

---

## 4. INTERVENTI TECNICI PROPOSTI

### 4.1 Intervento T1 — `baseline_backend` Serializzazione (Criticità 4) — **APPROVATO CON RISERVA (Decisione 4)**

| Aspetto | Dettaglio |
|---------|-----------|
| **Problema** | Protocollo P1.3 (riga 550) richiede `baseline_backend` quando si usa fallback; codice non lo serializza |
| **Evidenza audit** | `source_method` esiste in `acquisition.py:1315` ma non propagato a CSV |
| **File interessati** | `core/contracts/acquisition.py` (+ property), `energy/acquisition.py:1718` (impl), `energy/calculation.py:165,417` (result), `casualwatt_csv_export.py:17-204` (CSV) |
| **Modifica proposta** | 1. Aggiungere `baseline_backend` property in `AcquisitionProvider` → **da definire dopo verifica semantica** (non automaticamente `source_method`)<br>2. Implementare in `_EnergySessionAsProvider`<br>3. Aggiungere `baseline_backend: str = ""` in `LocalEnergyResult`<br>4. Popolare in `profile_window()` dal campo sorgente baseline effettiva<br>5. Aggiungere in coda a `CSV_COLUMNS` (migrazione header per nome) |
| **Comportamento da preservare** | Nessun calcolo energetico modificato; `source_method` identifica il backend della misura |
| **Valori ammessi** | **Da verificare**: `emi-counter`, `pawnio-counter`, `rapl`, `energy-file`, `""` + eventuali valori per fallback/switch backend |
| **Verifiche preliminari OBBLIGATORIE (Decisione 4)** | 1. Semantica di tutte le sorgenti (EMI, PawnIO, RAPL, energy-file)<br>2. Comportamento fallback (cambio backend durante sessione)<br>3. Cambio backend tra calibrazione e misura<br>4. Campo deve identificare **sorgente effettivamente usata per la baseline** |
| **Test necessari** | `test_provenienza_contatore.py`, `test_energy_corrections.py` (verifica colonna presente e popolata) |
| **Criterio completamento** | Colonna `baseline_backend` presente in CSV, popolata con sorgente baseline effettiva per ogni riga, migrazione header per nome funziona su CSV preesistenti |

---

### 4.2 Intervento T2 — Background Monitor Normalizzazione (Criticità 3)

| Aspetto | Dettaglio |
|---------|-----------|
| **Problema** | `validation_chain.background_monitor()` accetta `stable/unstable/insufficient_data` ma artefatto JSON scrive valori grezzi; schema eterogeneo (primo record senza `timestamp`) |
| **Evidenza audit** | `background_monitor.py:180-240` mappa a `BACKGROUND_*`; `benchmark_v4.py:2955-2975` scrive `unstable`; `results/background_monitor.json` primo record anomalo |
| **File interessati** | `background_monitor.py` (`record_block_verdict`, `_map_verdict`), `benchmark_v4.py` (scrittura JSON), `validation_chain.py` (accettare anche valori grezzi per retrocompatibilità) |
| **Modifica proposta** | 1. In `record_block_verdict`: mappare `local_verdict`/`global_verdict` a token `BACKGROUND_*` **prima** di serializzare<br>2. Garantire `timestamp` sempre presente (già c'è `time.monotonic()`)<br>3. Normalizzare posizione `batch_id` (sempre presente, opzionale ma coerente)<br>4. In `validation_chain.background_monitor()`: accettare anche `stable/unstable/insufficient_data` per retrocompatibilità con artefatti storici |
| **Comportamento da preservare** | Informazioni diagnostiche (`local_diff`, `global_diff`, `overhead_s`) invariate; vocabolario chiuso `BACKGROUND_*` canonico |
| **Versione schema** | Non necessaria: campi identici, solo valori normalizzati; retrocompatibilità via accettazione valori grezzi |
| **Test necessari** | Verificare che `validation_chain.background_monitor()` processi correttamente sia artefatti vecchi (`unstable`) che nuovi (`BACKGROUND_LOCAL_UNSTABLE`) |
| **Criterio completamento** | Tutti i record in `background_monitor.json` hanno `timestamp`, `batch_id` coerente, verdetti in vocabolario `BACKGROUND_*`; `validation_chain` processa senza errori sia storico che nuovo |

---

### 4.3 Intervento T3 — Dipendenza GPU Privata (Rischio Architetturale)

| Aspetto | Dettaglio |
|---------|-----------|
| **Problema** | `calculation.py` accede a `self.session._gpu` (2×), `_gpu_idle_identity`, `_gpu_identity()` — non in `AcquisitionProvider` |
| **Evidenza audit** | Righe 976, 1069, 1070, 1071-1072 di `calculation.py` |
| **File interessati** | `core/contracts/acquisition.py` (estendere protocollo), `energy/acquisition.py` (implementare in `_EnergySessionAsProvider`), `energy/calculation.py` (usare protocollo) |
| **Modifica proposta** | **Opzione A (RACCOMANDATA)**: Estendere `AcquisitionProvider` con:<br>```python<br>@property<br>def gpu_monitor(self) -> Optional[GpuMonitorProtocol]: ...<br>@property<br>def gpu_idle_identity(self) -> Optional[Tuple[str, str, str]]: ...<br>def gpu_identity(self) -> Optional[Tuple[str, str, str]]: ...<br>```<br>Implementare in `_EnergySessionAsProvider` delegando a `self._session()._gpu` ecc.<br>In `calculation.py`: sostituire accessi privati con chiamate al protocollo |
| **Comportamento da preservare** | Attribuzione GPU identica (whole-device, catena `nvml-energy` → `nvml-power-integral`, baseline validata solo se identità conservata) |
| **Test necessari** | `test_energy_corrections.py` (verifica `gpu_idle_provenance`), `test_gpu_nvml_energy.py`, `test_gpu_amdsmi.py`, `test_gpu_skew_and_gui_message.py` |
| **Criterio completamento** | `calculation.py` non accede più a membri privati `_gpu*`; tutti i test GPU passano; equivalenza `_verify_equiv.py` confermata (0 differenze) |

---

### 4.4 Intervento T4 — Warmup Convergent (Test Fallimenti Storici)

| Aspetto | Dettaglio |
|---------|-----------|
| **Problema** | 39 fallimenti storici per `AttributeError: module 'machine_state' has no attribute 'warmup_convergent'` |
| **Evidenza audit** | `benchmark_v4.py:2430` chiama `ms.warmup_convergent()`; funzione **esiste** in `machine_state.py:229` |
| **Verifica necessaria** | Controllare se `machine_state.py` è importato correttamente in `benchmark_v4.py`; se i test importano il modulo giusto |
| **File interessati** | `benchmark_v4.py` (import), `machine_state.py` (definizione), `tests/test_warmup_convergent.py`, `tests/test_warmup_convergent_flag.py`, `tests/test_warmup_cv.py` |
| **Nota** | Non è un intervento da pianificare qui — va verificato prima se è un problema di import o se la funzione è stata aggiunta dopo i fallimenti |

---

## 5. FILE COINVOLTI E RESPONSABILITÀ

| File | Criticità | Tipo Intervento | Responsabilità |
|------|-----------|-----------------|----------------|
| `protocollo_v4_20261024.md` | 1 | Documentale (decisione autore) | Autore |
| `experiment_results/p44_gate_20261109/plan.json` | 2 | Conservazione (no modifica) | — |
| `cwEnergyModular/tools/run_gate_p44.py` | 2 | Procedurale (guardia versionamento) | Sviluppatore |
| `cwEnergyModular/tests/test_preflight_gate_p44.py` | 2 | Test (aggiornare aspettative) | Sviluppatore |
| `cwEnergyModular/background_monitor.py` | 3 | Codice (normalizzazione) | Sviluppatore |
| `cwEnergyModular/benchmark_v4.py` | 3 | Codice (scrittura JSON) | Sviluppatore |
| `cwEnergyModular/validation_chain.py` | 3 | Codice (retrocompatibilità) | Sviluppatore |
| `cwEnergyModular/core/contracts/acquisition.py` | 3, 4 | Contratto (estensioni) | Sviluppatore |
| `cwEnergyModular/energy/acquisition.py` | 3, 4 | Implementazione (provider) | Sviluppatore |
| `cwEnergyModular/energy/calculation.py` | 3, 4 | Calcolo (uso protocollo) | Sviluppatore |
| `cwEnergyModular/casualwatt_csv_export.py` | 4 | Export (colonna nuova) | Sviluppatore |
| `cwEnergyModular/human_calibration_gate.py` | 5 | Logica gate (già completa) | — |
| `experiment_results/human_calibration_sample.jsonl` | 5 | Dati (completare annotazioni) | Annotatori umani |
| `cwEnergyModular/tools/compute_annotator_agreement.py` | 5 | Tool (già completo) | — |

---

## 6. DIPENDENZE E ORDINE DI ESECUZIONE

```
┌─────────────────────────────────────────────────────────────┐
│  FASE 0: DECISIONI AUTORE (prerequisito per tutto)          │
│  ├─ Decisione 1: Anello 4 = Sottrazione (Opzione A)        │
│  ├─ Decisione 2: Versionamento piano = plan_history/       │
│  ├─ Decisione 3: Annotazioni umane reali richieste         │
│  └─ Decisione 4: baseline_backend = source_method          │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FASE 1: CORREZIONI TECNICHE INDIPENDENTI (parallele)       │
│  ├─ T1: baseline_backend serializzazione                   │
│  ├─ T2: Background Monitor normalizzazione                 │
│  └─ T3: Dipendenza GPU privata → protocollo pubblico       │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FASE 2: VERIFICA REGRESSIONE POST-CORREZIONI               │
│  ├─ python _verify_equiv.py  → 0 differenze                │
│  ├─ pytest cwEnergyModular -q -o addopts='' → 0 fallimenti │
│  │   (eccetto skip noti e preflight P4.4 se piano non aggiornato)│
│  └─ pytest tests/test_shared_components_v4.py -v → pass    │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FASE 3: AGGIORNAMENTO PIANO P4.4 (dopo Decisione 2)       │
│  ├─ Creare plan_history/ con piano originale               │
│  ├─ Generare nuova versione piano per HEAD corrente        │
│  ├─ Aggiornare guardia preflight per nuovo schema          │
│  └─ pytest test_preflight_gate_p44.py → pass               │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FASE 4: PREPARAZIONE P6.7 (dopo Decisione 3)              │
│  ├─ Completare human_calibration_sample.jsonl (annotatori) │
│  ├─ Eseguire compute_annotator_agreement.py                │
│  ├─ Verificare Gate 2 output (scoring_status per ramo)     │
│  └─ Eseguire calibration_gate_summary.py (Gate 3)          │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FASE 5: PRE-CAMPAGNA WINDOWS 11 (autorizzazione finale)   │
│  ├─ Verifica completa suite regressione                    │
│  ├─ Validazione wattmetro (tools/wattmeter_validation.py)  │
│  ├─ Confronto CodeCarbon (tools/compare_codecarbon_gate.py)│
│  └─ Autorizzazione esplicita per avvio campagna            │
└─────────────────────────────────────────────────────────────┘
```

---

## 7. RISCHI DI REGRESSIONE

| Rischio | Probabilità | Impatto | Mitigazione |
|---------|-------------|---------|-------------|
| **T1/T2/T3 rompono equivalenza numerica** | BASSA | ALTO | `_verify_equiv.py` dopo ogni intervento; 520 campi confrontati |
| **Estensione `AcquisitionProvider` rompe DI** | MEDIA | MEDIO | Test `test_shared_components_v4.py` verifica compatibilità runner v4 |
| **Nuova colonna `baseline_backend` rompe CSV legacy** | BASSA | BASSO | Migrazione header per nome (`ensure_header`); celle nuove = vuote |
| **Normalizzazione Background Monitor perde diagnostica** | BASSA | BASSO | Campi `local_diff`, `global_diff`, `overhead_s` preservati; solo verdetti mappati |
| **Piano versionato non riconosciuto da preflight** | MEDIA | ALTO | Test `test_preflight_gate_p44.py` aggiornato per nuovo schema |
| **Annotazioni umane non completate in tempo** | ALTA | BLOCCANTE | Pianificare sessioni annotatori prima di Fase 4; fixture non ammesse |

---

## 8. TEST DA ESEGUIRE DOPO OGNI INTERVENTO

| Intervento | Test Comando | Criterio Pass |
|------------|--------------|---------------|
| **T1 baseline_backend** | `pytest tests/test_provenienza_contatore.py -v`<br>`pytest tests/test_energy_corrections.py::test_gpu_idle_provenance -v` | Colonna presente in CSV, popolata correttamente |
| **T2 Background Monitor** | `pytest tests/test_background_monitor.py -v` (se esiste)<br>`python -c "from validation_chain import background_monitor; print(background_monitor('unstable', 'stable'))"` | `BACKGROUND_LOCAL_UNSTABLE`; retrocompatibilità OK |
| **T3 Dipendenza GPU** | `pytest tests/test_energy_corrections.py -v`<br>`pytest tests/test_gpu_nvml_energy.py -v`<br>`pytest tests/test_gpu_amdsmi.py -v`<br>`python _verify_equiv.py` | Tutti passano; 0 differenze equivalenza |
| **Post Fase 1 (tutti)** | `python _verify_equiv.py`<br>`pytest cwEnergyModular -q -o addopts=''` | 0 differenze; 0 fallimenti (ecc. skip noti) |
| **Fase 3 Piano P4.4** | `pytest tests/test_preflight_gate_p44.py::test_preflight_reale_piano_terza_campagna -v` | Passato (piano versionato correttamente) |
| **Fase 4 P6.7** | `python tools/compute_annotator_agreement.py --help`<br>`python tools/calibration_gate_summary.py --help` | Tool eseguibili, output JSON validi |

---

## 9. VERIFICHE COMPATIBILITÀ E MIGRAZIONE ARTEFATTI

### 9.1 CSV Risultati (Schema P5)
- **Migrazione header per nome**: `casualwatt_csv_export.py:ensure_header()` già implementata
- **Nuova colonna `baseline_backend`**: Aggiunta in coda a `CSV_COLUMNS` → celle vuote su CSV preesistenti
- **Nessuna rottura**: Lettori CSV che usano `DictReader` o accesso per nome non impattati

### 9.2 Background Monitor JSON
- **Retrocompatibilità**: `validation_chain.background_monitor()` accetta sia `unstable` che `BACKGROUND_LOCAL_UNSTABLE`
- **Artefatti storici**: Restano leggibili; nuovi artefatti normalizzati
- **Schema versioning**: Non necessario (stessi campi, valori normalizzati)

### 9.3 Piano P4.4
- **Piano originale**: Conservato in `plan_history/plan_20261109_0fa2768f.json`
- **Nuove versioni**: `plan_history/plan_YYYYMMDD_<sha_short>.json`
- **Indice**: `plan_history/index.json` mappa `campaign_id → plan_file`
- **Preflight**: Legge `measurement_paths` dal piano referenziato, non hardcoded

### 9.4 Campione P6.7
- **Schema canonico**: `calibration_sample_template()` definisce 8 campi obbligatori
- **Fixture attuale**: 6 campi → va completata con `annotations` + `adjudicated`
- **Nessuna migrazione**: Nuovo campione sovrascrive/affianca il fixture (stesso path)

---

## 10. ATTIVITÀ CHE RICHIEDONO INTERVENTO UMANO

| Attività | Descrizione | Tempo Stimato | Dipendenze |
|----------|-------------|---------------|------------|
| **Annotazioni umane P6.7** | 2 annotatori × 40 item (14 number, 13 short_text, 13 free_text), ciechi, con adjudication disaccordi | 4-8 ore totali | Decisione 3 confermata; campione template pronto |
| **Validazione wattmetro** | Esecuzione `tools/wattmeter_validation.py` su hardware con wattmetro AC/DC | 2-4 ore | Hardware wattmetro disponibile; pre-campagna autorizzata |
| **Decisioni autore** | 4 decisioni documentate (Sezione 3) | 1 sessione | Nessuna |

**Nota**: Le annotazioni **non possono essere delegate a fixture, LLM o sintetiche**. La validità scientifica del Gate 2 richiede ground truth umano reale.

---

## 11. PREREQUISITI PER LA PRE-CAMPAGNA WINDOWS 11

| Prerequisito | Stato | Verifica |
|--------------|-------|----------|
| **Decisione 1: Anello 4 = Sottrazione (Opzione A)** | ✅ **APPROVATA** | Decisione documentata Sezione 3.1 |
| **Decisione 2: Versionamento piano = plan_history/** | ✅ **APPROVATA** | Decisione documentata Sezione 3.2 |
| **Decisione 3: Annotazioni umane reali confermate** | ✅ **APPROVATA** | Decisione documentata Sezione 3.3 |
| **Decisione 4: baseline_backend (con riserva)** | ✅ **APPROVATA CON RISERVA** | Decisione documentata Sezione 3.4; verifica semantica preliminare obbligatoria |
| T1: baseline_backend serializzato (post-verifica) | ⏳ **PENDENTE** | Test `test_provenienza_contatore.py` pass; valori da sorgente baseline effettiva |
| T2: Background Monitor normalizzato | ⏳ **PENDENTE** | Artefatti JSON coerenti, `validation_chain` processa storico+nuovo |
| T3: Dipendenza GPU via protocollo | ⏳ **PENDENTE** | `calculation.py` senza accessi privati; test GPU pass; equivalenza 0 diff |
| Fase 2: Regressione completa | ⏳ **PENDENTE** | `python _verify_equiv.py` → 0 diff; `pytest` → 0 fallimenti |
| Fase 3: Piano P4.4 versionato | ⏳ **PENDENTE** | Preflight passa su HEAD corrente |
| Fase 4: Campione P6.7 completato | ⏳ **PENDENTE** | `human_calibration_sample.jsonl` con 8 campi × 40 item; Gate 2 eseguibile |
| Validazione wattmetro | ⏳ **PENDENTE** | Report `tools/wattmeter_validation.py` su hardware reale |

**Tutti i prerequisiti sopra devono essere ✅ prima di autorizzare la pre-campagna.**

---

## 12. CRITERI FINALI DI AUTORIZZAZIONE

La pre-campagna Windows 11 è autorizzata **SOLO SE** tutti i seguenti criteri sono soddisfatti:

| # | Criterio | Metodo Verifica |
|---|----------|-----------------|
| 1 | **Decisioni autore documentate** | 4 decisioni (Sezione 3) registrate e firmate |
| 2 | **Equivalenza numerica Fase 4** | `python _verify_equiv.py` → 0 differenze su 520 campi |
| 3 | **Suite regressione pulita** | `pytest cwEnergyModular -q -o addopts=''` → 0 fallimenti (ecc. 4 skip noti) |
| 4 | **Componenti condivisi v4** | `pytest tests/test_shared_components_v4.py -v` → tutti pass |
| 5 | **Preflight P4.4 passa** | `pytest tests/test_preflight_gate_p44.py::test_preflight_reale_piano_terza_campagna -v` → pass |
| 6 | **Background Monitor coerente** | `background_monitor.json` normalizzato; `validation_chain` processa senza errori |
| 7 | **baseline_backend in CSV** | Colonna presente, popolata per ogni riga, migrazione header funziona |
| 8 | **Dipendenza GPU via protocollo** | `calculation.py` senza `_gpu*` privati; test GPU passano |
| 9 | **Campione P6.7 completo** | `human_calibration_sample.jsonl` 40 item × 8 campi con annotazioni reali |
| 10 | **Gate 2 eseguibile** | `compute_annotator_agreement.py` produce report, `scoring_status` per ramo |
| 11 | **Validazione wattmetro** | `tools/wattmeter_validation.py` eseguito su hardware, report prodotto |
| 12 | **Autorizzazione esplicita** | Conferma scritta dell'autore per avvio campagna |

---

## 13. INTERVENTI ESEGUIBILI SUBITO vs DOPO DECISIONE

### ✅ ESEGUIBILI SUBITO (decisioni approvate, interventi tecnici indipendenti)
- **T2**: Background Monitor normalizzazione (mapping valori, schema JSON) — **Decisione non richiesta**
- **T3**: Estendere `AcquisitionProvider` per GPU (rifactoring architetturale puro) — **Decisione non richiesta**

> **Nota**: T2 e T3 sono **tecnici puri**, non alterano formule/calibrazione/attribuzione, e possono essere sviluppati e testati in parallelo.

### ⚠️ ESEGUIBILE DOPO VERIFICA PRELIMINARE (Decisione 4 approvata con riserva)
- **T1**: `baseline_backend` serializzazione — **Richiede verifica semantica preliminare** (Decisione 4: NON assumere `= source_method`; verificare sorgenti, fallback, switch backend prima di implementare)

### ❌ RICHIEDONO LAVORO UMANO / AUTORIZZAZIONE OPERATIVA
- **Decisione 1** (Anello 4): Aggiornamento protocollo (marcare definizione deprecata) — **Autorizzazione operativa richiesta**
- **Decisione 2** (Piano P4.4): Creazione `plan_history/` e aggiornamento preflight — **Autorizzazione operativa richiesta**
- **Decisione 3** (P6.7): Completamento campione con annotatori umani reali — **Lavoro umano 4-8h, autorizzazione operativa richiesta**
- **Decisione 4** (baseline_backend): Verifica semantica sorgenti/fallback — **Analisi tecnica preliminare richiesta prima di T1**

---

## 14. PROSSIMO PASSO RICHIESTO

**Le 4 decisioni dell'autore sono STATE APPROVATE (2026-11-22).**

**Prossimi interventi autorizzati (richiedono autorizzazione operativa esplicita per l'esecuzione):**

| Priorità | Intervento | Prerequisito | Autorizzazione |
|----------|------------|--------------|----------------|
| **P0** | **T2: Background Monitor normalizzazione** | Nessuno (tecnico puro) | **RICHIESTA** |
| **P0** | **T3: Estendere AcquisitionProvider per GPU** | Nessuno (tecnico puro) | **RICHIESTA** |
| **P1** | **Decisione 4: Verifica semantica baseline_backend** | Analisi sorgenti/fallback/switch | **RICHIESTA** |
| **P1** | **T1: baseline_backend serializzazione** | Post-verifica Decisione 4 | **RICHIESTA** |
| **P2** | **Decisione 1: Aggiornamento protocollo (Anello 4)** | Marcare definizione deprecata in protocollo | **RICHIESTA** |
| **P2** | **Decisione 2: Creazione plan_history/** | Copie fisiche piano originale + indice | **RICHIESTA** |
| **P3** | **Decisione 3: Campione P6.7 con annotatori** | 2 annotatori × 40 item ciechi + adjudication | **RICHIESTA (lavoro umano 4-8h)** |

**Sequenza operativa proposta:**
1. Autorizzazione T2 + T3 → sviluppo parallelo + test equivalenza
2. Autorizzazione verifica Decisione 4 → analisi semantica → se OK, autorizzazione T1
3. Regressione completa (`_verify_equiv.py` + `pytest`)
4. Autorizzazione Decisione 1 + 2 → aggiornamento protocollo + piano versionato
5. Preflight P4.4 passa
6. Autorizzazione Decisione 3 → raccolta annotazioni umane → Gate 2/3
7. Validazione wattmetro → autorizzazione finale pre-campagna

---

**FINE PIANO OPERATIVO — MODALITÀ READ-ONLY CONFERMATA**  
*Nessun file modificato, nessun test eseguito (eccetto `--collect-only` e `_verify_equiv.py` per evidenza), nessun commit, nessun artefatto alterato.*  
*Decisioni approvate 2026-11-22. In attesa di autorizzazioni operative esplicite per ogni intervento.*