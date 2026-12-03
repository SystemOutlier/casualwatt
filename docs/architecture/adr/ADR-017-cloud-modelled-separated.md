# ADR-017 — Cloud/network come stimandi `modelled` separati, mai sommati al locale

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** ADD §6.2, `CLOUD_ENERGY_V2.md`, ADR-011

## Contesto

Il server cloud non è leggibile localmente. EcoLogits, il modello analitico
SweetSpot e la stima di rete sono modelli, non misure. TokenPowerBench è
riferimento metodologico per prefill/decoding e calibrazione.

## Decisione

Sottosistema Cloud/Modelled energy separato. Ogni stima è
`EnergyKind.MODELLED` con assunzioni, versione, parametri, fonte e incertezza.
Locale, rete e cloud restano confini distinti; **mai sommati** se sovrapposti.
Le formule da paper (SweetSpot, FLOPs-to-energy, MoE) sono estimator versionati:
la loro accuratezza non è attribuita a CasualWatt senza replica.

## Opzioni considerate

1. **Totale unico locale+rete+cloud** — confine oscuro e doppio conteggio.
   Scartata.
2. **Stimandi `modelled` separati con confine dichiarato** — ogni termine è
   etichettato. **Scelta.**

## Conseguenze

- `CLOUD_ENERGY_V2.md` descrive EcoLogits (GenAI Impact, datasheet-based),
  SweetSpot (prefill/decoding), TokenPowerBench (riferimento), rete (coefficiente
  documentato; `0,05 µJ/bit` non validato).
- `EnergyQuantity.kind=MODELLED` (`domain.py:13`).

## Gate

- Test con parametri sintetici; confronto TokenPowerBench; nessuna somma fra
  perimetri sovrapposti.

## Ancoraggi

- ADD §6.2, §12; `CasualWatt_Architecture_Blueprint_v0.3.md:530`;
  `Misurazione del consumo.md:29,31`; `miglioramenti proposta.md:7,43`.