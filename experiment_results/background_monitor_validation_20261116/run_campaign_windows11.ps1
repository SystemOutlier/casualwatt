# Comandi PowerShell per campagna Windows 11 - BackgroundMonitor Validation
# Commit: 22a90c634 (emenda/background-controlled-20261115)
# Modello: hf.co/sigmanih/Qwen-Qwen3-0.6B-GGUF-Q6_K:latest
# Repliche: 6 (3 prompt x 2 fasi)

# ==============================================================================
# PRE-REQUISITI
# ==============================================================================

# 1. Verifica commit corretto
git log -1 --oneline
# Deve mostrare: 22a90c634

# 2. Verifica Python
$python = "C:\Users\Massimo\AppData\Local\Python\pythoncore-3.15-64\python.exe"
& $python --version

# 3. Test mirati (15s, verifica codice recente)
& $python -m pytest cwEnergyModular/tests/test_background_monitor.py cwEnergyModular/tests/test_chain_status.py cwEnergyModular/tests/test_baseline_statistics.py cwEnergyModular/tests/test_calibrate_idle_stats.py cwEnergyModular/tests/test_process_classification.py -v

# 4. Verifica Ollama
curl http://localhost:11434/api/version

# 5. Verifica modello residente
curl http://localhost:11434/api/ps
# Se Qwen3-0.6B non e' presente:
# ollama pull hf.co/sigmanih/Qwen-Qwen3-0.6B-GGUF-Q6_K:latest

# 6. Verifica EMI
& $python -c "from energy.emi_backend import EMIBackend; print(EMIBackend().read_energy_j())"

# ==============================================================================
# FASE A - Background STABILE (browser + editor, nessun processo aggiuntivo)
# ==============================================================================

# 1. Crea directory risultati
$ResultsDir = "C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116\fase_a_stabile"
New-Item -ItemType Directory -Path $ResultsDir -Force | Out-Null

# 2. Esegui benchmark (3 prompt x 3 repliche = 9 blocchi)
# Apri browser e editor PRIMA di iniziare, poi non toccarli durante la fase

Set-Location "C:\Users\Massimo\Documents\CasualWatt\CWProject\cwEnergyModular"

& $python -c @'
import json
import sys
sys.path.insert(0, ".")

# Piano sperimentale minimo per validazione
plan = {
    "model": "hf.co/sigmanih/Qwen-Qwen3-0.6B-GGUF-Q6_K:latest",
    "prompts": [
        {"id": "c-001", "text": "Say hello in three words."},
        {"id": "c-002", "text": "What is 2+2? Answer with one number."},
        {"id": "c-003", "text": "Name a color. One word."}
    ],
    "repliche": 3,
    "keep_alive": 300,
    "settle_pre_s": 5,
    "settle_post_s": 5,
    "idle_window_s": 30,
    "results_dir": r"C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116\fase_a_stabile"
}

with open("campaign_plan_fase_a.json", "w", encoding="utf-8") as f:
    json.dump(plan, f, indent=2, ensure_ascii=False)

print("[FASE A] Piano scritto: campaign_plan_fase_a.json")
print(f"[FASE A] Blocchi totali: {len(plan['prompts']) * plan['repliche']}")
'@

# 3. Esegui runner v4 con il piano
& $python benchmark_v4.py --plan campaign_plan_fase_a.json

# 4. Verifica risultati Fase A
Write-Host "`n=== VERIFICA FASE A ===" -ForegroundColor Green
if (Test-Path "$ResultsDir\background_monitor.json") {
    Write-Host "[OK] background_monitor.json creato"
} else {
    Write-Host "[ERRORE] background_monitor.json non trovato"
}

if (Test-Path "$ResultsDir\casualwatt_v4_results.csv") {
    Write-Host "[OK] casualwatt_v4_results.csv creato"
} else {
    Write-Host "[ERRORE] casualwatt_v4_results.csv non trovato"
}

# 5. Analisi automatica Fase A
& $python "..\..\experiment_results\background_monitor_validation_20261116\analyze_background_monitor.py" "$ResultsDir"

# ==============================================================================
# FASE B - Background VARIABILE (processo CPU-intensivo attivo)
# ==============================================================================

# 1. Crea directory risultati
$ResultsDir = "C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116\fase_b_variabile"
New-Item -ItemType Directory -Path $ResultsDir -Force | Out-Null

# 2. Avvia processo CPU-intensivo
Write-Host "`n=== AVVIO PROCESSO CPU-INTENSIVO ===" -ForegroundColor Yellow
& "..\experiment_results\background_monitor_validation_20261116\start_cpu_stress.ps1" -Cores 1

# 3. Attendi stabilizzazione (10 secondi)
Write-Host "Attendo stabilizzazione processo..." -ForegroundColor Yellow
Start-Sleep -Seconds 10

# 4. Esegui benchmark (stessa configurazione di Fase A)
Set-Location "C:\Users\Massimo\Documents\CasualWatt\CWProject\cwEnergyModular"

& $python -c @'
import json
import sys
sys.path.insert(0, ".")

