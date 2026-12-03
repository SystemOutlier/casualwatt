# ADR-005 — Baseline session-matched pre/post bounded-adaptive (v2) sostituisce il default legacy

**Stato:** Proposed protocol v2
**Data:** 2 dicembre 2026
**Contesto collegato:** `baseline.py`, `acquisition.py`, `baseline_session.py`

## Contesto

La baseline non è una costante universale: è proprietà di una sessione e di un
dominio energetico dichiarato. Il default legacy (mediana di 3 finestre pre,
budget in quadratura) resta riproducibile ma non è l'unico protocollo possibile.

## Decisione

Il protocollo v2 usa osservazioni **pre e post** workload, acquisizione adattiva
bounded, riepiloghi robusti, diagnostica di stabilità/drift e identificatore di
profilo di sessione. La baseline è usata **solo se stabile**; se instabile o
insufficiente non viene sottratta.

## Opzioni considerate

1. **Soglia idle fissa universale** — non valida su macchine diverse. Scartata.
2. **Baseline session-matched bounded-adaptive** — adatta durata e numero di
   blocchi, richiede stabilità. **Scelta (protocollo v2, da validare con pilota).**

## Conseguenze

- `SessionBaselineAnalyzer.analyze_blocks` calcola mediana per fase, CV fra blocchi,
  drift, incertezza = errore standard robusto (`baseline.py:187-271`).
- `BaselineSessionWorkflow` è monouso, blocchi pre/post non sovrapposti
  (`baseline_session.py:37-139`).
- Le soglie restano **non validate** finché un pilota multi-macchina non le congela
  (gate scientifico aperto, ADD §9).

## Gate

- Test sintetici pre/post; campagna di ripetibilità (gate scientifico aperto).
- Baseline instabile mai sottratta (`service.py:159-161`).

## Ancoraggi

- `architecture_v2/baseline.py:105-271`, `acquisition.py:124-232`,
  `baseline_session.py:75-139`.
- `BASELINE_PROTOCOL_V2.md`, `BASELINE_ACQUISITION_V2.md`.