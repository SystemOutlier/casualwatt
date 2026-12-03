# ADR-002 — Ports & Adapters esagonale attorno al core scientifico

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `components.md` §2, `system-context.md` §4

## Contesto

Il motore di misura non deve conoscere il modello linguistico, l'OS o il sensore.
La logica scientifica (baseline, attribuzione, valutazione) deve restare
indipendente da Windows, Linux, NVML, Ollama e schema CSV storico.

## Decisione

Architettura **esagonale**: `domain` e `application` al centro, porte
(`architecture_v2/ports.py`) verso l'esterno, adapter di piattaforma
(`architecture_v2/adapters/`) che implementano le porte. Dipendenza verso
l'interno: `domain ← application ← adapters ← entry points`.

## Opzioni considerate

1. **Dipendenze dirette dal dominio ai sensori** — accoppiamento, non
   sostituibile. Scartata.
2. **Ports & Adapters** — ogni porta è già istanziata e testata; nessuna interfaccia
   inutile introdotta in Fase A. **Scelta.**

## Conseguenze

- `domain`/`application` importabili senza OS/SDK/GUI/DB/framework (`AGENTS.md`
  riga 19).
- Gli adapter non detengono policy di esperimento (`AGENTS.md` riga 20).
- `WorkloadAdapter` e `AttributionEngine` **non** diventano porte separate:
  `WorkloadLifecycleAdapter` (`workload.py:26`) e `MeasurementService._attribute`
  (`service.py:244`) coprono già i due ruoli.

## Gate

- `domain.py` e `ports.py` non importano moduli di piattaforma (verificato).
- Contract test per ogni porta.

## Ancoraggi

- `architecture_v2/ports.py:5-21`, `domain.py:1-7`.
- `adapters/windows_emi.py:17`, `adapters/linux_rapl.py:13`, `adapters/factory.py:37`.