# Stesso piano di Fase A, solo directory risultati diversa
plan = {
    "model": "hf.co/sigmanih/Qwen-Qwen3-0.6B-GGUF-Q6_K:latest",
    "prompts": [
        {"id": "c-001", "text": "Say hello in three words."},
        {"id": "c-002", "text": "What is 2+2? Answer with one number."},
        {"id": "c-003", "text": "Name a color. One word."}
    ],
    "repliche": 3,
    "keep_alive": 300,
    "settle_pre_s": 5,
    "settle_post_s": 5,
    "idle_window_s": 30,
    "results_dir": r"C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116\fase_b_variabile"
}

with open("campaign_plan_fase_b.json", "w", encoding="utf-8") as f:
    json.dump(plan, f, indent=2, ensure_ascii=False)

print("[FASE B] Piano scritto: campaign_plan_fase_b.json")
print(f"[FASE B] Blocchi totali: {len(plan['prompts']) * plan['repliche']}")
'@

# 5. Esegui runner v4 con il piano
& $python benchmark_v4.py --plan campaign_plan_fase_b.json

# 6. Arresta processo CPU-intensivo
Write-Host "`n=== ARRESTO PROCESSO CPU-INTENSIVO ===" -ForegroundColor Yellow
& "..\experiment_results\background_monitor_validation_20261116\stop_cpu_stress.ps1"

# 7. Verifica risultati Fase B
Write-Host "`n=== VERIFICA FASE B ===" -ForegroundColor Green
if (Test-Path "$ResultsDir\background_monitor.json") {
    Write-Host "[OK] background_monitor.json creato"
} else {
    Write-Host "[ERRORE] background_monitor.json non trovato"
}

if (Test-Path "$ResultsDir\casualwatt_v4_results.csv") {
    Write-Host "[OK] casualwatt_v4_results.csv creato"
} else {
    Write-Host "[ERRORE] casualwatt_v4_results.csv non trovato"
}

# 8. Analisi automatica Fase B
& $python "..\..\experiment_results\background_monitor_validation_20261116\analyze_background_monitor.py" "$ResultsDir"

# ==============================================================================
# CONFRONTO FASE A vs FASE B
# ==============================================================================

Write-Host "`n=== CONFRONTO FASE A vs FASE B ===" -ForegroundColor Cyan

& $python -c @'
import json
import os

fase_a_json = r"C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116\fase_a_stabile\background_monitor.json"
fase_b_json = r"C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116\fase_b_variabile\background_monitor.json"

if not os.path.exists(fase_a_json) or not os.path.exists(fase_b_json):
    print("[ERRORE] File JSON non trovati per il confronto")
    exit(1)

with open(fase_a_json, 'r', encoding='utf-8') as f:
    data_a = json.load(f)
with open(fase_b_json, 'r', encoding='utf-8') as f:
    data_b = json.load(f)

records_a = data_a.get("block_verdicts", [])
records_b = data_b.get("block_verdicts", [])

# Conta verdetti
stable_a = sum(1 for r in records_a if r.get("bg_local_verdict") == "stable")
stable_b = sum(1 for r in records_b if r.get("bg_local_verdict") == "stable")
unstable_a = sum(1 for r in records_a if r.get("bg_local_verdict") == "unstable")
unstable_b = sum(1 for r in records_b if r.get("bg_local_verdict") == "unstable")

print(f"\n{'Verdetto':20s} {'Fase A':>10s} {'Fase B':>10s}")
print(f"{'-'*42}")
print(f"{'stable':20s} {stable_a:10d} {stable_b:10d}")
print(f"{'unstable':20s} {unstable_a:10d} {unstable_b:10d}")

if unstable_b > unstable_a:
    print(f"\n[OK] Fase B ha piu' instabilita' di Fase A ({unstable_b} > {unstable_a})")
    print("     Il BackgroundMonitor ha rilevato correttamente l'attivita' variabile")
else:
    print(f"\n[AVVISO] Fase B non ha piu' instabilita' di Fase A ({unstable_b} <= {unstable_a})")
    print("         Verifica che il processo CPU-intensivo fosse attivo durante Fase B")

# Overhead
overheads_a = [r.get("overhead_s", 0) for r in records_a if r.get("overhead_s") is not None]
overheads_b = [r.get("overhead_s", 0) for r in records_b if r.get("overhead_s") is not None]

if overheads_a and overheads_b:
    avg_a = sum(overheads_a) / len(overheads_a)
    avg_b = sum(overheads_b) / len(overheads_b)
    print(f"\nOverhead medio campionamento:")
    print(f"  Fase A: {avg_a:.3f}s")
    print(f"  Fase B: {avg_b:.3f}s")
'@

# ==============================================================================
# RIEPILOGO
# ==============================================================================

Write-Host "`n=== CAMPIGNIA COMPLETATA ===" -ForegroundColor Green
Write-Host "File da conservare:" -ForegroundColor Cyan
Write-Host "  - fase_a_stabile/background_monitor.json"
Write-Host "  - fase_a_stabile/casualwatt_v4_results.csv"
Write-Host "  - fase_b_variabile/background_monitor.json"
Write-Host "  - fase_b_variabile/casualwatt_v4_results.csv"
Write-Host "  - cpu_stress.log (se presente)"
Write-Host ""
Write-Host "Prossimi passi:" -ForegroundColor Yellow
Write-Host "  1. Verifica i risultati con analyze_background_monitor.py"
Write-Host "  2. Se tutto OK, procedi con campagna Linux"
Write-Host "  3. Audit scientifico prima del merge in main"
