# Campagna Windows 11 - Validazione BackgroundMonitor

## Commit di riferimento
`22a90c634` su branch `emenda/background-controlled-20261115`

## Modello
`hf.co/sigmanih/Qwen-Qwen3-0.6B-GGUF-Q6_K:latest` (Qwen3-0.6B, ~0.6B parametri)

## Obiettivo
Verificare che il BackgroundMonitor funzioni correttamente in condizioni reali:
- Campionamento pre/post blocco
- Classificazione processi (TARGET_WORKLOAD/BACKGROUND/SYSTEM_UNATTRIBUTED)
- Verdetti locale e globale
- Persistenza JSON senza duplicati
- Note CSV con verdetti
- chain_status() senza errori

## File preparati

| File | Scopo |
|------|-------|
| `run_campaign_windows11.ps1` | Comandi PowerShell completi per copia-incolla |
| `start_cpu_stress.ps1` | Avvia processo CPU-intensivo per Fase B |
| `stop_cpu_stress.ps1` | Arresta processo CPU-intensivo |
| `analyze_background_monitor.py` | Analisi automatica risultati JSON/CSV |

## Struttura della campagna

### Fase A - Background STABILE
- **Condizioni**: Browser + editor aperti, nessun processo aggiuntivo
- **Blocchi**: 9 (3 prompt × 3 repliche)
- **Risultati attesi**: Verdetti prevalentemente `stable`

### Fase B - Background VARIABILE
- **Condizioni**: Stesso di Fase A + processo CPU-intensivo attivo
- **Blocchi**: 9 (3 prompt × 3 repliche)
- **Risultati attesi**: Alcuni verdetti `unstable`

## Come eseguire

### Opzione 1: Script completo (consigliato)
```powershell
Set-Location "C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116"
.\run_campaign_windows11.ps1
```

### Opzione 2: Passo per passo

#### 1. Pre-requisiti
```powershell
# Verifica commit
git log -1 --oneline

# Test mirati (15s)
$python = "C:\Users\Massimo\AppData\Local\Python\pythoncore-3.15-64\python.exe"
& $python -m pytest cwEnergyModular/tests/test_background_monitor.py cwEnergyModular/tests/test_chain_status.py -v

# Verifica Ollama
curl http://localhost:11434/api/version

# Verifica EMI
& $python -c "from energy.emi_backend import EMIBackend; print(EMIBackend().read_energy_j())"
```

#### 2. Fase A
```powershell
# Esegui benchmark (comandi in run_campaign_windows11.ps1)
# Dopo l'esecuzione:
& $python analyze_background_monitor.py fase_a_stabile
```

#### 3. Fase B
```powershell
# Avvia CPU stress
.\start_cpu_stress.ps1 -Cores 1

# Esegui benchmark (comandi in run_campaign_windows11.ps1)

# Arresta CPU stress
.\stop_cpu_stress.ps1

# Dopo l'esecuzione:
& $python analyze_background_monitor.py fase_b_variabile
```

#### 4. Confronto
```powershell
# Analisi automatica confronta Fase A vs Fase B
& $python analyze_background_monitor.py .
```

## Criteri di accettazione

| Controllo | Criterio |
|-----------|----------|
| JSON creato | `background_monitor.json` presente in entrambe le fasi |
| Nessun duplicato | Ogni blocco ha un record unico (batch_id, block_id) |
| Verdetti prodotti | `bg_local_verdict` e `bg_global_verdict` presenti |
| Note CSV | `bg_local:...; bg_global:...` nelle note |
| Schema CSV P5 | 174 nomi congelati (o 182 con TTFT) |
| chain_status() | Nessun TypeError, token presente nelle note |
| Fase B > Fase A | Più instabilità in Fase B che in Fase A |

## File da conservare

Dopo la campagna, conserva:
- `fase_a_stabile/background_monitor.json`
- `fase_a_stabile/casualwatt_v4_results.csv`
- `fase_b_variabile/background_monitor.json`
- `fase_b_variabile/casualwatt_v4_results.csv`
- `cpu_stress.log` (se presente)

## Tempo stimato

| Fase | Tempo |
|------|-------|
| Pre-requisiti | 5-10 min |
| Fase A | 30-45 min |
| Fase B | 30-45 min |
| Analisi | 5-10 min |
| **Totale** | **~70-110 min** |

## Note importanti

1. **Non modificare il codice durante la campagna**. Se emergono bug, fermati e correggi prima di riprendere.
2. **Fase A e Fase B sono separate**. Non mischiare blocchi delle due fasi nello stesso run.
3. **Processo CPU-intensivo**. Deve essere attivo DURANTE tutta la Fase B, non solo all'inizio.
4. **Browser e editor**. Tienili aperti durante entrambe le fasi, ma non toccarli durante i blocchi.

## Prossimi passi dopo la campagna

1. Verifica i risultati con `analyze_background_monitor.py`
2. Se tutto OK, procedi con campagna Linux
3. Audit scientifico prima del merge in `main`
