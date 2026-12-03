# ADR-001 — Modular monolith, non microservizi

**Stato:** Proposed
**Data:** 2 dicembre 2026
**Contesto collegato:** `overview.md` §2, `target-structure.md` §1

## Contesto

CasualWatt deve essere un unico programma installabile ed eseguibile su Windows e
Linux, composto da moduli indipendenti e sostituibili. La fase attuale del
progetto non richiede distribuzione, scalabilità orizzontale o team separati.

## Decisione

Adottare un **modular monolith Python** con confini esagonali. Ogni sorgente
energetica, OS, backend LLM, metodo di attribuzione e strumento statistico è un
modulo sostituibile dietro porta, senza distribuire il sistema in microservizi.

## Opzioni considerate

1. **Microservizi** — complessità di orchestrazione, rete, persistenza distribuita
   e telemetria senza vantaggio concreto nella fase attuale. Scartata.
2. **Modulo monolitico senza confini** — evoluzione difficile, dipendenze
   implicite. Scartata.
3. **Modular monolith con confini esagonali** — semplicità di sviluppo,
   indipendenza dei moduli, testabilità con fake. **Scelta.**

## Conseguenze

- Un solo processo, un solo `pyproject.toml`, test deterministici con fake.
- I confini (`domain`/`application`/`adapters`) vanno rispettati per mantenere la
  sostituibilità.
- L'adozione è a costo di disciplina architetturale, non di infrastruttura.

## Gate

- La suite v2 e la suite legacy restano verdi su Python 3.11–3.13.
- Nessuna dipendenza da infrastruttura distribuita introdotta in `domain`/
  `application` (`AGENTS.md` riga 19).

## Ancoraggi

- `architecture_v2/domain.py:1-7`, `ports.py:1-3` (nessun import di piattaforma).
- `ricerche/architettura software.md` §1, §14.