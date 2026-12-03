# ADR-019 — Robustezza del valutatore come proprietà dello scorer

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** ADD §6.4, `EVALUATION_HARNESS_V2.md`, `evaluation.py`

## Contesto

Il criterio robusto individuato nel codebase (`robust_evaluator.py`,
`mudilab_adapter.py`) va recepito nel disegno v2: lo scoring deve essere
verificabile e tracciabile, unabhängig dal misuratore.

## Decisione

Proprietà di robustezza dello scorer: negazioni/ambiguità riconosciute; ground
truth validato (riferimento non valido → `None`, non accuratezza inventata);
tool call con esito verificabile (non verificabile → `indeterminate`); confidenza
euristica distinta da probabilità calibrata; valori non finiti rifiutati;
intervalli di confidenza; motivazione e tracciabilità di ogni verdetto (metodo,
versione, argomenti, ragione).

## Opzioni considerate

1. **Scoring binario semplice** — fragile su negazioni/ambiguità/tool. Scartata.
2. **Scorer robusto con tracciabilità** — ogni verdetto motivato. **Scelta.**

## Conseguenze

- `EvaluationRecord` porta `outcome`, `exclusion_reason`, riferimenti di
  adjudication (`evaluation.py:20-81`).
- Il criterio robusto resta **secondario**; il riferimento ufficiale resta il
  criterio delle misure pubblicate.

## Gate

- Test sui rami (numero univoco/marcatore, controfattuale, GT non valido,
  estrazione indeterminata, tool non verificabile); non finiti rifiutati.

## Ancoraggi

- ADD §6.4; `architecture_v2/evaluation.py:20-81`; `evaluation.py:149-164` (Wilson).