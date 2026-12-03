# ADR-018 — Backend di inferenza sostituibili + integrazione LM Evaluation Harness

**Stato:** Proposed
**Data:** 2 dicembre 2026
**Contesto collegato:** ADD §6.3, `EVALUATION_HARNESS_V2.md`, `evaluation.py`

## Contesto

CasualWatt deve misurare qualsiasi runtime (Ollama, API cloud, altri) e valutare su
benchmark standard e personalizzati, senza che il misuratore conozca il modello.

## Decisione

Backend di inferenza sostituibili dietro la porta `InferenceBackend`
(`run(request) -> InferenceOutcome`): Ollama locale, API cloud, altri runtime.
Integrazione con **LM Evaluation Harness** (EleutherAI) e suite specifiche come
adapter di benchmark. Telemetria per run: token in/out, latenza, TTFT, throughput,
energia, costo.

## Opzioni considerate

1. **Solo Ollama hard-coded** — non confrontabile. Scartata.
2. **Backend sostituibili + harness esterno come adapter** — estendibile e
   confrontabile. **Scelta.**

## Conseguenze

- Il workload è osservato, non posseduto (`workload.py:26`).
- `EvaluationRecord` registra scorer/versione, dataset/revisione/split
  (`evaluation.py:20-81`).
- Multi-agente e tool-using: costo dell'intera traiettoria
  (`casualwatt_revisione_teorica.md:73`).

## Gate

- Contract test per backend con fake; scoring indipendente; join su `(run_id,
  workload_id)` (`evaluation.py:131-138`).

## Ancoraggi

- ADD §6.3, §12; `architettura software.md` §5.6, §13; `architecture_v2/evaluation.py:20-210`.