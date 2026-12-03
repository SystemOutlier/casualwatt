# ADR-012 — CSV P5 come exporter, non schema interno

**Stato:** Proposed
**Data:** 2 dicembre 2026
**Contesto collegato:** `casualwatt_csv_export.py`, `storage.py`, `export.py`

## Contesto

Lo schema CSV P5 (`CSV_COLUMNS`, `casualwatt_csv_export.py:17`) è il formato storico
delle campagne. Il dominio v2 ha il suo schema canonica (`storage.py`, `export.py`).

## Decisione

Il CSV P5 è un **exporter** di compatibilità, non il contratto di dominio. Il
dominio usa record strutturati versionati; il CSV v2 (`export.py:13`) è un altro
export. Non si estende il dominio per far entrare colonne nel CSV.

## Opzioni considerate

1. **CSV come contratto interno** — lega il dominio a un formato piatto. Scartata.
2. **CSV come exporter; dominio su record versionati** — evolution senza rompere i
   dati storici. **Scelta.**

## Conseguenze

- `export.py` produce `casualwatt.measurement-result.csv/1` (24 colonne) dal
  record canonico, non il contrario.
- Il legacy P5 resta leggibile da un importatore one-way; il nuovo codice non
  dipende dal layout delle colonne storiche (`ARCHITECTURE_V2.md` §7).

## Gate

- `validate_csv` sul legacy; round-trip del v2.

## Ancoraggi

- `architecture_v2/export.py:13-42`, `storage.py:379-383`;
  `casualwatt_csv_export.py:17`.