# ADR-011 — Cloud/network = estimandi modellati con assunzioni esplicite

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** §6.2, `domain.py` EnergyKind.MODELLED

## Contesto

Il server remoto non espone contatori leggibili localmente. Cloud e rete sono
stimandi modellati o provider-reported, con confine proprio.

## Decisione

Energia cloud e di rete sono `EnergyKind.MODELLED` (o `EXTERNAL_REFERENCE` se
telemetria provider verificabile), mai `MEASURED`. Ogni modello registra
assunzioni, versione, parametri, fonte e incertezza. Client locale, rete e server
cloud restano confini separati e non si sommano senza dichiarare natura e confine
(`casualwatt_revisione_teorica.md:14`; ADR-017).

## Opzioni considerate

1. **Sommare locale+rete+cloud in un totale** — doppio conteggio e confine oscuro.
   Scartata.
2. **Stimandi `modelled` separati con confine dichiarato** — ogni termine dice cosa
   è. **Scelta.**

## Conseguenze

- EcoLogits e modelli analitici (SweetSpot) sono adapter di stima versionati, non
  provider hardware (`CasualWatt_Architecture_Blueprint_v0.3.md:530`).
- Il coefficiente di rete `0,05 µJ/bit` non ha fonte IEEE verificata e non è un
  default validato (`architettura software.md` §6).
- `EnergyQuantity.kind` distingue `modelled` da `measured` (`domain.py:9-14`).

## Gate

- Test con parametri sintetici; nessuna somma fra perimetri sovrapposti; nessuna
  accuratezza del paper attribuita senza replica.

## Ancoraggi

- `architecture_v2/domain.py:9-14`; §6.2; `CLOUD_ENERGY_V2.md`.