# ADR-020 — Distinzione accuratezza sul benchmark vs generalizzazione

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** ADD §6.3, `evaluation.py`, `paired_statistics.py`, ADR-014

## Contesto

L'accuratezza misurata su un benchmark è una stima campionaria su quel task set,
non una stima di performance su una popolazione più ampia di quesiti.

## Decisione

Si distingue sempre **accuratezza sul benchmark** (con intervallo di campionamento,
es. Wilson per item, `evaluation.py:149-164`) dalla **generalizzazione** a una
popolazione più ampia, che richiede task clusterati, run ripetute e incertezza del
giudice analizzati separatamente. L'unità statistica è il task
(`paired_statistics.py:90`).

## Opzioni considerate

1. **Accuracy globale come numero unico** — nasconde incertezza e clustering.
   Scartata.
2. **Accuracy per benchmark con intervallo + analisi cluster separata** — onesto.
   **Scelta.**

## Conseguenze

- Wilson quantifica solo incertezza per-item; nota esplicita sui limiti
  (`evaluation.py:150-154`).
- Bootstrap task-clustered per confronti appaiati (`paired_statistics.py:90-96`).

## Gate

- Ogni report accuracy ha intervallo e metodo; la generalizzazione è dichiarata
  separatamente o non reclamata.

## Ancoraggi

- `architecture_v2/evaluation.py:149-164`, `paired_statistics.py:90-192`; ADD §6.3.