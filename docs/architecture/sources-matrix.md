# Matrice fonti → metodologia → componente → verifica

**Tipo:** tracciabilità (ADD v2 §12, ambito 6).
**Data:** 2 dicembre 2026.
**Stato:** documento di tracciabilità. **Non si attribuiscono alle fonti formule o
risultati che non supportano.**

Classificazione fonti: **STD** = standard; **DOC** = documentazione tecnica;
**RIC** = ricerca scientifica; **SW** = progetto software; **INT** = ricerca interna.

| Fonte | Cls | Principio metodologico | Componente v2 | Verifica |
|---|---|---|---|---|
| Microsoft EMI / Windows E3 | DOC | Contatore cumulativo pWh→J via IOCTL; E3 è stima di processo | `adapters/windows_emi.py:17` (EMI); E3 come `external_reference` | Contract test EMI fake; `SOURCE_VALIDATION_V2.md` |
| Linux powercap/RAPL; AMD `amd_energy` | DOC | Contatore µJ per zona; wrap solo se documentato | `adapters/linux_rapl.py:13`; AMD Fase E | Contract test; capability matrix |
| Driver PawnIO | DOC/SW | MSR package, fallback dichiarato di EMI; processo elevato | `energy/pawnio_backend.py`; adapter Fase E | `pawnio_probe` A-B-A |
| NVIDIA NVML / DCGM | DOC | Energia µJ (Tesla+) o potenza W; board-level, non per processo; campionamento parcial | Provider NVML Fase E | Contract test `pynvml` finto; consistency check |
| AMD ROCm SMI / AMDGPU hwmon / ADL | DOC | ROCm SMI µJ + ts 1 ns; hwmon potenza µW; ADL sensori Win | Provider AMD Fase E | Contract test `amdsmi` finto |
| PowerJoular (Ada, GPL-3) | SW | Cross-platform CPU/GPU; **riferimento comparativo** | Riferimento in `PROVIDERS_V2.md` | Confronto descrittivo `validation.py:85` |
| EcoLogits (GenAI Impact) | SW | Stima da datasheet (latenza/token, GPU, PUE, carbonio); non misura reale | `CloudEnergyEstimator` Fase G | Test sintetici; mai `measured` |
| SweetSpot / FLOPs-to-energy / MoE | RIC | Formule da paper = estimator versionati; no accuratezza senza replica | Modello analitico Fase G | Validazione propria; confronto TokenPowerBench |
| TokenPowerBench | SW | Riferimento prefill/decoding, GPU vs CPU | Riferimento in `CLOUD_ENERGY_V2.md` | Confronto metodologico |
| Solovyeva & Castor (2026) | RIC | Prefill vs decoding; decoding domina | Fase-split modello | Claim solo dal paper |
| Husom et al. (2024) MELODI | RIC | Scaphandre + nvidia-smi; buffer pre/post 0,5 s | Protocollo finestra | Replica claim se verificato |
| Ardito et al. (2019) G–H–D–A | RIC/STD | Ciclo G-H-D-A, ripetibilità, analisi statistica | Protocollo (Experiment) | Riferimento metodologico, non certificazione |
| ISO 50006 / 50015 / GUM | STD | EnPI/baseline, misura-verifica, incertezza | Baseline + incertezza (ADR-005) | Riferimento concettuale, non conformità |
| LM Evaluation Harness (EleutherAI) | SW | Benchmark standard SLM/LLM | `llm_evaluation/` Fase F | Adapter + scoring indipendente |
| CodeCarbon / Scaphandre / pyJoules / EnergiBridge | SW | Confronto metodi/fallback; CodeCarbon è stima TDP | `validation.py` / `SOURCE_VALIDATION_V2.md` | Consistency check; `source_independence=unverified` |
| Kepler / E-Team | RIC/SW | CPU-time share = modello, non misura; E-Team isola (<3-4% errore) | `_attribute` `service.py:244` (proxy) | Ipotesi esplicitata |
| `ricerche/*` (corpus) | INT | Tassonomia sorgenti, confini, non-doppio-conteggio | ADD §2, §6 | Citare file:riga del corpus |

## Regole di attribuzione

- Le fonti DOC/RIC/SW sono citate per metodo e confine, non come equivalenti
  (`casualwatt_revisione_teorica.md:35,219`).
- Gli standard sono riferimenti metodologici, non certificazioni ottenute
  (`casualwatt_revisione_teorica.md:17,220`).
- Non si attribuiscono a una fonte formule o risultati che non supporta
  (ADD §6, ambito 6).