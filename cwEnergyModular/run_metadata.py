# -*- coding: utf-8 -*-
"""run_metadata.py — metadati dell'ambiente di misurazione in JSON.

Perché esiste. TokenPowerBench salva
``runtime.json`` con UID/EUID, ``capabilities.json`` con i sensori
disponibili, e ``engine_config.json`` con la configurazione effettiva.
CasualWatt ha già un CSV di run metadata (`write_run_metadata`), ma manca
un file JSON strutturato che documenti l'ambiente di misurazione per la
riproducibilità: versione Ollama, sensori disponibili (EMI/PawnIO/GPU),
privilegi UAC, stato della macchina (alimentazione, GUI, background load).

Questo modulo produce `run_environment.json` accanto al CSV dei risultati,
così che chi rigenera i dati possa verificare che l'ambiente sia lo stesso.
Non tocca lo schema P5 né il percorso di misura: è un artefatto
diagnostico append-only.

Cosa NON fa: non misura energia, non scrive righe CSV, non decide soglie.
Raccoglie fatti sull'ambiente e li serializza in JSON.
"""
from __future__ import annotations

import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import psutil


def _ollama_version(api_url: str = "http://localhost:11434") -> Dict[str, Any]:
    """Versione di Ollama da ``/api/version``.

    Restituisce un dizionario con ``version``, ``ollama_info_file`` e
    ``runtime`` se disponibili, altrimenti campi vuoti.
    """
    result: Dict[str, Any] = {}
    try:
        import requests as _req
        r = _req.get(f"{api_url}/api/version", timeout=5.0)
        if r.status_code == 200:
            data = r.json()
            result["version"] = data.get("version", "")
            result["ollama_info_file"] = data.get("OllamaInfoFile", "")
            result["runtime"] = data.get("Runtime", "")
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def _ollama_ps(api_url: str = "http://localhost:11434") -> Dict[str, Any]:
    """Modelli residenti su ``/api/ps``.

    Restituisce un dizionario con la lista dei modelli in memoria e i loro
    dettagli (nome, dimensione, scadenza).
    """
    result: Dict[str, Any] = {"models": []}
    try:
        import requests as _req
        r = _req.get(f"{api_url}/api/ps", timeout=5.0)
        if r.status_code == 200:
            data = r.json()
            for model in data.get("models", []):
                if isinstance(model, dict):
                    result["models"].append({
                        "name": model.get("name") or model.get("model", ""),
                        "size_vram": model.get("size_vram"),
                        "expires_at": str(model.get("expires_at") or ""),
                    })
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def _cpu_energy_capabilities() -> Dict[str, Any]:
    """Sensori energetici CPU disponibili su questa macchina.

    Restituisce un dizionario che dichiara quali catene di misurazione
    sono disponibili: EMI (ctypes/SetupAPI), PawnIO (driver elevati),
    RAPL (Linux solo).
    """
    caps: Dict[str, Any] = {
        "emi": {"available": False, "notes": []},
        "pawnio": {"available": False, "notes": []},
        "rapl": {"available": False, "notes": []},
    }

    # EMI: disponibile solo su Windows
    if platform.system() == "Windows":
        try:
            from energy.emi_backend import EMIReader
            reader = EMIReader()
            if reader.is_available:
                caps["emi"]["available"] = True
                caps["emi"]["notes"].append("EMI disponibile via ctypes/SetupAPI")
            else:
                caps["emi"]["notes"].append("EMI non disponibile")
        except ImportError:
            caps["emi"]["notes"].append("emi_backend non importabile")
        except Exception as exc:
            caps["emi"]["notes"].append(f"EMI errore: {type(exc).__name__}")
    else:
        caps["emi"]["notes"].append("EMI solo su Windows")

    # PawnIO: richiede driver elevati
    if platform.system() == "Windows":
        try:
            from energy.pawnio_backend import PawnIOReader
            reader = PawnIOReader()
            if reader.is_available:
                caps["pawnio"]["available"] = True
                caps["pawnio"]["notes"].append("PawnIO disponibile")
            else:
                caps["pawnio"]["notes"].append("PawnIO non disponibile (privilegi o driver)")
        except ImportError:
            caps["pawnio"]["notes"].append("pawnio_backend non importabile")
        except Exception as exc:
            caps["pawnio"]["notes"].append(f"PawnIO errore: {type(exc).__name__}")
    else:
        caps["pawnio"]["notes"].append("PawnIO solo su Windows")

    # RAPL: Linux solo
    if platform.system() == "Linux":
        rapl_path = Path("/sys/class/powercap/intel-rapl")
        if rapl_path.exists():
            caps["rapl"]["available"] = True
            caps["rapl"]["notes"].append("RAPL disponibile via /sys/class/powercap")
        else:
            caps["rapl"]["notes"].append("RAPL non disponibile")
    else:
        caps["rapl"]["notes"].append("RAPL solo su Linux")

    return caps


