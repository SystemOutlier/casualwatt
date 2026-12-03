# ADR-013 — Safety modes; cleanup dei soli processi posseduti; observe default

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `workload.py`, `observation.py`, `ports.py`

## Contesto

L'isolamento deve ridurre le interferenze senza compromettere la macchina. Chi
osserva non deve terminare processi che non ha creato.

## Decisione

Modalità di sicurezza graduate (`guided`/`controlled`); di default si **osserva**
soltanto. Il cleanup tocca solo processi posseduti dal chiamante. Gli observer non
killano (`AGENTS.md` riga 21; `ports.py:18-21`).

## Opzioni considerate

1. **Chiusura indiscriminata dei processi** — compromette il sistema. Scartata.
2. **Observe default; cleanup dei soli processi posseduti** — sicuro e tracciabile.
   **Scelta.**

## Conseguenze

- `WorkloadLifecycleAdapter` non crea/termina/possiede processi; `cleanup` gira
  anche se `prepare` fallisce (`workload.py:26-68`).
- `WorkloadObserver` «never owns or kills processes» (`ports.py:19`).
- `ProcessTreeUsageObserver` non controlla processi (`observation.py:50-51`).

## Gate

- Test che verificano ausencia di kill e cleanup dei soli posseduti.

## Ancoraggi

- `architecture_v2/workload.py:26-68`, `ports.py:18-21`, `observation.py:46-51`.