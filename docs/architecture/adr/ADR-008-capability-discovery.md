# ADR-008 — Capability discovery e stati unavailable espliciti

**Stato:** Adopted in design
**Data:** 2 dicembre 2026
**Contesto collegato:** `adapters/factory.py`, `adapters/errors.py`, §6.1

## Contesto

Assumere un sensore per nome di piattaforma è fragile. Una capacità non
supportata non è una misura di successo né uno zero.

## Decisione

Capability discovery a runtime: ogni provider/adapter dichiara disponibilità,
dominio, unità, risoluzione, limiti. L'assenza è uno stato esplicito
(`EnergySourceUnavailable`, `UnsupportedEnergyPlatform`), mai un fallback
silenzioso a un altro sensore né una lettura nulla (`AGENTS.md` regole 6, 10).

## Opzioni considerate

1. **Selezione per nome OS con fallback a zero** — falsa misura. Scartata.
2. **Discovery + stati unavailable espliciti** — ogni provider interrogato per
   capability; i non supportati dichiarati. **Scelta.**

## Conseguenze

- `factory.py:46-48` non ricade su un altro sensore né inventa letture nulle.
- `adapters/errors.py:3` (`EnergySourceUnavailable`); `factory.py:14`
  (`UnsupportedEnergyPlatform`).
- `observation.py:50-51` non inferisce contatori mancanti come zero.

## Gate

- Contract test: provider non disponibile → eccezione esplicita, non zero.
- Capability matrix per macchina reale (Fase E).

## Ancoraggi

- `architecture_v2/adapters/factory.py:14,37-64`, `adapters/errors.py:3`,
  `observation.py:46-51`.