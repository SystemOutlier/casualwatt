# ADR-006 — `baseline_legacy_v1` mantenuto come profilo riproducibile

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `baseline.py`, §6 migration Fase C

## Contesto

Il protocollo legacy (mediana di 3 finestre pre da 30 s, budget in quadratura,
`benchmark_v4.py:1023`) è congelato e usato dalle campagne P1–P6. Non va
sostituito senza evidenza sperimentale.

## Decisione

Mantenere `baseline_legacy_v1` come profilo riproducibile e confrontabile. La v2
(`baseline.py` session-matched pre/post) è il successore designato, ma il legacy
resta un'opzione del protocollo versionato.

## Opzioni considerate

1. **Sostituire subito il legacy** — rompe la confrontabilità con i dati storici.
   Scartata.
2. **Mantenere entrambi come profili versionati** — ogni run dichiara il proprio
   `protocol_version`. **Scelta.**

## Conseguenze

- I record storici restano evidenza; non si riscrivono silently (`AGENTS.md`
  regola 9).
- `BaselineSnapshot.protocol_version` distingue i profili (`domain.py:114`).

## Gate

- Ogni run registra il profilo usato; replay (`storage.py:246`) ricalcola con lo
  stesso profilo.

## Ancoraggi

- `architecture_v2/baseline.py:105-271`, `domain.py:106-124`.
- `benchmark_v4.py:1023` (`block_baseline`).