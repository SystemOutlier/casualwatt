# ADR-009 — Raw journal append-only; derived versionati

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `storage.py`, `export.py`

## Contesto

I dati grezzi devono restare immutabili per essere riproducibili; i derivati possono
essere ricalcolati ma devono riferire inputs e versione dell'algoritmo.

## Decisione

Persistenza canonica append-only: journal JSONL hash-chained per le osservazioni
grezzo e i record di risultato; i derivati sono versionati e riferiscono gli ID raw.
Il CSV è un export, non il contratto di dominio (`AGENTS.md` riga 23).

## Opzioni considerate

1. **Solo CSV** — perde provenance e immutabilità. Scartata.
2. **Journal append-only hash-chained + export versionati** — replay verificabile.
   **Scelta.**

## Conseguenze

- `CanonicalRunStore` (`storage.py:81-530`): `append_result` (`:102`), `replay`
  (`:131`), `replay_measurement` (`:246`), `export_csv` (`:379`).
- **Riga finale troncata rifiutata e non riparabile automaticamente**
  (`storage.py:142-143`); `abort_incomplete_transaction` (`:481`) per transazioni
  parziali.
- Export v2: `RESULT_CSV_COLUMNS` 24 (`export.py:13`), schema
  `casualwatt.measurement-result.csv/1`.

## Gate

- Round-trip serializzato, hash verificati, duplicati rifiutati, alterazione
  rilevata, ricalcolo dai raw.

## Ancoraggi

- `architecture_v2/storage.py:81-530`, `export.py:13-42`.