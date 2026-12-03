# ADR-007 — Energia incrementale negativa preservata, mai clampata

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `service.py`, `acquisition.py`, §2.4

## Contesto

Un delta di contatore o un `E_gross − E_baseline` può essere negativo per
variabilità e incertezza. Clampare a zero rende il report "plausibile" ma falso.

## Decisione

I valori negativi misurati o derivati si conservano e si segnalano, mai si
clampano a zero. Il segno è informazione (`AGENTS.md` regola 5;
`casualwatt_revisione_teorica.md:142`).

## Opzioni considerate

1. **Clamp a zero** — nasconde reset/variabilità. Scartata.
2. **Conservare il valore firmato con flag/ragione** — il negativo resta visibile e
   spiegato. **Scelta.**

## Conseguenze

- `E_incremental` è `gross − baseline` firmato (`service.py:174-177`), con nota
  «signed value retained».
- Il sampler di contatore solleva errore su decremento (reset/wrap), non clampa
  (`acquisition.py:62-63`, `:81-82`).
- Il dominio non impone non-negatività su `EnergyQuantity.joules` (`domain.py:40-55`).

## Gate

- Test che verificano la conservazione del segno negativo e la ragione dichiarata.

## Ancoraggi

- `architecture_v2/service.py:174-177`, `acquisition.py:62-82`, `domain.py:40-55`.