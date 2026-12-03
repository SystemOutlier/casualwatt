# ADR-004 — Separazione observation / incremental / allocation / model

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `service.py`, `components.md` §2.3–2.5

## Contesto

Confondere misura diretta, energia incrementale, allocazione a processo e stima
modellistica produce claim non difendibili scientificamente.

## Decisione

Separare quattro livelli:

1. **observation** — lettura grezza del contatore (`EnergyReading`);
2. **incremental** — `E_gross − E_baseline` firmato (`service.py:174-177`);
3. **allocation** — quota per modello dichiarato (`service.py:270-274`,
   `EnergyKind.ATTRIBUTED`);
4. **model** — stimando cloud/network (ADR-011), distinto dal client locale.

## Opzioni considerate

1. **Un unico campo energia** — confusione fra livelli. Scartata.
2. **Quattro livelli etichettati** — ogni numero dichiara cosa è. **Scelta.**

## Conseguenze

- La quota CPU-time è `attributed`, mai misura diretta (`service.py:273`).
- L'incrementale non è calcolato se la baseline non è qualificata
  (`service.py:163-164`).
- L'allocazione è bloccata se l'osservazione è incoerente (`service.py:252-268`).

## Gate

- Test che verificano la non allocazione in assenza di denominatore valido.

## Ancoraggi

- `architecture_v2/service.py:139-183`, `:244-275`.