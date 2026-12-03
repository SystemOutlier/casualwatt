# ADR-015 — Validità a livelli software/metrologico/scientifico

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `system-context.md` §7, `ARCHITECTURE_V2.md` §9

## Contesto

Un test verde non valida un sensore hardware né un risultato scientifico. I tre
livelli vanno dichiarati distinti.

## Decisione

Validità a tre livelli, non comprimibili in un unico suite verde:

1. **software** — test deterministici con fake (logica e contratti);
2. **metrologico** — confronto con strumento indipendente, bias, ripetibilità,
   incertezza (non in questa fase; ADR §10 decisione 3);
3. **scientifico** — scoring indipendente, potenza statistica, incertezza
   campionaria.

## Opzioni considerate

1. **Unico gate verde** — confonde i livelli. Scartata.
2. **Tre livelli dichiarati separatamente** — ogni claim dice a che livello vale.
   **Scelta.**

## Conseguenze

- Un unit test con fake prova solo la logica software (`ARCHITECTURE_V2.md` §9).
- `source_independence` resta `unverified` (`validation.py:61`).

## Gate

- Ogni report dichiara il livello di validità raggiunto; nessun claim metrologico
  dai soli test software.

## Ancoraggi

- `ARCHITECTURE_V2.md` §9; `architecture_v2/validation.py:61,85`.