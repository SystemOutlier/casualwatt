# ADR-010 — Evaluation quality indipendente dall'energy engine

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `evaluation.py`, §6.3

## Contesto

Lo scoring della risposta non deve dipendere dal sensore energetico né dal runtime;
l'energia non deve contaminare la qualità e viceversa.

## Decisione

Valutazione come record indipendente (`EvaluationRecord`), collegata alla misura
**solo** tramite identificatori `(run_id, workload_id)`. L'acquisition energetica
non dipende dal giudice (`AGENTS.md` regola 8).

## Opzioni considerate

1. **Scoring dentro il misuratore** — accoppia qualità e sensore. Scartata.
2. **Record indipendente, join su ID** — separati ma collegabili. **Scelta.**

## Conseguenze

- `summarize_evaluations` fa join solo su `(run_id, workload_id)`
  (`evaluation.py:131-138`).
- Misure incomplete/invalid non entrano negli aggregati energetici ma restano per
  diagnostica (`evaluation.py:173-180`).
- Wilson 95% per accuratezza a livello di item (`evaluation.py:149-164`), con nota
  che task clusterati e run ripetute richiedono analisi separate.

## Gate

- Test di join, di esclusione delle misure non complete, di ECPC indefinito a
  zero corrette (`pareto.py:40-41`).

## Ancoraggi

- `architecture_v2/evaluation.py:20-210`, `pareto.py:40-41`.