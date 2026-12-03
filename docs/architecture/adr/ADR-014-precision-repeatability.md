# ADR-014 — Ripetibilità precision-based con cap preregistrati

**Stato:** Proposed
**Data:** 2 dicembre 2026
**Contesto collegato:** §6.3, `evaluation.py`, `paired_statistics.py`

## Contesto

La ripetibilità di una misura energetica e la stima dell'accuratezza richiedono
replicazioni e un'unità statistica chiara: il task, non la riga.

## Decisione

Ripetibilità misurata con repliche e intervalli di confidenza preregistrati (cap),
non soglie spostate dopo i dati. L'unità statistica di un benchmark ripetuto è il
**task**; accanto a Wilson a livello di riga si pubblica un bootstrap a cluster di
task. L'accuratezza sul benchmark è distinta dalla generalizzazione a una popolazione
più ampia (ADR-020).

## Opzioni considerate

1. **Soglie post-hoc** — non valide. Scartata.
2. **Cap preregistrati; bootstrap task-clustered** — uncertainty onesta. **Scelta.**

## Conseguenze

- `paired_statistics.py:90` bootstrap task-clustered, seed `20261202`, 4000
  resample (`:95-96`).
- Wilson 95% a livello di item con nota sui limiti (`evaluation.py:149-164`).

## Gate

- Seed riproducibile; intervalli dichiarati con metodo; cap preregistrati prima dei
  dati.

## Ancoraggi

- `architecture_v2/paired_statistics.py:90-192`, `evaluation.py:149-164`.