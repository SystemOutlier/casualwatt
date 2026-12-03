# ADR-016 — Provider multipiattaforma con capability matrix

**Stato:** Proposed
**Data:** 2 dicembre 2026
**Contesto collegato:** ADD §6.1, `PROVIDERS_V2.md`, `adapters/factory.py`

## Contesto

Le ricerche (`Panoramica e obiettivi.md`) censiscono EMI, PawnIO, RAPL/Powercap,
AMD energy, NVML/DCGM, ROCm SMI, AMDGPU hwmon, ADL e PowerJoular. Non tutti esistono
su ogni macchina: la disponibilità va scoperta, non assunta per nome di OS.

## Decisione

Ogni meccanismo è un **provider** dietro la porta `EnergySource` (`ports.py:10`),
con un `CapabilityDescriptor` che dichiara dominio energetico, unità, risoluzione,
 Stato, disponibilità, provenienza e limiti. Capability discovery a runtime;
nessun fallback silenzioso (`factory.py:46-48`). PowerJoular è **riferimento
comparativo**, non provider primario. Non si sostituiscono metodi funzionanti senza
necessità dimostrata.

## Opzioni considerate

1. **Un provider per OS con fallback** — falsa misura su hardware mancante.
   Scartata.
2. **N provider con capability matrix e stati unavailable espliciti** — portabile e
   onesto. **Scelta.**

## Conseguenze

- Matrice provider in `PROVIDERS_V2.md`; ogni provider adapter in
  `measurement/providers/` (target structure).
- Nessun doppio conteggio: PKG vs PP0/PP1, iGPU nel package, APU SoC include CPU+GPU
  (`Panoramica e obiettivi.md:105`).
- Contatori GPU board-level, non per processo (`Panoramica e obiettivi.md:37`).

## Gate

- Contract test per provider con fake; capability matrix per macchina; confronto
  descrittivo (`validation.py:85`) con `source_independence=unverified`.

## Ancoraggi

- ADD §6.1, §12; `architecture_v2/adapters/factory.py:14,37-64`;
  `Panoramica e obiettivi.md:16-115`.