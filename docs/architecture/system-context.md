# CasualWatt — system context

**Tipo:** vista di contesto (Fase A dell'ADD v2).
**Baseline di riferimento:** `main-integration` a `36098478`; worktree `architecture/rebuild-v2` (`d484f822c`).
**Data:** 2 dicembre 2026.
**Stato:** documento di architettura. Nessuna modifica a codice, test o dataset.

> Vincolo (Master Brief §4, `AGENTS.md` del worktree): ogni valore congelato ha
> provenienza verificabile; nessuna misura diretta è confusa con una stima; i
> domini energetici sovrapponibili non si sommano; una misura mancante non è zero.

## 1. Perimetro del sistema

CasualWatt v2 è un **modular monolith Python** che misura l'energia e le risorse
computazionali di un carico di lavoro (tipicamente inferenza SLM/LLM locale) e ne
valuta la qualità. Il sistema è un unico processo installabile su Windows e Linux;
i confini verso l'esterno sono porte (`architecture_v2/ports.py`) implementate da
adapter (`architecture_v2/adapters/`).

## 2. Attori

| Attore | Ruolo | Interazione |
|---|---|---|
| Ricercatore | Definisce il disegno sperimentale, avvia le campagne, legge i risultati | CLI, GUI, file di configurazione, report |
| CLI / entry point | Composizione di sorgente, baseline, workload, storage; avvio di una run | Chiama `MeasurementRunner.run` (`runner.py:48`) — oggi non ancora cablato in produzione |
| GUI | Pannello di controllo e diagnostica della misura | Lager del percorso legacy; migrazione alla application API v2 rinviata alla Fase B |
| Harness di esperimento | Esegue benchmark e scoring, coordina ripetizioni e controlli | Fornisce workload e evaluation record; non possiede i sensori |
| Sviluppatore/maintainer | Estende porte e adapter, esegue test e CI | Aggiunge adapter senza toccare `domain`/`application` |

## 3. Sistemi esterni

| Sistema esterno | Confine | Trattamento v2 |
|---|---|---|
| Sistema operativo (Windows/Linux) | Fornisce contatori (EMI, RAPL), process table, CPU times | Implementato da adapter; `domain`/`application` non importano API di OS (`AGENTS.md` riga 19) |
| Driver/contatore EMI (Windows) | Contatore cumulativo del package CPU via IOCTL | Wrappato da `adapters/windows_emi.py:17` (`method=emi-counter`, `domain=cpu_package`); backend legacy `EMICounterBackend` importato lazy (`factory.py:53`) |
| Powercap/RAPL (Linux) | Contatore cumulativo di zona | Wrappato da `adapters/linux_rapl.py:13` (`method=rapl`); backend legacy `RAPLBackend` (`factory.py:59`) |
| Motore LLM (Ollama, runtime locale, API remota) | Esegue il workload; fornisce token, latenza, throughput | Osservato come workload; il misuratore non conosce il modello (`ARCHITECTURE_V2.md` §8) |
| Process table / CPU times | Identità e CPU-time per processo | Letta da `adapters/windows_process_tree.py` via `energy/process_tree.py` (import statico diretto, `:10-16`) |
| GPU (NVIDIA NVML/DCGM, AMD ROCm SMI, AMDGPU hwmon, AMD ADL) | Energia/potenza di board e, se supportata, per processo | Provider opzionali, non ancora implementati in v2 (Fase E); domini distinti dalla board; vedi `PROVIDERS_V2.md` |
| PowerJoular | Riferimento comparativo cross-platform (CPU/GPU) | Strumento standalone (Ada, GPL-3); **non** provider primario, confronto in `validation.py:85` |
| Misuratore esterno (wattmetro) | Riferimento indipendente di energia di sistema | Dominio separato; **non eseguito in questa fase** (ADD §9, decisione 3) |
| Cloud/network | Energia del server remoto e della rete | Stimandi modellati con assunzioni esplicite (ADR-011); domini separati dal client locale |
| Storage locale | Persistenza canonica append-only ed export | `storage.py` (journal hash-chained) ed `export.py` (CSV v2) |

## 4. Confini e regole di dipendenza

```
        ┌─────────────────────────────────────────────┐
        │  Attori: ricercatore, CLI, GUI, harness       │
        └───────────────┬─────────────────────────────┘
                        │ (entry points)
        ┌───────────────▼─────────────────────────────┐
        │  Application: MeasurementService, Runner     │
        └───────────────┬─────────────────────────────┘
                        │ (ports)
        ┌───────────────▼─────────────────────────────┐
        │  Domain: tipi immutabili, semantiche energia │
        └───────────────▲─────────────────────────────┘
                        │ (implemented by)
        ┌───────────────┴─────────────────────────────┐
        │  Adapters: EMI, RAPL, process tree, storage  │
        └─────────────────────────────────────────────┘
```

- La dipendenza è **verso l'interno**: `domain ← application ← adapters ← entry
  points` (`AGENTS.md` riga 18).
- `domain` e `application` **non** importano OS, SDK vendor, GUI, database o
  framework di benchmark (`AGENTS.md` riga 19). Verificato: `domain.py:1-7` e
  `ports.py:1-3` non importano moduli di piattaforma.
- Gli adapter implementano porte e **non** detengono policy di esperimento
  (`AGENTS.md` riga 20).
- La persistenza canonica è record strutturati versionati; il CSV è formato di
  export, non contratto di dominio (`AGENTS.md` riga 23; `export.py:13`).

## 5. Confini energetici

I domini energetici non si sommano se sovrapponibili (`AGENTS.md` regola 7;
`ARCHITECTURE_V2.md` §3):

- package CPU (PKG) e sotto-domini PP0/PP1 non sono additivi;
- energia di board GPU e allocazione di processo GPU sono livelli semantici
  distinti;
- energia del server cloud e energia del client locale sono confini separati.

Un accordo fra due strumenti che leggono lo stesso contatore è **coerenza di
lettura**, non validazione indipendente del sensore (`validation.py:61`,
`SOURCE_VALIDATION_V2.md`).

## 6. Stati di indisponibilità

Una capacità non supportata è un risultato esplicito, non uno zero fabbricato
(`AGENTS.md` regola 6; `ARCHITECTURE_V2.md` §5):

- `adapters/errors.py:3` definisce `EnergySourceUnavailable`;
- `factory.py:14` definisce `UnsupportedEnergyPlatform` per l'OS non coperto;
- `factory.py:46-48` non ricade mai su un altro sensore né inventa una lettura
  nulla;
- `observation.py:50-51` non inferisce contatori mancanti come zero.

## 7. Criteri di validazione a livelli

La validazione è a strati e non si comprime in un unico test verde
(`ARCHITECTURE_V2.md` §9; ADR-015):

1. software (test deterministici con fake);
2. metrologico (confronto con strumento indipendente — non in questa fase);
3. scientifico (scoring indipendente, potenza statistica, incertezza).

Un test unitario con un fake prova solo la logica software, non valida un sensore
hardware.