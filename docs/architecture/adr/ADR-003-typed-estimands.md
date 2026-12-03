# ADR-003 — Risultati tipizzati estimand-first; boundary obbligatorio

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `domain.py`, `components.md` §2.1

## Contesto

Una misura energetica senza estimand dichiarato e senza perimetro fisico è
ambigua: non si sa se è energia di package, di processo, attribuita o modellata.

## Decisione

Ogni grandezza è un tipo immutabile con `EnergyKind`, `method`, `domain`,
`uncertainty_j` e provenienza (`inputs`, `notes`). Il confine (`domain`) è
obbligatorio e non vuoto. `MeasurementResult` porta `gross`/`baseline`/
`incremental`/`attribution` distinti.

## Opzioni considerate

1. **Valori scalari con metadati sparsi** — provenienza persa. Scartata.
2. **Tipi immutabili estimand-first** — provenienza e dominio sempre presenti.
   **Scelta.**

## Conseguenze

- `EnergyQuantity` richiede `method` e `domain` non vuoti (`domain.py:54-55`).
- `EnergyReading` richiede `method`, `domain`, `counter_id` (`domain.py:89-90`).
- I domini sovrapponibili non si sommano (`AGENTS.md` regola 7).

## Gate

- Test di dominio su finitezza, valori firmati, serializzazione, semantiche.

## Ancoraggi

- `architecture_v2/domain.py:40-90`, `:269-375`.