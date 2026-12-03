# ADR — Architecture Decision Records (CasualWatt v2)

Indice dei decision record. Stato: `Proposed` = non approvato; `Adopted in design`
= adottato nel disegno, non ancora implementato in produzione. Nessun ADR
afferma implementazione per ciò che è solo progettato.

| File | Decisione | Stato |
|---|---|---|
| `ADR-001-modular-monolith.md` | Modular monolith, non microservizi | Proposed |
| `ADR-002-ports-and-adapters.md` | Ports & Adapters esagonale | Adopted in design |
| `ADR-003-typed-estimands.md` | Risultati tipizzati estimand-first; boundary obbligatorio | Adopted in design |
| `ADR-004-observation-incremental-allocation-model.md` | Separazione observation/incremental/allocation/model | Adopted in design |
| `ADR-005-session-baseline-v2.md` | Baseline session-matched pre/post bounded-adaptive (v2) | Proposed protocol v2 |
| `ADR-006-baseline-legacy-v1.md` | `baseline_legacy_v1` mantenuto come profilo riproducibile | Adopted in design |
| `ADR-007-no-clamp-negative-energy.md` | Energia incrementale negativa preservata, mai clampata | Adopted in design |
| `ADR-008-capability-discovery.md` | Capability discovery e stati unavailable espliciti | Adopted in design |
| `ADR-009-append-only-journal.md` | Raw journal append-only; derived versionati | Adopted in design |
| `ADR-010-evaluation-independence.md` | Evaluation quality indipendente dall'energy engine | Adopted in design |
| `ADR-011-cloud-modelled-estimands.md` | Cloud/network = estimandi modellati con assunzioni esplicite | Adopted in design |
| `ADR-012-csv-as-exporter.md` | CSV P5 come exporter, non schema interno | Proposed |
| `ADR-013-safety-modes.md` | Safety modes; cleanup dei soli processi posseduti; observe default | Adopted in design |
| `ADR-014-precision-repeatability.md` | Ripetibilità precision-based con cap preregistrati | Proposed |
| `ADR-015-layered-validity.md` | Validità a livelli software/metrologico/scientifico | Adopted in design |
| `ADR-016-multiplatform-providers.md` | Provider multipiattaforma con capability matrix | Proposed |
| `ADR-017-cloud-modelled-separated.md` | Cloud/network `modelled` separati, mai sommati al locale | Adopted in design |
| `ADR-018-inference-backends-and-harness.md` | Backend di inferenza sostituibili + LM Evaluation Harness | Proposed |
| `ADR-019-evaluator-robustness.md` | Robustezza del valutatore come proprietà dello scorer | Adopted in design |
| `ADR-020-benchmark-vs-generalization.md` | Accuratezza benchmark vs generalizzazione | Adopted in design |

Riferimento: ADD v2 §9 (`.kilo/plans/1796242818581-casualwatt-architecture-design-v2.md`).