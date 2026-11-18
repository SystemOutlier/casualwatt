# Script PowerShell: arresta processo CPU-intensivo
# Uso: .\stop_cpu_stress.ps1

param(
    [int]$PID = 0,  # PID specifico (se 0, legge dal file)
    [string]$LogDir = "C:\Users\Massimo\Documents\CasualWatt\CWProject\experiment_results\background_monitor_validation_20261116"
)

$PIDFile = Join-Path $LogDir "cpu_stress.pid"
$LogFile = Join-Path $LogDir "cpu_stress.log"

# Leggi PID se non specificato
if ($PID -eq 0) {
    if (Test-Path $PIDFile) {
        $PID = [int](Get-Content $PIDFile -Raw).Trim()
        Write-Host "[CPU_STRESS] PID letto da file: $PID"
    } else {
        Write-Error "[CPU_STRESS] PID non trovato. Specifica -PID o esegui start_cpu_stress.ps1 prima."
        exit 1
    }
}

# Verifica se il processo esiste
$Process = Get-Process -Id $PID -ErrorAction SilentlyContinue

if (-not $Process) {
    Write-Warning "[CPU_STRESS] Processo $PID non trovato (già terminato?)"
    exit 0
}

# Arresta il processo
Write-Host "[CPU_STRESS] Arrestando processo $PID ($($Process.ProcessName))..."
Stop-Process -Id $PID -Force

# Attendi terminazione
Start-Sleep -Seconds 1

# Verifica
$ProcessAfter = Get-Process -Id $PID -ErrorAction SilentlyContinue
if ($ProcessAfter) {
    Write-Error "[CPU_STRESS] Processo non arrestato. Arresto forzato..."
    Stop-Process -Id $PID -Force
} else {
    Write-Host "[CPU_STRESS] Processo arrestato con successo."
}

# Log
if (Test-Path $LogFile) {
    Add-Content -Path $LogFile -Value "[CPU_STRESS] Arrestato: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
}

# Pulizia
if (Test-Path $PIDFile) {
    Remove-Item $PIDFile -Force
}

$TempPythonScript = Join-Path $env:TEMP "cpu_stress_temp.py"
if (Test-Path $TempPythonScript) {
    Remove-Item $TempPythonScript -Force
}

Write-Host "[CPU_STRESS] Pulizia completata."