def _gpu_capabilities() -> Dict[str, Any]:
    """Sensori energetici GPU disponibili.

    Restituisce un dizionario che dichiara NVML (NVIDIA) e AMD SMI.
    """
    caps: Dict[str, Any] = {
        "nvml": {"available": False, "notes": []},
        "amdsmi": {"available": False, "notes": []},
    }

    # NVML
    try:
        import pynvml
        pynvml.nvmlInit()
        device_count = pynvml.nvmlDeviceGetCount()
        caps["nvml"]["available"] = True
        caps["nvml"]["device_count"] = device_count
        devices = []
        for i in range(device_count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            name = pynvml.nvmlDeviceGetName(handle)
            devices.append({"index": i, "name": str(name)})
        caps["nvml"]["devices"] = devices
        pynvml.nvmlShutdown()
    except ImportError:
        caps["nvml"]["notes"].append("pynvml non installato")
    except Exception as exc:
        caps["nvml"]["notes"].append(f"NVML errore: {type(exc).__name__}: {exc}")

    # AMD SMI
    try:
        import amdsmi
        amdsmi.amdsmi_init()
        handles = amdsmi.amdsmi_get_processor_handles()
        caps["amdsmi"]["available"] = True
        caps["amdsmi"]["device_count"] = len(handles)
    except ImportError:
        caps["amdsmi"]["notes"].append("amdsmi non installato")
    except Exception as exc:
        caps["amdsmi"]["notes"].append(f"AMD SMI errore: {type(exc).__name__}: {exc}")

    return caps


def _uac_elevation() -> Dict[str, Any]:
    """Stato dei privilegi UAC su Windows.

    Restituisce un dizionario con ``elevated`` (booleano) e ``notes``.
    """
    result: Dict[str, Any] = {"elevated": False, "notes": []}

    if platform.system() != "Windows":
        result["notes"].append("UAC rilevante solo su Windows")
        return result

    try:
        from elevation import is_elevated
        result["elevated"] = is_elevated()
        if result["elevated"]:
            result["notes"].append("Processo elevato (admin)")
        else:
            result["notes"].append("Processo non elevato (PawnIO non disponibile)")
    except ImportError:
        result["notes"].append("elevation module non importabile")
    except Exception as exc:
        result["notes"].append(f"UAC errore: {type(exc).__name__}")

    return result


def _machine_state() -> Dict[str, Any]:
    """Stato della macchina per la riproducibilità.

    Restituisce un dizionario con alimentazione, piano energetico,
    CPU, memoria, processi top-5.
    """
    state: Dict[str, Any] = {}

    # Alimentazione
    try:
        battery = psutil.sensors_battery()
        if battery is not None:
            state["power_source"] = "battery" if not battery.power_plugged else "ac"
            state["battery_percent"] = battery.percent
            state["battery_secsleft"] = battery.secsleft
        else:
            state["power_source"] = "ac"
            state["notes"].append("Nessuna batteria rilevata (desktop)")
    except Exception:
        state["power_source"] = "unknown"

    # Piano energetico (Windows)
    if platform.system() == "Windows":
        try:
            result = subprocess.run(
                ["powercfg", "/getactivescheme"],
                capture_output=True, text=True, timeout=5.0
            )
            if result.returncode == 0:
                # Output: "Active Power Scheme Guid...\n  Scheme Name..."
                for line in result.stdout.splitlines():
                    if "Scheme Name" in line or "Nome schema" in line:
                        state["power_plan"] = line.strip()
                        break
        except Exception:
            pass

    # CPU
    state["cpu_count_logical"] = psutil.cpu_count(logical=True)
    state["cpu_count_physical"] = psutil.cpu_count(logical=False)
    state["cpu_freq_mhz"] = psutil.cpu_freq()

    # Memoria
    vm = psutil.virtual_memory()
    state["memory_total_gb"] = round(vm.total / (1024**3), 2)
    state["memory_available_gb"] = round(vm.available / (1024**3), 2)
    state["memory_percent"] = vm.percent

    # Top-5 processi per CPU (escluso pid 0 su Windows)
    top5 = []
    for proc in psutil.process_iter(['pid', 'name', 'cpu_percent']):
        try:
            if proc.info['pid'] == 0:
                continue
            top5.append(proc.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    top5.sort(key=lambda p: p.get('cpu_percent') or 0, reverse=True)
    state["top5_processes"] = top5[:5]

    return state


def collect_run_environment(
    api_url: str = "http://localhost:11434",
    model: Optional[str] = None,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Raccoglie tutti i metadati dell'ambiente di misurazione.

    Restituisce un dizionario pronto per la serializzazione JSON, con:
    - ``runtime``: Python, OS, CPU
    - ``ollama``: versione e modelli residenti
    - ``cpu_energy``: sensori CPU disponibili
    - ``gpu_energy``: sensori GPU disponibili
    - ``uac``: privilegi su Windows
    - ``machine``: stato della macchina
    - ``collection_timestamp``: quando i dati sono stati raccolti
    """
    env: Dict[str, Any] = {
        "runtime": {
            "python_version": sys.version,
            "python_platform": platform.platform(),
            "os": platform.system(),
            "os_version": platform.version(),
            "cpu_model": platform.processor(),
        },
        "ollama": {
            "version": _ollama_version(api_url),
            "resident_models": _ollama_ps(api_url),
        },
        "cpu_energy": _cpu_energy_capabilities(),
        "gpu_energy": _gpu_capabilities(),
        "uac": _uac_elevation(),
        "machine": _machine_state(),
        "collection_timestamp": datetime.now(timezone.utc).isoformat(),
    }

    if run_id:
        env["run_id"] = run_id
    if model:
        env["model"] = model

    return env


def write_run_environment(
    output_dir: Path,
    api_url: str = "http://localhost:11434",
    model: Optional[str] = None,
    run_id: Optional[str] = None,
) -> Path:
    """Raccoglie e scrive i metadati dell'ambiente in ``run_environment.json``.

    Restituisce il percorso del file scritto.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    env = collect_run_environment(api_url, model, run_id)

    output_path = output_dir / "run_environment.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(env, f, indent=2, ensure_ascii=False, default=str)

    return output_path
