# Modello energetico cloud v2

**Tipo:** specifica cloud (ADD v2 §6.2, ambito 2).
**Baseline:** worktree `architecture/rebuild-v2` (`d484f822c`).
**Data:** 2 dicembre 2026.
**Stato:** documento di progettazione. Nessun codice; Fase G.

> Principio: cloud e rete sono **stimandi modellati** (`EnergyKind.MODELLED`),
> non misure. Confini locale / rete / cloud separati e **mai sommati** se
> sovrapposti (ADR-011, ADR-017). Ogni modello registra assunzioni, versione,
> parametri, fonte e incertezza.

## 1. Sottosistema

Bounded context **Cloud/Modelled energy**, separato da Measurement. Porta prevista
`CloudEnergyEstimator.estimate(request) -> EnergyQuantity(kind=MODELLED)`
(introdotta con il primo adapter, Fase G — nessuna interfaccia vuota in Fase A).

## 2. Componenti

| Componente | Ruolo | Classificazione fonte | Limiti |
|---|---|---|---|
| **EcoLogits** (GenAI Impact) | Stima modellistica: latenza per token, consumo GPU, PUE data center, impatto carbonio | Progetto software (libreria Python) | Basata su modelli matematici e datasheet, **non** misure in tempo reale; non sostituisce misurazioni reali (`Misurazione del consumo.md:29`) |
| **Modello analitico** (ispirato a SweetSpot) | Stima con separazione **prefill/decoding**, FLOPs-to-energy, MoE active parameters | Ricerca scientifica (paper) | Formule da paper = estimator versionati; accuratezza del paper **non** attribuita a CasualWatt senza replica (`CasualWatt_Architecture_Blueprint_v0.3.md:530`) |
| **TokenPowerBench** | Riferimento metodologico per calibrazione e confronto (fasi prefill/decoding, GPU vs CPU granulare) | Progetto software / benchmark | Riferimento, non adapter (`miglioramenti proposta.md:7,43`) |
| **Stima di rete** | Energia di rete come componente separata, coefficiente documentato | — | `0,05 µJ/bit` non ha fonte IEEE verificata; non è default validato (`architettura software.md` §6) |
| **Telemetria provider** | Dati server EFFETTIVI se il provider li espone verificabili | Provider cloud | Usata solo con confine dichiarato; altrimenti `modelled` |

## 3. Distinzione delle fasi di inferenza

Prefill (elaborazione prompt + cache) e decoding (generazione autoregressiva) hanno
profili energetici diversi; il decoding domina ma risente del prefill
(Solovyeva & Castor 2026, `Misurazione del consumo.md:31`). Il modello analitico
separa le due fasi; il buffer di monitoraggio pre/post (es. 0,5 s) cattura i picchi
(Husom et al. 2024 MELODI, `Misurazione del consumo.md:31`).

## 4. Regole

- Ogni output `modelled` porta: `method`, `domain` (es. `cloud_server`,
  `network`), versione, parametri, fonte, incertezza, assunzioni
  (`EnergyQuantity`, `domain.py:40-55`).
- **Non sommare** output che rappresentano lo stesso perimetro (locale + rete +
  cloud del medesimo servizio).
- Non confondere energia elettrica con emissioni/costo: CO2e e costo sono
  conversioni a valle con fattore di rete, PUE, regione, periodo dichiarati
  (`casualwatt_revisione_teorica.md:202-212`).

## 5. Verifica

- Test con parametri sintetici; confronto con TokenPowerBench come riferimento
  metodologico; nessuna somma fra perimetri sovrapposti; nessuna accuratezza del
  paper attribuita senza replica.

## 6. Fonti

- EcoLogits: GenAI Impact, libreria Python — progetto software
  (`Misurazione del consumo.md:29`).
- SweetSpot / FLOPs-to-energy / MoE: paper — ricerca scientifica
  (`CasualWatt_Architecture_Blueprint_v0.3.md:530`).
- TokenPowerBench: benchmark — progetto software (`miglioramenti proposta.md:7,43`).
- Solovyeva & Castor (2026), Husom et al. (2024) MELODI: arXiv/IEEE — ricerca
  scientifica (`Misurazione del consumo.md:31`).