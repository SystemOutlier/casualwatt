# Script PowerShell: avvia processo CPU-intensivo per Fase B (background variabile)
# Uso: .\start_cpu_stress.ps1
# Arresto: .\stop_cpu_stress.ps1

param(
    [int]$Cores = 1,  # Numero di core da stressare (default: 1)
    [string]$LogDir = "C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116"
)

# Crea directory log se non esiste
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}

$LogFile = Join-Path $LogDir "cpu_stress.log"

# Script Python che consuma CPU (calcolo primi numeri primi)
$PythonScript = @'
import time
import sys
import os

def is_prime(n):
    if n < 2:
        return False
    if n == 2:
        return True
    if n % 2 == 0:
        return False
    for i in range(3, int(n**0.5) + 1, 2):
        if n % i == 0:
            return False
    return True

def stress_cpu(duration_s):
    """Calcola numeri primi fino al tempo specificato."""
    start = time.time()
    n = 2
    count = 0
    while time.time() - start < duration_s:
        if is_prime(n):
            count += 1
        n += 1
    return count

if __name__ == "__main__":
    cores = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    log_file = sys.argv[2] if len(sys.argv) > 2 else "cpu_stress.log"
    
    print(f"[CPU_STRESS] Avviato su {cores} core, log: {log_file}")
    
    with open(log_file, "w", encoding="utf-8") as f:
        f.write(f"[CPU_STRESS] Avviato su {cores} core\n")
        f.write(f"[CPU_STRESS] PID: {os.getpid()}\n")
        f.write(f"[CPU_STRESS] Inizio: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    
    # Esegui in loop per 1 ora (sufficiente per la campagna)
    total_duration = 3600
    start = time.time()
    while time.time() - start < total_duration:
        count = stress_cpu(10)  # 10 secondi per batch
        elapsed = time.time() - start
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[CPU_STRESS] {elapsed:.0f}s: {count} primi numeri trovati\n")
        print(f"[CPU_STRESS] {elapsed:.0f}s: {count} primi numeri trovati")

'@

# Salva script Python temporaneo
$TempPythonScript = Join-Path $env:TEMP "cpu_stress_temp.py"
$PythonScript | Out-File -FilePath $TempPythonScript -Encoding utf8

# Python executable
$PythonExe = "C:\Users\Massimo\AppData\Local\Python\pythoncore-3.15-64\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Error "Python non trovato a: $PythonExe"
    exit 1
}

# Avvia processo in background
$Process = Start-Process -FilePath $PythonExe -ArgumentList "$TempPythonScript", "$Cores", "$LogFile" -NoNewWindow -PassThru

Write-Host "[CPU_STRESS] Processo avviato: PID $($Process.Id)"
Write-Host "[CPU_STRESS] Core stressati: $Cores"
Write-Host "[CPU_STRESS] Log: $LogFile"
Write-Host "[CPU_STRESS] Per arrestare: .\stop_cpu_stress.ps1 -PID $($Process.Id)"

# Salva PID per arresto
$PIDFile = Join-Path $LogDir "cpu_stress.pid"
$Process.Id | Out-File -FilePath $PIDFile -Encoding utf8

# Attendi 2 secondi per stabilizzazione
Start-Sleep -Seconds 2

# Verifica che il processo sia attivo
if ($Process.HasExited) {
    Write-Error "[CPU_STRESS] Il processo e' terminato prematuramente. Verifica il log: $LogFile"
    exit 1
}

Write-Host "[CPU_STRESS] Processo stabilizzato e attivo."
