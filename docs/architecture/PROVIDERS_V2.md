# Provider energetici v2 — capability matrix

**Tipo:** specifica provider (ADD v2 §6.1, ambito 1).
**Baseline:** worktree `architecture/rebuild-v2` (`d484f822c`).
**Data:** 2 dicembre 2026.
**Stato:** documento di progettazione. Nessun codice nuovo; i provider esistenti
sono wrappati, quelli nuovi sono previsti per Fase E.

> Principio: ogni provider è un adapter dietro la porta `EnergySource`
> (`ports.py:10`), con capability discovery. **Non si sostituiscono metodi già
> funzionanti senza necessità dimostrata.** Una capacità mancante è
> `EnergySourceUnavailable` (`adapters/errors.py:3`), mai zero.

## 1. Contratto comune

Ogni provider implementa `EnergySource.read() -> EnergyReading`
(`ports.py:10-12`) e un descrittore di capability:

- `method` (token canale: `emi-counter`, `pawnio-counter`, `rapl`,
  `nvml-energy`, `amdsmi-energy`, ...);
- `domain` (perimetro: `cpu_package`, `gpu_board`, `dram`, ...);
- `counter_id` (identità univoca del contatore);
- unità e risoluzione (dal metadato/API, non assunta);
- `backend_version`, `wall_time_utc` (UTC-aware obbligatorio, `domain.py:78-88`).

`EnergyReading` valida finitezza e timestamp UTC (`domain.py:58-90`).

## 2. Matrice dei provider

| Provider | OS | Misura | Dominio | Accesso | Stato v2 | Fonte |
|---|---|---|---|---|---|---|
| Windows EMI | Win 11 | contatore cumulativo pWh→J | package CPU (rail) | IOCTL `EMICounterBackend` | **Implementato** `adapters/windows_emi.py:17` | Microsoft EMI |
| PawnIO | Win | MSR package | package CPU | driver (processo elevato) | legacy `energy/pawnio_backend.py`; adapter Fase E | doc tecnica driver |
| Linux RAPL/Powercap | Linux | contatore cumulativo µJ | package/core/DRAM per zona | sysfs powercap | **Implementato** `adapters/linux_rapl.py:13` | Linux powercap |
| AMD energy (hwmon) | Linux AMD | contatore cumulativo | core/socket Zen2+ | `amd_energy` sysfs | Previsto Fase E | `Panoramica e obiettivi.md:16` |
| NVIDIA NVML | Win/Linux | energia µJ (Tesla+) o potenza W | board GPU | `pynvml` | Previsto Fase E (`GpuSamplerProtocol`) | NVML doc; `Panoramica e obiettivi.md:29` |
| NVIDIA DCGM | Linux/Win | contatore/potenza GPU | board GPU/cluster | `pydcgm`/gRPC | Previsto (cluster) | DCGM doc |
| AMD ROCm SMI | Linux | energia µJ + timestamp 1 ns | GPU/APU SoC | `rsmi_*` / `rocm-smi` | Previsto Fase E | `Panoramica e obiettivi.md:32` |
| AMDGPU hwmon | Linux AMD | potenza µW (integrare) | SoC GPU/APU | `power1_input` | Previsto Fase E | `Panoramica e obiettivi.md:33` |
| AMD ADL/ADLX | Win | potenza/energia GPU | board GPU AMD | DLL ADL/ADLX | Previsto Fase E | `Panoramica e obiettivi.md:35` |
| PowerJoular | Win/Linux/mac | misure + modelli | CPU/GPU/processo | CLI/daemon (Ada) | **Riferimento comparativo** | `Panoramica e obiettivi.md:22,52` |

## 3. Regole di non doppio conteggio

- PKG vs PP0/PP1/DRAM: sottoinsiemi, non sommare.
- iGPU è inclusa nel package CPU: non sommare RAPL CPU + GPU hwmon della stessa APU
  (`Panoramica e obiettivi.md:105`).
- Contatori GPU sono board-level, **non per processo**
  (`Panoramica e obiettivi.md:37`); l'attribuzione per processo resta un modello
  `attributed` (`service.py:270-274`).
- Wrap/overflow: gestito solo dove il provider documenta un contatore ciclico
  (`casualwatt_revisione_teorica.md:101-107`). Reset → errore, non clamp
  (`acquisition.py:62-63`).

## 4. Limiti noti

- RAPL: ~1 ms update, no timestamp, overflow 32-36 bit
  (`Misurazione del consumo.md:3`).
- NVML: campionamento parcial (es. 25% A100/H100), accuratezza ±5%
  (`Misurazione del consumo.md:3`).
- EMI: pWh con zero arbitrario; delta fra due letture; ts contatore 100 ns
  (`Misurazione del consumo.md:3,11`).

## 5. Verifica

- Contract test per provider con fake (NVML/AMD già coperti da test legacy con
  `pynvml`/`amdsmi` finti).
- Capability matrix per macchina reale (Fase E).
- Confronto descrittivo fra sorgenti su boundary comune, differenza firmata,
  `source_independence=unverified` (`validation.py:85,61`).
- Nessuna validazione metrologica dai soli test software (ADR-015).

## 6. Fonti

Documentazione tecnica primaria: Microsoft EMI/E3, Linux powercap/RAPL, AMD
`amd_energy`, NVIDIA NVML/DCGM, AMD ROCm SMI/amdgpu/ADL
(`casualwatt_revisione_teorica.md:217`). PowerJoular: progetto software GPL-3,
riferimento comparativo (`casualwatt_revisione_teorica.md:35,219`).