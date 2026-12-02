# -*- coding: utf-8 -*-
"""
benchmark_unified.py — Motore di benchmark CasualWatt (sezione 7).

``run_unified_benchmark`` orchestra, nell'ordine della specifica:
1. sessione CasualWatt (SESSION.start);
2. PID Ollama;
3. calibrazione idle;
4. CasualWattLocalEnergyProfiler;
5. NetworkEnergyTracker;
6. CloudEnergyEstimator;
7. CarbonIntensityProvider;
8. esecuzione SOLO modelli locali selezionati;
9. esecuzione SOLO modelli cloud selezionati;
10. valutazione accuratezza/ECE/EPCL (evaluator);
11. export CSV un record per richiesta + run metadata.

Thread-safe rispetto alla GUI: callback ``on_log/on_progress/on_record``,
cancellazione via ``stop_event``. Nessuna eccezione esce verso l'alto: gli
errori finiscono in log e nel campo ``notes`` dei record.
"""
from __future__ import annotations

import math
import os
import platform
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

import requests

import config
from casualwatt_csv_export import export_results_csv, write_run_metadata
import llm_judge as _lj  # LAST_WINDOWS: finestre reali del sotto-processo giudice
from cloud_estimator import CloudEnergyEstimator, get_cloud_models
from energy.carbon_intensity import get_carbon_intensity
from energy.energy_session import MEASURED_METHODS, SESSION
from energy.local_energy import CasualWattLocalEnergyProfiler, LocalEnergyResult
from energy.network_energy import NetworkEnergyTracker
from energy.worker_tree import worker_cpu_delta
from evaluator import evaluate_response
from evaluation_runner import summarize_records, summarize_unified_records

APP_VERSION = "1.0.0"


def _judge_via_energy_session(question: str, answer: str, model: Optional[str]):
    """Wrapper del LLM judge che traccia le finestre temporali per lo scorporo energetico.

    Delega a ``llm_judge.call_llm_judge``; le finestre temporali del giudice
    vengono registrate in ``_lj.LAST_WINDOWS`` dal modulo llm_judge stesso,
    permettendo al profiler di scorporare l'energia del giudice dal modello
    valutato (B2: integrazione sulla sottofinestra giudice, niente floor).
    """
    return _lj.call_llm_judge(question, answer, model)


# ---------------------------------------------------------------------------
# Lettura modelli Ollama (sezione 5)
# ---------------------------------------------------------------------------
def get_ollama_models(timeout_s: float = 8.0):
    """GET /api/tags -> (lista_modelli, errore). Mai solleva eccezioni.

    Se il connection-test fallisce su 127.0.0.1 ma OLLAMA_HOST puntava a
    0.0.0.0/::, riprova anche su localhost (equivalente locale).
    Ritorna ([], "") se Ollama risponde ma non ha modelli; ([], msg) in caso
    di errore di rete/endpoint (il messaggio viene mostrato nella GUI).
    """
    candidates = [config.OLLAMA_TAGS_ENDPOINT]
    if "127.0.0.1" in config.OLLAMA_TAGS_ENDPOINT:
        candidates.append(config.OLLAMA_TAGS_ENDPOINT.replace("127.0.0.1", "localhost"))
    last_err = ""
    for url in candidates:
        try:
            r = requests.get(url, timeout=timeout_s)
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code} su {url}"
                continue
            data = r.json()
            out = []
            for m in data.get("models", []) or []:
                out.append(
                    {
                        "name": m.get("name", ""),
                        "size": int(m.get("size", 0) or 0),
                        "modified_at": m.get("modified_at", ""),
                    }
                )
            out.sort(key=lambda d: d["name"])
            return out, ""
        except requests.exceptions.ConnectionError:
            last_err = f"connessione rifiutata su {url} (Ollama e' in esecuzione?)"
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc} su {url}"
    return [], last_err


# ---------------------------------------------------------------------------
# Richieste (sezioni 8 e 9)
# ---------------------------------------------------------------------------
def _estimate_tokens(prompt_text: str, response_text: str):
    """Stima token con tiktoken se installato; altrimenti euristica len//4
    (dichiarata nelle note del record)."""
    try:
        import tiktoken

        enc = tiktoken.get_encoding("cl100k_base")
        return (
            max(len(enc.encode(prompt_text)), 1),
            max(len(enc.encode(response_text)), 0),
        )
    except Exception:
        return (
            max(len(prompt_text) // 4, 1),
            max(len(response_text) // 4, 0),
        )


def _ollama_payload(model: str, prompt: str, temperature: float,
                    num_predict: int) -> Dict:
    """Payload /api/generate con lo stato del motore reso esplicito.

    `keep_alive` e' l'unica chiave che decide se i pesi restano caricati fra
    una richiesta e la successiva. Viene aggiunta SOLAMENTE se
    config.OLLAMA_KEEP_ALIVE e' valorizzato: con la variabile d'ambiente assente
    il payload e' identico a quello storico, quindi i run passati restano
    riproducibili e il confronto fra percorsi non cambia natura (regola
    'attuale finche' provato'). Se e' valorizzato, il valore finisce anche nella
    risposta (`keep_alive_sent`) e nel CSV di run, perche' due run con
    keep_alive diverso non misurano la stessa cosa.
    """
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": num_predict},
    }
    keep_alive = getattr(config, "OLLAMA_KEEP_ALIVE", "")
    if keep_alive:
        payload["keep_alive"] = keep_alive
    return payload


def _keep_alive_sent(payload: Dict):
    """Cosa ha realmente ricevuto il motore: il valore, o il default Ollama.

    Il test e' `is None`, non la falsita' del valore: ``keep_alive=0`` viene
    inviato e significa 'scarica i pesi appena finita la richiesta'. Con
    ``or`` sarebbe etichettato "non inviato", che e' l'opposto del fatto.
    """
    sent = payload.get("keep_alive")
    return "non inviato (default Ollama)" if sent is None else sent


def query_ollama(model: str, prompt: str, temperature: float, timeout_s: float,
                 num_predict: int = 160):
    """POST /api/generate (stream:false) + profilo energetico della finestra.

    response_data: {text, prompt_tokens, completion_tokens, duration_s}
    local_result : LocalEnergyResult profilato causalmente sulla finestra.
    NB: qui NON c'e' scorporo judge — usato dai percorsi senza LLM Judge
    (cloud, legacy). Il percorso locale del benchmark usa _ollama_infer_only
    + profile_window(escludendo la sottofinestra del giudice).
    """
    payload = _ollama_payload(model, prompt, temperature, num_predict)
    profiler = CasualWattLocalEnergyProfiler()

    t0 = time.monotonic()
    wall_start = time.time()
    resp = requests.post(config.OLLAMA_GENERATE_ENDPOINT, json=payload, timeout=timeout_s)
    resp.raise_for_status()
    data = resp.json()
    t1 = time.monotonic()

    text = data.get("response", "") or ""
    p_tok = int(data.get("prompt_eval_count") or data.get("prompt_count") or 0)
    c_tok = int(data.get("eval_count") or 0)
    tokens_estimated = False
    if p_tok == 0 or c_tok == 0:
        tokens_estimated = True
        est_p, est_c = _estimate_tokens(prompt, text)
        if p_tok == 0:
            p_tok = est_p
        if c_tok == 0:
            c_tok = est_c
    resp_data = {
        "text": text,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "duration_s": round(t1 - t0, 6),
        "token_provenance": "native",
    }
    # prefill/decoding se Ollama li espone (campi nativi dell'API, in ns)
    resp_data["prefill_duration_s"] = float(data.get("prompt_eval_duration") or 0) / 1e9
    resp_data["decoding_duration_s"] = float(data.get("eval_duration") or 0) / 1e9
    resp_data["raw_created_at"] = data.get("created_at", "")
    resp_data["tool_calls"] = 0
    resp_data["keep_alive_sent"] = _keep_alive_sent(payload)
    if tokens_estimated:
        resp_data["token_provenance"] = "estimated"
        resp_data["_tokens_note"] = "input/output token stimati (tiktoken/euristica len//4)"

    local = profiler.profile_window(t0, t1)
    resp_data["_t0"] = t0
    resp_data["_t1"] = t1
    resp_data["_wall_start"] = wall_start
    return resp_data, local


def _ollama_infer_only(model: str, prompt: str, temperature: float,
                       timeout_s: float, num_predict: int = 160):
    """Inferenza Ollama SENZA profiling: ritorna (resp_data, None).

    Il profilo viene preso DOPO la valutazione, scorporando la sottofinestra
    del LLM Judge (benchmark_unified, percorso locale).
    """
    payload = _ollama_payload(model, prompt, temperature, num_predict)
    t0 = time.monotonic()
    wall_start = time.time()
    resp = requests.post(config.OLLAMA_GENERATE_ENDPOINT, json=payload, timeout=timeout_s)
    resp.raise_for_status()
    data = resp.json()
    t1 = time.monotonic()

    text = data.get("response", "") or ""
    p_tok = int(data.get("prompt_eval_count") or data.get("prompt_count") or 0)
    c_tok = int(data.get("eval_count") or 0)
    resp_data = {
        "text": text,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "duration_s": round(t1 - t0, 6),
        "token_provenance": "native" if p_tok > 0 and c_tok > 0 else "missing",
    }
    if p_tok == 0 or c_tok == 0:
        est_p, est_c = _estimate_tokens(prompt, text)
        if p_tok == 0:
            resp_data["prompt_tokens"] = est_p
        if c_tok == 0:
            resp_data["completion_tokens"] = est_c
        resp_data["_tokens_note"] = "input/output token stimati (tiktoken/euristica len//4)"
        resp_data["token_provenance"] = "estimated"
    resp_data["prefill_duration_s"] = float(data.get("prompt_eval_duration") or 0) / 1e9
    resp_data["decoding_duration_s"] = float(data.get("eval_duration") or 0) / 1e9
    resp_data["raw_created_at"] = data.get("created_at", "")
    resp_data["tool_calls"] = 0
    resp_data["keep_alive_sent"] = _keep_alive_sent(payload)
    # finestre della SOLA inferenza (judge escluso dal profiling successivo)
    resp_data["_t0"] = t0
    resp_data["_t1"] = t1
    resp_data["_wall_start"] = wall_start
    return resp_data, None


def query_cloud(provider_cfg: Dict, model: str, prompt: str, temperature: float,
                timeout_s: float, max_tokens: int = 160,
                estimator: Optional[CloudEnergyEstimator] = None,
                attempt: Optional[Dict] = None):
    """POST chat/completions OpenAI-compatible.

    Ritorna (response_data, cloud_result, network_result) come da sezione 9.

    ``estimator`` e' l'istanza del runner, cosi' la cache delle stime resta viva
    per tutta la sessione: creandone una nuova a ogni richiesta la cache partiva
    sempre vuota, e lo stesso motore ricalcolava dallo stesso ingresso. Se non
    arriva (chiamate di prova), se ne crea una locale.
    """
    # Stato per tentativo: se una fase successiva fallisce, non si perdono le
    # componenti gia' ottenute. Non e' una stima delle componenti mancanti.
    attempt = attempt if attempt is not None else {}
    net = NetworkEnergyTracker()
    if estimator is None:
        estimator = CloudEnergyEstimator()

    def _do_request():
        import json as _json

        native = (provider_cfg.get("style") == "anthropic_native"
                  or provider_cfg.get("id") == "anthropic")
        if native:
            # Anthropic Messages API nativa: x-api-key + anthropic-version,
            # max_tokens OBBLIGATORIO, risposta con content[0].text e usage.
            body = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        else:
            body = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            }
        json_body = _json.dumps(body).encode("utf-8")
        t0 = time.monotonic()
        if native:
            headers = {
                "x-api-key": provider_cfg["api_key"],
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
        else:
            headers = {
                "Authorization": f"Bearer {provider_cfg['api_key']}",
                "Content-Type": "application/json",
            }
        r = requests.post(
            provider_cfg["chat_endpoint"],
            headers=headers,
            data=json_body,
            timeout=timeout_s,
        )
        r.raise_for_status()
        j = r.json()
        t1 = time.monotonic()
        if native:
            blocks = j.get("content") or []
            text = "".join(str(b.get("text", "")) for b in blocks
                           if isinstance(b, dict))
            usage = j.get("usage") or {}
            ptok = int(usage.get("input_tokens") or 0)
            ctok = int(usage.get("output_tokens") or 0)
            tool_calls = any(isinstance(b, dict) and b.get("type") == "tool_use"
                             for b in blocks)
        else:
            choice = (j.get("choices") or [{}])[0]
            msg = choice.get("message", {}) or {}
            usage = j.get("usage") or {}
            text = (msg.get("content") or "").strip()
            ptok = int(usage.get("prompt_tokens") or 0)
            ctok = int(usage.get("completion_tokens") or 0)
            tool_calls = bool(msg.get("tool_calls"))
        rd = {
            "text": text,
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
            "duration_s": round(t1 - t0, 6),
            "token_provenance": (
                "native" if ptok > 0 and ctok > 0 else "missing"
            ),
            "_t0": t0,
            "_t1": t1,
            "_req_bytes": len(json_body),
            "_resp_bytes": len(r.content),
            "tool_calls": tool_calls,
        }
        attempt["resp_data"] = rd
        return rd

    resp_data, network_result = net.measure(_do_request)
    attempt.update(resp_data=resp_data, network_result=network_result)

    # energia locale del CLIENT durante la chiamata cloud (CPU/GPU host utente)
    profiler = CasualWattLocalEnergyProfiler()
    client_local = profiler.profile_window(resp_data["_t0"], resp_data["_t1"])
    attempt["client_local"] = client_local

    cloud_est = estimator.estimate(
        provider=provider_cfg["id"],
        model_name=model,
        prompt_tokens=resp_data["prompt_tokens"],
        completion_tokens=resp_data["completion_tokens"],
        duration_s=resp_data["duration_s"],
    )

    attempt["estimation"] = cloud_est
    resp_data["cloud_energy_j"] = cloud_est.energy_j if (cloud_est and cloud_est.energy_j is not None) else None
    resp_data["network_energy_j"] = network_result.energy_j
    resp_data["network_upload_bytes"] = network_result.upload_bytes
    resp_data["network_download_bytes"] = network_result.download_bytes

    cloud_result = {
        "estimation": cloud_est,
        "client_local": client_local,
        "provider": provider_cfg["id"],
        "model": model,
        "input_tokens": resp_data["prompt_tokens"],
        "output_tokens": resp_data["completion_tokens"],
    }
    return resp_data, cloud_result, network_result


# ---------------------------------------------------------------------------
# Costruzione record (sezione 11 + regole 12)
# ---------------------------------------------------------------------------
def _na_or(v):
    """None -> 'N/A' esplicito nel CSV (valutazione saltata per riga)."""
    return "N/A" if v is None else v


def _cloud_estimate_fields(est) -> Dict:
    """Colonne della stima cloud: valore, banda e COME il numero e' stato prodotto.

    Le sei colonne diagnostiche sono il delta P5 della spec C5 (§4, 26-10-2026):
    senza di esse la riga porta una latenza misurata che potrebbe non aver
    influito sull'energia e un PUE che nessuno ha scritto. Un campo assente e'
    "N/A"; `cloud_input_tokens_included` invece e' un fatto del motore -- False
    per EcoLogits, che accetta solo token di output, True per l'analitico C5 --
    e resta False anche quando la stima non riesce, perche' il motore tentato e'
    comunque EcoLogits.
    """
    binding = getattr(est, "latency_binding", "") or ""
    return {
        "cloud_energy_min_j": _na_or(getattr(est, "energy_min_j", None)),
        "cloud_energy_max_j": _na_or(getattr(est, "energy_max_j", None)),
        "cloud_input_tokens_included": False,
        "cloud_pue_applied": _na_or(getattr(est, "pue_applied", None)),
        "cloud_pue_source": getattr(est, "pue_source", "") or "",
        "cloud_latency_used_s": _na_or(getattr(est, "latency_used_s", None)),
        "cloud_latency_threshold_s": _na_or(
            getattr(est, "latency_threshold_s", None)),
        # True = ha vincolato la soglia del server (latenza misurata troncata:
        # rete e coda fuori dal numero). Vuoto = termine non determinabile.
        "cloud_latency_binding": (binding == "gpu_latency") if binding else "",
    }


def _resolve_eval_mode(prompt: Dict, explicit: Optional[str] = None) -> str:
    """Sceglie il regime di valutazione in base ai dati RICEVUTI dal test.

    - ground_truth presente nel dataset esterno   -> 'auto' (GT semantica);
    - item marcato causale (flag/id/contenuto)    -> 'heuristic_keyword_fallback'
      (euristica keyword cause/effect, NON una ground-truth accuracy);
    - altrimenti                                  -> 'skip' (solo energia).
    L'override esplicito ('auto'|'causal'|'skip') ha sempre priorita'; il
    valore storico 'causal' e' accettato come alias del fallback euristico.
    """
    if explicit:
        e = explicit.strip().lower()
        return "heuristic_keyword_fallback" if e == "causal" else e
    if prompt.get("ground_truth"):
        return "auto"
    pid = str(prompt.get("id", "")).lower()
    txt = str(prompt.get("text", "")).lower()
    if prompt.get("causal") or "causal" in pid or ("cause" in txt and "effect" in txt):
        return "heuristic_keyword_fallback"
    return "skip"


def _estimate_judge_energy(t_start: float, t_end: float) -> Optional[float]:
    """Energia REALE della finestra del LLM Judge (B2: niente floor arbitrari).

    Integra la potenza CPU (o legge il contatore Energy cumulato, a seconda
    del backend attivo) ESATTAMENTE sulla sottofinestra [t_start, t_end] del
    giudice e ne sottrae la baseline P_idle * dt con lo stesso metodo del
    profiler. Nessuna stima inventata: se la misurazione locale non puo'
    esprimere la lettura, ritorna None (il runner scrive N/A nel CSV).
    """
    try:
        dur = max(float(t_end) - float(t_start), 0.0)
        if dur <= 0:
            return 0.0
        m = SESSION.source_method
        if m not in MEASURED_METHODS:
            # La lista dei metodi che possono produrre un numero vive in
            # energy_session (MEASURED_METHODS), non qui: questa riga ne aveva
            # una copia locale ferma al 22/10 e il backend RAPL, aggiunto dopo,
            # sarebbe stato scartato come se non misurasse nulla.
            return None
        e_raw = SESSION.package_energy_exact_between(t_start, t_end)
        if e_raw is None:
            return None
        p_idle = float(SESSION.idle_power_w or 0.0)
        return round(max(e_raw - p_idle * dur, 0.0), 6)
    except Exception:
        return None


def _basic_record(run_id, session_id, model_name, model_label, provider, mode,
                  ollama_pid, prompt, evalres) -> Dict:
    ci = get_carbon_intensity()
    gt = prompt.get("ground_truth") if isinstance(prompt, dict) else None
    rec = {
        "run_id": run_id,
        "session_id": session_id,
        "timestamp_start": "",
        "timestamp_end": "",
        "model_name": model_name,
        "model_label": model_label,
        "provider": provider,
        "mode": mode,
        "ollama_pid": ollama_pid if ollama_pid is not None else "",
        "prompt_id": prompt["id"],
        # Identita' dichiarata dalla sorgente, mai derivata dall'indice di riga.
        # Il writer la conserva nelle notes senza modificare lo schema P5.
        "task_id": prompt.get("task_id"),
        "prompt": prompt["text"],
        # tracciabilita' sorgente test (Modalita' di Input Universale)
        "test_source": prompt.get("source", "unknown"),
        "ground_truth": gt if gt not in (None, "") else "N/A",
        "eval_mode": getattr(evalres, "eval_mode", "skipped"),
        # provenienza/declinazione metrica: embedding semantico vs fallback lessicale
        "eval_method": getattr(evalres, "eval_method", ""),
        "semantic_similarity": _na_or(getattr(evalres, "semantic_similarity", None)),
        "lexical_similarity": _na_or(getattr(evalres, "lexical_similarity", None)),
        "semantic_threshold": getattr(evalres, "semantic_threshold", ""),
        # testo esatto generato dal modello (verifica manuale errori/allucinazioni)
        "model_response": "",
        "is_correct": _na_or(evalres.is_correct),
        # motivo canonico dell'N/A (gate di calibrazione, §6): non e' una colonna
        # CSV (schema P5 congelato), vive nel record e nel blocco CW_SCORING_V1.
        "verdict_none_reason": getattr(evalres, "none_reason", ""),
        "causal_accuracy": _na_or(evalres.causal_accuracy),
        "explanation_quality": _na_or(evalres.explanation_quality),
        "cosine_similarity": _na_or(evalres.cosine_sim),
        "n_correct_links": _na_or(evalres.n_correct_links),
        "acc_comp": _na_or(evalres.acc_comp),
        # --- tracciabilita' triple causali / F1 (regime A) ---
        "triples_gt": _na_or(getattr(evalres, "triples_gt", None)),
        "triples_response": _na_or(getattr(evalres, "triples_response", None)),
        "triples_matched": _na_or(getattr(evalres, "triples_matched", None)),
        "f1_precision": _na_or(getattr(evalres, "f1_precision", None)),
        "f1_recall": _na_or(getattr(evalres, "f1_recall", None)),
        "acc_links_basis": getattr(evalres, "acc_links_basis", ""),
        # --- LLM Judge (regime B e arricchimento regime A) ---
        "judge_model": getattr(evalres, "judge_model", ""),
        "evaluated_model": getattr(evalres, "evaluated_model", ""),
        "judge_equals_evaluated": _na_or(getattr(evalres, "judge_equals_evaluated", None)),
        "judge_source": getattr(evalres, "judge_source", ""),
        "tool_calls": 1 if evalres.is_tool else 0,
        "pyagrum_calls": 0,
        "llm_calls": 1,
        "retry_count": 0,
        # Zero solo per confine locale (12.1), mai per richiesta cloud incompleta.
        "network_energy_j": 0.0 if mode == "local" else None,
        "cloud_energy_j": 0.0 if mode == "local" else None,
        "network_upload_bytes": 0,
        "network_download_bytes": 0,
        "network_total_bytes": 0,
        "network_energy_coefficient_j_per_bit": config.NETWORK_ENERGY_COEFFICIENT_J_PER_BIT,
        "network_measurement_boundary": "not-applicable (local mode)" if mode == "local" else "",
        # Cloud, riga locale: il valore e' zero PER CONFINE (regola 12.1, D4),
        # quindi metodo e confine si dichiarano. Senza, quello zero non si
        # distingue da una stima fallita (difetto F9): "not-applicable" non e' un
        # nome di metodo, e' l'affermazione che nessun percorso e' stato
        # invocato. I campi della stima restano invece VUOTI, non "N/A": nessun
        # motore cloud e' stato interrogato, quindi non c'e' ne' una banda ne' una
        # latenza da descrivere. Sulla riga cloud li scrive _cloud_estimate_fields.
        "cloud_energy_method": "not-applicable" if mode == "local" else "",
        "cloud_estimation_boundary": "not-applicable (local mode)" if mode == "local" else "",
        "cloud_energy_min_j": "", "cloud_energy_max_j": "",
        "cloud_input_tokens_included": "", "cloud_pue_applied": "",
        "cloud_pue_source": "", "cloud_latency_used_s": "",
        "cloud_latency_threshold_s": "", "cloud_latency_binding": "",
        # carbonio: zona/fonte sempre dichiarate
        "local_carbon_intensity_gco2eq_kwh": ci.gco2eq_per_kwh,
        "local_carbon_intensity_zone": ci.zone,
        "local_carbon_intensity_source": ci.source,
        "local_carbon_intensity_timestamp": datetime.fromtimestamp(
            ci.timestamp, tz=timezone.utc
        ).isoformat(timespec="seconds"),
        "local_emissions_method": "local_energy_kwh x grid carbon intensity (scope-2)",
        "cloud_carbon_intensity_gco2eq_kwh": "",
        "cloud_carbon_intensity_zone": "",
        "cloud_carbon_intensity_source": "",
        "cloud_carbon_intensity_timestamp": "",
        # PUNTO TESI (23/10): il template non scrive NOMI di metodo cloud che
        # descrivano un percorso mai invocato. Il dataset pubblicato 19/10 porta
        # "ecologits gwp (...)" in 9/9 righe locali (benchmark_unified.py:1274-1276
        # fa SKIP senza chiave). L'unica eccezione e' il token "not-applicable"
        # della riga locale, che dichiara l'assenza di un metodo e non un metodo:
        # lo zero di quella riga e' il confine (D4), non una stima. La riga che
        # produce davvero la stima scrive il metodo nel blocco cloud, insieme al
        # valore.
        "cloud_emissions_method": "",
        "energibridge_csv": "",
        # D14: la riga nasce su un canale INTERNO; il merge del risultato
        # locale lo riscrive dal profiler. Una riga che non arriva a misurare
        # resta False, che e' corretto: nessun contatore esterno l'ha prodotta.
        "external_counter": False,
        "notes": [],
    }
    return rec


def _finite_energy(value) -> Optional[float]:
    """Solo numeri finiti, conservando il segno: assenza e NaN non sono zero."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _attributed_local_energy(local) -> Optional[float]:
    """Quota attribuita CPU+GPU, oppure ``None`` quando l'attribuzione non c'e'.

    ``None`` qui non e' un degrado: e' l'assenza di una stima, e
    ``_finalize_energy_fields`` la scrive ``"N/A"`` con la nota che nomina la
    componente mancante. La regola sta nel docstring di quella funzione: uno
    zero e' un costo **misurato** nullo, ``None`` e' non averlo stimato, e
    confonderli abbassa `end_to_end_energy_j`, `energy_per_output_token_j` e
    gli indici di efficienza come se la richiesta non fosse costata nulla.

    Il caso che questa funzione non copre fino ad oggi: `ollama_active_energy_j`
    e `gpu_energy_attributed_j` sono `float` con default ``0.0``, e
    `energy/local_energy.py` li azzera **per convenzione** quando un gate di
    validita' e' spento (`active_valid` per l'energia attiva,
    `cpu_time_share_valid` per la quota). Una riga con `active` negativa, o con
    il denominatore `d_busy` nullo, pubblicava quindi ``local_energy_j = 0.0`` e
    ``end_to_end_energy_j = 0.0`` in modalita' locale: un numero che sembrava
    osservato e non lo era. Da qui la lettura dei due flag, che sono colonne del
    record e non attributi inventati.

    La GPU entra con il suo numero **solo** quando il percorso di attribuzione
    ha risposto (`gpu_available`); ``igpu-included-in-package`` e
    ``not-applicable`` sono zeri dichiarati dal confine di misura -- la stessa
    forma con cui rete e cloud valgono zero in locale, regola 12.1 -- e come
    quelli restano nella somma. Una GPU osservata con la CPU non attribuita non
    produce una somma parziale: e' meta' riga, e meta' riga non e' un
    end-to-end.
    """
    cpu = _finite_energy(getattr(local, "ollama_active_energy_j", None))
    gpu = _finite_energy(getattr(local, "gpu_energy_attributed_j", None))
    if cpu is None or gpu is None:
        return None
    if not (bool(getattr(local, "active_valid", False))
            and bool(getattr(local, "cpu_time_share_valid", False))):
        return None
    return _finite_energy(cpu + gpu)


def _append_note(rec: Dict, note: str) -> None:
    """Accoda note senza perdere quelle del profiler, valutatore o finalizzatore."""
    existing = rec.get("notes", "")
    if isinstance(existing, (list, tuple)):
        existing = "; ".join(str(part) for part in existing)
    rec["notes"] = f"{existing}; {note}" if existing else note


def _finalize_energy_fields(rec: Dict, local_j: Optional[float], network_j: Optional[float],
                            cloud_j: Optional[float], evalres) -> None:
    """Applica le regole 12.1/12.2 e i derivati; ECE/J resta deprecated/N/A.

    Con valutazione saltata/N/A (regime senza ground truth) i derivati di
    accuratezza restano 'N/A': mai sostituiti con 0 o valori fittizi.

    Le componenti energetiche sono `Optional[float]` per lo stesso motivo: una
    componente **non stimata** (es. stima cloud fallita, richiesta cloud mai
    partita) e' `None` e si scrive `"N/A"`, non `0.0`. Uno zero e' un costo
    misurato nullo; `None` e' l'assenza di una stima. Confonderli farebbe
    apparire la riga priva di costo energetico e abbasserebbe le medie di
    `end_to_end_energy_j`, di `energy_per_output_token_j` e degli indici di
    efficienza (ECE/EPCL) calcolati su di essa. Il `0.0` legittimo resta solo
    dove e' la definizione del confine di misura a dichiararlo (regola 12.1:
    rete e cloud sono zero *per boundary* nella modalita' locale), e arriva
    comunque come valore esplicito del chiamante, non come fallback dell'`or`.
    """
    local_j, network_j, cloud_j = map(_finite_energy, (local_j, network_j, cloud_j))
    rec["ece_per_joule"] = "N/A"
    _append_note(rec, "ece_per_joule=N/A: deprecated; acc_comp resta un indice "
                 "descrittivo indipendente, non un numeratore di efficienza energetica")
    components = (("local_energy_j", local_j),
                  ("network_energy_j", network_j),
                  ("cloud_energy_j", cloud_j))
    missing = [name for name, val in components if val is None]

    for name, val in components:
        rec[name] = round(val, 9) if val is not None else "N/A"

    if missing:
        # e2e non e' calcolabile: una somma parziale non e' un end-to-end
        rec["end_to_end_energy_j"] = "N/A"
        new_note = (
            "end_to_end_energy_j=N/A perche' la/e componente/i "
            f"{', '.join(missing)} assente/i o non finita/e; "
            "nessun 0.0 inventato (regola: zero dichiarato, mai fallback)"
        )
        existing = rec.get("notes", "")
        rec["notes"] = f"{existing}; {new_note}" if existing else new_note
    else:
        total = _finite_energy(local_j + network_j + cloud_j)
        rec["end_to_end_energy_j"] = round(total, 9) if total is not None else "N/A"
        if total is None:
            _append_note(rec, "end_to_end_energy_j=N/A: somma non finita")

    # e2e numerico disponibile? "N/A" e' una stringa e non entra nei derivati
    e2e = rec["end_to_end_energy_j"]
    e2e_j = e2e if isinstance(e2e, (int, float)) else None
    token_provenance = str(rec.get("token_provenance") or "")
    estimated_tokens = token_provenance == "estimated"
    if estimated_tokens:
        rec["energy_per_output_token_j"] = ""
        rec["energy_per_total_token_j"] = ""
        rec["tokens_per_joule"] = ""
        rec["kwh_per_million_tokens"] = ""
        note = (
            "metriche per token non calcolate: token_provenance=estimated; "
            "il conteggio stimato resta solo diagnostico"
        )
        existing = rec.get("notes", "")
        rec["notes"] = f"{existing}; {note}" if existing else note
    else:
        try:
            out_tok = int(rec.get("output_tokens") or 0)
        except (TypeError, ValueError, OverflowError):
            out_tok = 0
        if e2e_j is None:
            rec["energy_per_output_token_j"] = "N/A"
        else:
            rec["energy_per_output_token_j"] = round(e2e / out_tok, 9) if out_tok > 0 else ""

        # Metriche su TUTTI i token (input + output), emendazione P5 28-10-2026.
        # N/A se manca l'e2e, vuoto se manca il conteggio dei token.
        try:
            tot_tok = int(rec.get("total_tokens") or 0)
        except (TypeError, ValueError, OverflowError):
            tot_tok = 0
        if e2e_j is None:
            rec["energy_per_total_token_j"] = "N/A"
            rec["tokens_per_joule"] = "N/A"
            rec["kwh_per_million_tokens"] = "N/A"
        elif tot_tok > 0:
            rec["energy_per_total_token_j"] = round(e2e_j / tot_tok, 9)
            rec["tokens_per_joule"] = round(tot_tok / e2e_j, 9) if e2e_j > 0 else ""
            rec["kwh_per_million_tokens"] = round(e2e_j / (3.6 * tot_tok), 12)
        else:
            rec["energy_per_total_token_j"] = ""
            rec["tokens_per_joule"] = ""
            rec["kwh_per_million_tokens"] = ""

    n_correct = getattr(evalres, "n_correct_links", None)
    is_correct = getattr(evalres, "is_correct", None)
    basis = getattr(evalres, "acc_links_basis", "") or ""

    # --- C1: energy_per_correct_answer_j ed epcl_j_per_link SONO DUE METRICHE
    # DIVERSE (prima avevano la stessa formula):
    #   * energy_per_correct_answer_j = e2e / 1 se is_correct, altrimenti N/A
    #     (per riga; non dipende dai link causali);
    #   * epcl_j_per_link = e2e / n_correct_links calcolata SOLO per task con
    #     triple causali realmente strutturate (basis == 'f1_triples');
    #     altrove N/A con nota (un proxy semantico/lessicale o una struttura
    #     auto-consistente regime B NON sono causal link corretti).
    if is_correct is None:
        rec["energy_per_correct_answer_j"] = "N/A"
    elif is_correct:
        rec["energy_per_correct_answer_j"] = (
            round(e2e_j, 9) if e2e_j is not None else "N/A"
        )
    else:
        rec["energy_per_correct_answer_j"] = ""  # risposta errata: non definita
    # EPCL: Joule per causal link corretto (lower is better)
    if n_correct is None or e2e_j is None:
        rec["epcl_j_per_link"] = "N/A"
    elif basis != "f1_triples":
        rec["epcl_j_per_link"] = "N/A"
        # FIX: notes e' una stringa (non lista), quindi concatena invece di append
        new_note = (
            f"epcl_j_per_link=N/A: n_correct_links basato su '{basis}' "
            "(proxy/auto-consistenza), non su triple causali verificate contro GT"
        )
        existing = rec.get("notes", "")
        rec["notes"] = f"{existing}; {new_note}" if existing else new_note
    else:
        rec["epcl_j_per_link"] = round(e2e / n_correct, 9) if n_correct > 0 else ""
    # C1: nota che dichiara quale delle due metriche derivate e' valida
    new_note = (
        "metriche derivate: energy_per_correct_answer_j=e2e se is_correct "
        "altrimenti non definita: diagnostica per-riga, NON costo aggregato per "
        "risposta corretta; il costo aggregato usa energia disponibile di TUTTI "
        "i tentativi / TUTTE le corrette, con copertura dichiarata; "
        "epcl_j_per_link=e2e/n_correct_links solo con triple causali F1 vs GT valide"
    )
    existing = rec.get("notes", "")
    rec["notes"] = f"{existing}; {new_note}" if existing else new_note

    # --- C2: componenti di acc_comp sempre separate e dichiarate -----------
    comps = []
    if getattr(evalres, "acc_links", None) is not None:
        comps.append("acc_links")
    if getattr(evalres, "judge_score", None) is not None:
        comps.append("judge_score")
    if getattr(evalres, "cosine_sim", None) is not None:
        comps.append("cosine_similarity")
    rec["acc_comp_components"] = "|".join(comps) if comps else "none"
    try:
        import config as _cfg
        rec["acc_comp_weights"] = (
            f"A:{_cfg.ACC_COMP_WEIGHTS_GT}/B:{_cfg.ACC_COMP_WEIGHTS_NOGT}"
        )
    except Exception:
        rec["acc_comp_weights"] = ""

    rec["local_energy_kwh"] = (
        round(local_j / 3_600_000.0, 12) if local_j is not None else "N/A"
    )
    rec["cloud_energy_kwh"] = (
        round(cloud_j / 3_600_000.0, 12) if cloud_j is not None else "N/A"
    )
    try:
        ci_val = float(rec["local_carbon_intensity_gco2eq_kwh"])
    except (TypeError, ValueError):
        ci_val = 0.0
    rec["local_emissions_gco2eq"] = (
        round(rec["local_energy_kwh"] * ci_val, 9) if local_j is not None else "N/A"
    )


def _record_evaluation(rec: Dict, evalres) -> None:
    """Conserva subito il verdetto reale, anche se profilo/log/export falliscono."""
    aliases = {"cosine_similarity": "cosine_sim"}
    for key in ("eval_mode", "eval_method", "is_correct", "causal_accuracy",
                "explanation_quality", "cosine_similarity", "n_correct_links",
                "acc_comp", "answer_type", "extracted_answer", "semantic_similarity",
                "lexical_similarity", "semantic_threshold", "acc_links_basis",
                "triples_gt", "triples_response", "triples_matched", "f1_precision",
                "f1_recall", "judge_model", "evaluated_model", "judge_equals_evaluated",
                "judge_source"):
        rec[key] = _na_or(getattr(evalres, aliases.get(key, key), None))


def _record_attempt_profile(rec: Dict, local) -> None:
    """Salva misure e provenienza disponibili, senza inventare default numerici."""
    if local is None:
        return
    for key in ("package_energy_j", "package_energy_raw_j", "active_energy_j",
                "active_energy_raw_j", "active_valid", "baseline_energy_j", "idle_power_w",
                "ollama_active_energy_j", "gpu_energy_attributed_j",
                "gpu_energy_attributed_raw_j", "cpu_time_share", "cpu_time_share_raw",
                "energy_calculation_method", "package_window_source", "idle_provenance",
                "cpu_attribution_method", "gpu_attribution_method", "external_counter",
                "measurement_boundary", "raw_start", "raw_end", "raw_unit", "domain"):
        if hasattr(local, key):
            rec[key] = _na_or(getattr(local, key))
    for note in getattr(local, "notes", []) or []:
        _append_note(rec, note)


def _recover_local_attempt(rec: Dict, local, resp_data, attempt_start: float,
                           attempt_end: float, profiler, profile_attempted: bool = False):
    """Profilo gia' acquisito o finestra fallita, mai la durata del giudice.

    I bordi CPU diretti possono mancare: si usa il profiler esistente e se ne
    dichiara il limite, senza inventare un altro metodo di attribuzione.
    """
    if local is None and not profile_attempted:
        end = resp_data.get("_t1") if resp_data is not None else attempt_end
        if end is None or end <= attempt_start:
            _append_note(rec, "energia tentativo=N/A: finestra pre-judge non disponibile")
        else:
            try:
                local = profiler.profile_window(attempt_start, end)
                rec.setdefault("duration_s", round(end - attempt_start, 6))
                _append_note(rec, "profilo del tentativo incompleto fino al termine inferenza "
                             "o all'errore; judge escluso, bordi CPU diretti non disponibili; "
                             "quota attribuita e perimetro restano quelli del profiler")
            except Exception as profile_exc:
                _append_note(rec, "energia tentativo=N/A: profiling fallito: "
                             f"{type(profile_exc).__name__}: {profile_exc}")
    if local is None:
        _append_note(rec, "energia tentativo=N/A: nessun profilo disponibile, nessuno zero inventato")
    _record_attempt_profile(rec, local)
    return _attributed_local_energy(local)


def _failed_cloud_components(rec: Dict, attempt: Dict):
    """Solo componenti ottenute in QUESTO tentativo, anche prima di un'eccezione."""
    local = attempt.get("client_local")
    net = attempt.get("network_result")
    est = attempt.get("estimation")
    _record_attempt_profile(rec, local)
    if net is not None:
        rec["network_measurement_boundary"] = net.measurement_boundary
        for note in net.notes:
            _append_note(rec, note)
    if est is not None:
        rec["cloud_energy_method"] = est.method
        rec["cloud_estimation_boundary"] = (
            "ecologits server-side estimate; hw-profile: " + est.hw_profile
            + "; zone: " + est.country_code)
        rec.update(_cloud_estimate_fields(est))
        for note in est.notes:
            _append_note(rec, note)
    _append_note(rec, "tentativo cloud incompleto: non si assume richiesta mai partita; "
                 "solo componenti acquisite, altre N/A; client=quota attribuita, "
                 "rete/cloud nei soli perimetri registrati, non consumo intero del sistema")
    return (_attributed_local_energy(local), getattr(net, "energy_j", None),
            getattr(est, "energy_j", None))


def _finalize_failed_attempt(rec: Dict, exc: Exception, evalres,
                             local_j, network_j, cloud_j) -> None:
    """Errore esplicito senza cancellare is_correct gia' determinato o l'energia."""
    rec["request_error"] = f"{type(exc).__name__}: {exc}"
    _append_note(rec, f"ERRORE richiesta {rec.get('mode', '')}: {rec['request_error']}")
    _record_evaluation(rec, evalres)
    _finalize_energy_fields(rec, local_j, network_j, cloud_j, evalres)


# ---------------------------------------------------------------------------
# Runner principale
# ---------------------------------------------------------------------------
def run_unified_benchmark(
    local_models: Optional[List[str]] = None,
    cloud_selection: Optional[List[Dict]] = None,  # [{provider, model}]
    num_prompts: int = config.DEFAULT_NUM_PROMPTS,
    temperature: float = config.DEFAULT_TEMPERATURE,
    timeout_s: float = config.DEFAULT_TIMEOUT_S,
    on_log: Optional[Callable[[str], None]] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
    stop_event: Optional[threading.Event] = None,
    run_id: Optional[str] = None,
    session_id: Optional[str] = None,
    skip_idle_calibration: bool = False,
    calibration_mode: str = "standard",
    # --- Modalita' di Input Universale (sorgente dei test) -----------------
    test_mode: str = "default",        # 'csv'|'json'|'excel'|'parquet'|'yaml'|'hf'|'manual'|'default'
    csv_path: Optional[str] = None,    # dataset esterno (es. output MUDILab)
    manual_text: Optional[str] = None, # prompt digitati a mano, uno per riga
    eval_mode_override: Optional[str] = None,  # 'auto'|'causal'|'skip' (opz.)
    file_path: Optional[str] = None,   # percorso per json/excel/parquet/yaml
    hf_dataset: Optional[str] = None,  # nome dataset Hugging Face
    hf_split: str = "test",
    hf_config: Optional[str] = None,
    hf_column_map: Optional[Dict] = None,
) -> Dict:
    """Esegue il benchmark completo. Ritorna un summary dict. Mai solleva."""
    local_models = list(local_models or [])
    cloud_selection = list(cloud_selection or [])
    log = on_log or (lambda m: None)
    progress = on_progress or (lambda i, n: None)
    stop_event = stop_event or threading.Event()

    run_id = run_id or datetime.now().strftime("R%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    session_id = session_id or uuid.uuid4().hex[:12]
    started_wall = datetime.now(timezone.utc)

    # ---- AVVISO IMPORTANTE: isolamento sistema ------------------------------
    log("=" * 70)
    log("AVVISO: BENCHMARK ENERGETICO IN CORSO")
    log("=" * 70)
    log(
        "Per garantire misure accurate, NON utilizzare il PC durante il benchmark.\n"
        "Evitare di:\n"
        "  • Aprire applicazioni (browser, editor, file explorer)\n"
        "  • Spostare finestre o ridimensionare finestre\n"
        "  • Copiare file o scaricare contenuti\n"
        "  • Eseguire altri programmi in background\n"
        "  • Modificare impostazioni di sistema\n"
        "\n"
        "Il benchmark misura il consumo energetico reale del package CPU.\n"
        "Qualsiasi attività aggiuntiva altera le misure e invalida i risultati.\n"
    )
    log("=" * 70)

    summary = {
        "run_id": run_id,
        "session_id": session_id,
        "records": 0,
        "errors": 0,
        "cancelled": False,
        "csv_path": str(config.CSV_RESULTS_PATH),
        "calibration_mode": calibration_mode,
    }
    if calibration_mode not in config.IDLE_CALIBRATION_MODES:
        summary["errors"] = 1
        summary["error"] = f"modalita' di calibrazione non valida: {calibration_mode!r}"
        log(summary["error"])
        return summary

    # ---- sorgente dei test: ricevuta dALL'ESTERNO, mai hardcodata ---------
    try:
        from test_source import load_test_source

        prompts_all, src_err = load_test_source(
            mode=test_mode,
            csv_path=csv_path,
            manual_text=manual_text,
            fallback_config=True,
            file_path=file_path,
            hf_dataset=hf_dataset,
            hf_split=hf_split,
            hf_config=hf_config,
            hf_column_map=hf_column_map,
        )
    except Exception as exc:
        prompts_all, src_err = [], f"modulo test_source non disponibile: {exc}"
    if not prompts_all:
        msg = f"Sorgente test vuota o non valida ({src_err}); uso dataset config"
        log(msg)
        try:
            prompts_all = [
                {"id": p.get("id", f"cfg-{i+1:03d}"), "text": p["text"],
                 "ground_truth": p.get("ground_truth"), "task_id": p.get("task_id"),
                 "source": "config"}
                for i, p in enumerate(config.load_prompts())
            ]
        except Exception:
            prompts_all = []
    prompts = prompts_all[: max(int(num_prompts), 1)]
    src_kinds = sorted({p.get("source", "?") for p in prompts})
    n_gt = sum(1 for p in prompts if p.get("ground_truth"))
    log(
        f"Sorgente test: {test_mode} ({', '.join(src_kinds)}) — "
        f"{len(prompts)} prompt selezionati su {len(prompts_all)} disponibili; "
        f"ground_truth presente per {n_gt} prompt"
        + (" (valutazione accuratezza -> N/A dove assente)" if n_gt < len(prompts) else "")
    )
    total_tasks = len(prompts) * (len(local_models) + len(cloud_selection))
    # La durata dipende dai task caricati: prima del loader total_tasks non esiste.
    calibration_estimate_s = config.idle_calibration_estimate_s(
        calibration_mode, config.IDLE_CALIBRATION_WINDOW_S)
    log(
        f"Durata indicativa: calibrazione CPU ~{calibration_estimate_s:.0f} s "
        f"+ circa {int(total_tasks * 15)} s per {total_tasks} query; "
        "settling e l'eventuale baseline GPU esclusi"
    )
    done = 0
    records: List[Dict] = []

    # ---- 1. sessione -------------------------------------------------------
    was_running = SESSION.running
    if not was_running:
        SESSION.start()
        time.sleep(SESSION.interval_s * 2)

    # ---- 2. Albero worker del motore ---------------------------------------
    # Il log dichiara le IDENTITA' usate (pid + create_time + nome), non solo
    # un PID: senza create_time un PID riusato e' indistinguibile dal worker
    # che ha lasciato il posto.
    worker_tree = SESSION.find_worker_tree()
    primary_pid = worker_tree[0].pid if worker_tree else None
    if worker_tree:
        log("Albero worker del motore: " + ", ".join(
            f"{w.pid}:{w.name}@{w.create_time:.0f}" for w in worker_tree))
    else:
        log("Albero worker del motore: NESSUNO (ollama offline?)")
    stray = SESSION.find_stray_runner_procs(worker_tree)
    if stray:
        log("AVVISO: runner del modello FUORI dall'albero misurato (non "
            "attribuito): " + ", ".join(
                f"{w.pid}:{w.name}@{w.create_time:.0f}" for w in stray))

    # ---- 2b. risoluzione osservata dei cpu_times ---------------------------
    # Il tick del kernel, non i 100 ns nominali: una finestra confrontabile con
    # questo passo ha un delta CPU quantizzato, e la riga lo dira'.
    cpu_res = CasualWattLocalEnergyProfiler.probe_cpu_time_resolution()
    SESSION.cpu_time_resolution_s = cpu_res
    log("Risoluzione osservata dei cpu_times per processo: "
        + (f"{cpu_res:.4f} s" if cpu_res
           else "non misurabile (nessun passo non nullo)"))

    # ---- 3. calibrazione idle ----------------------------------------------
    existing_calibration_mode = getattr(
        SESSION, "idle_calibration_mode", None)
    if existing_calibration_mode is None and SESSION.idle_provenance == "calibrated":
        existing_calibration_mode = "standard"
    calibration_needed = (
        SESSION.idle_power_w is None
        or (SESSION.idle_provenance == "calibrated"
            and existing_calibration_mode != calibration_mode)
    )
    if not skip_idle_calibration and calibration_needed:
        try:
            mode_spec = config.IDLE_CALIBRATION_MODES[calibration_mode]
            estimated_s = config.idle_calibration_estimate_s(calibration_mode)
            log(
                f"Calibrazione idle {calibration_mode} in corso "
                f"({mode_spec['repetitions']} finestre, circa "
                f"{estimated_s:.0f} s per la sola CPU; CV massimo "
                f"{mode_spec['cv_max_pct']}%; non generare carico)…"
            )
            if calibration_mode == "extended":
                pw = SESSION.calibrate_idle(
                    config.IDLE_CALIBRATION_WINDOW_S, extended=True)
            else:
                pw = SESSION.calibrate_idle(
                    config.IDLE_CALIBRATION_WINDOW_S)
            reps = getattr(SESSION, "_idle_reps", []) or []
            n_samp = getattr(SESSION, "_idle_samples_count", None)
            log(
                f"P_idle calibrata: {pw:.2f} W "
                f"(mediana di {[round(r, 2) for r in reps]} W; "
                f"metodo: {getattr(SESSION, '_idle_mode', '?')}"
                + (f"; finestre misurate: {n_samp}" if n_samp else "")
                + ")"
            )
        except Exception as exc:
            log(f"AVVISO: calibrazione idle fallita ({exc}); uso baseline dichiarata dal profiler")

    # ---- 4/5/6/7. componenti ------------------------------------------------
    profiler = CasualWattLocalEnergyProfiler()
    net_tracker = NetworkEnergyTracker()
    cloud_estimator = CloudEnergyEstimator()
    _ = get_carbon_intensity()  # CarbonIntensityProvider warm-up
    log(
        f"Sorgente energia package CPU: {SESSION.source_method}"
        + (f" | note: {'; '.join(SESSION.source_notes)}" if SESSION.source_notes else "")
    )

    # Snapshot dei provider al momento dell'avvio, con API key letta LIVE da
    # os.environ (la GUI può aver salvato/aggiornato le chiavi a caldo dopo
    # l'import di config: refresh_provider_keys() risincronizza i flag 'enabled').
    try:
        config.refresh_provider_keys()
    except Exception:
        pass
    providers_by_id = {}
    for pid, cfg in config.CLOUD_PROVIDERS.items():
        live_key = os.getenv(cfg.get("api_key_env", ""), "") or cfg.get("api_key", "")
        c2 = dict(cfg, id=pid)
        c2["api_key"] = live_key
        c2["enabled"] = bool(live_key)
        providers_by_id[pid] = c2

    # ---- 8. modelli locali ---------------------------------------------------
    for model in local_models:
        for pr in prompts:
            if stop_event.is_set():
                summary["cancelled"] = True
                break
            rec = _basic_record(
                run_id, session_id, model, model, "ollama", "local",
                primary_pid, pr, evalres_placeholder(),
            )
            t_wall0 = time.time()
            attempt_start = time.perf_counter()
            resp_data = local = None
            evalres = evalres_placeholder()
            profile_attempted = False
            try:
                # Albero worker ricostruito a OGNI richiesta (non solo
                # all'avvio), con identita' (pid, create_time). Numeratore e
                # denominatore sono letti nella stessa chiamata.
                edge_start = SESSION.read_cpu_edge()
                current_ollama_pids = [w.pid for w in edge_start["tree"]]

                # 1) inferenza del modello valutato (senza profilo ancora)
                resp_data, _local_raw = _ollama_infer_only(
                    model, pr["text"], temperature, timeout_s
                )
                # Stessa lettura accoppiata a t_end (prima del judge): il
                # confronto fra i due bordi dice anche se un worker e' sparito.
                edge_end = SESSION.read_cpu_edge()
                worker_delta = worker_cpu_delta(
                    edge_start["worker"], edge_end["worker"])
                direct_cpu_delta = worker_delta.d_ollama
                direct_busy_delta = max(
                    float(edge_end["busy"]) - float(edge_start["busy"]), 0.0)
                worker_exit_in_window = worker_delta.worker_exit_in_window
                # 2) valutazione + LLM Judge (eventuale): registra le sue
                #    sottofinestre in llm_judge.LAST_WINDOWS
                _lj.LAST_WINDOWS = []
                evalres = evaluate_response(
                    resp_data["text"], is_tool=False,
                    ground_truth=pr.get("ground_truth"),
                    mode=_resolve_eval_mode(pr, eval_mode_override),
                    question=pr["text"], evaluated_model=model,
                    judge_fn=_judge_via_energy_session,
                    answer_type=pr.get("answer_type", "auto"),
                )
                _record_evaluation(rec, evalres)
                jw = list(getattr(_lj, "LAST_WINDOWS", []) or [])
                # 3) UNICO profiling: finestra [t0, t_end_effettivo] con la
                #    sottofinestra del giudice SCORPORATA esplicitamente.
                #    Il modello valutato contribuisce solo al segmento inferenza;
                #    judge_energy_j e' l'energia REALE misurata del segmento
                #    giudice (B2: integrazione sulla sua finestra, niente floor).
                t_end_profile = jw[-1][1] if jw else resp_data["_t1"]
                profile_attempted = True
                local = CasualWattLocalEnergyProfiler().profile_window(
                    resp_data["_t0"], t_end_profile,
                    ollama_pids=current_ollama_pids,
                    direct_cpu_delta=direct_cpu_delta,
                    direct_busy_delta=direct_busy_delta,
                    worker_exit_in_window=worker_exit_in_window,
                    exclude_windows=jw if jw else None,
                )
                if jw:
                    je_parts = []
                    for (ja, jb) in jw:
                        je = _estimate_judge_energy(ja, jb)
                        if je is None:
                            je_parts.append(None)
                        else:
                            je_parts.append(je)
                    rec["judge_energy_j"] = (
                        "N/A" if any(p is None for p in je_parts)
                        else round(sum(je_parts), 6)
                    )
                else:
                    rec["judge_energy_j"] = ""
                rec["judge_window_s"] = round(sum(b - a for a, b in jw), 6) if jw else ""
                rec.update(
                    model_response=resp_data["text"],
                    timestamp_start=datetime.fromtimestamp(t_wall0, tz=timezone.utc).isoformat(timespec="seconds"),
                    timestamp_end=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    duration_s=resp_data["duration_s"],
                    input_tokens=resp_data["prompt_tokens"],
                    output_tokens=resp_data["completion_tokens"],
                    total_tokens=resp_data["prompt_tokens"] + resp_data["completion_tokens"],
                    token_provenance=resp_data.get("token_provenance", ""),
                    tokens_per_second=(
                        round(resp_data["completion_tokens"] / resp_data["duration_s"], 3)
                        if resp_data["duration_s"] > 0 else ""
                    ),
                    prefill_duration_s=round(resp_data.get("prefill_duration_s", 0.0), 6),
                    decoding_duration_s=round(resp_data.get("decoding_duration_s", 0.0), 6),
                    decoding_tokens_per_second=(
                        round(resp_data["completion_tokens"] / resp_data["decoding_duration_s"], 3)
                        if resp_data.get("decoding_duration_s", 0) > 0 else ""
                    ),
                    # campi energetici (regola 12.1/12.3)
                    package_energy_j=local.package_energy_j,
                    idle_power_w=local.idle_power_w,
                    baseline_energy_j=local.baseline_energy_j,
                    active_energy_j=local.active_energy_j,
                    # P2: grandezza grezza con segno e validita' dichiarata
                    package_energy_raw_j=_na_or(
                        getattr(local, "package_energy_raw_j", None)),
                    active_energy_raw_j=getattr(local, "active_energy_raw_j", 0.0),
                    active_valid=bool(getattr(local, "active_valid", False)),
                    ollama_active_energy_j=local.ollama_active_energy_j,
                    cpu_time_share=local.cpu_time_share,
                    # P3: quota senza clamp e anomalia dichiarata
                    cpu_time_share_raw=_na_or(
                        getattr(local, "cpu_time_share_raw", None)),
                    share_anomaly=getattr(local, "share_anomaly", "") or "",
                    gpu_available=local.gpu_available,
                    gpu_device_index=("" if local.gpu_device_index is None else local.gpu_device_index),
                    gpu_board_energy_j=local.gpu_board_energy_j,
                    gpu_energy_attributed_j=local.gpu_energy_attributed_j,
                    gpu_energy_attributed_raw_j=getattr(
                        local, "gpu_energy_attributed_raw_j", 0.0),
                    gpu_utilization_share=local.gpu_utilization_share,
                    cpu_attribution_method=local.cpu_attribution_method,
                    gpu_attribution_method=local.gpu_attribution_method,
                    # canale del package salvato PER RIGA: i CSV di risultato
                    # accumulano run fatti con canali diversi
                    energy_calculation_method=(
                        getattr(local, "energy_calculation_method", "") or ""
                    ),
                    # D14: stesso canale, ma come BOOLEANO: chi filtra
                    # esclude le righe a contatore esterno senza leggere
                    # l'etichetta.
                    external_counter=bool(
                        getattr(local, "external_counter", False)),
                    # provenienza del contatore (alt_lhm §3): grezzi, unita',
                    # dominio, cadenza osservata, versione del lettore
                    raw_start=_na_or(getattr(local, "raw_start", None)),
                    raw_end=_na_or(getattr(local, "raw_end", None)),
                    raw_unit=getattr(local, "raw_unit", "") or "",
                    domain=getattr(local, "domain", "") or "",
                    sampling_interval_observed_s=_na_or(
                        getattr(local, "sampling_interval_observed_s", None)),
                    backend_version=getattr(local, "backend_version", "") or "",
                    measurement_boundary=local.measurement_boundary,
                    # B3/A1: provenienza P_idle per riga (calibrated|session|uncalibrated)
                    idle_provenance=getattr(local, "idle_provenance", "") or "",
                    # B1: origine lettura finestra package (exact-counter|samples-fallback)
                    package_window_source=getattr(local, "package_window_source", "") or "",
                    # D1: stato dichiarato del motore locale (valore inviato, o default)
                    keep_alive_sent=resp_data.get("keep_alive_sent", "") or "",
                    # A2/A3: campi diagnostici GPU/iGPU (mai sommati a local_energy_j)
                    gpu_process_energy_j=_na_or(getattr(local, "gpu_process_energy_j", None)),
                    igpu_energy_j=_na_or(getattr(local, "igpu_energy_j", None)),
                    # Punto 2: provenienza idle GPU (calibrated|missing)
                    gpu_idle_provenance=getattr(local, "gpu_idle_provenance", "") or "",
                    # Diagnostica cpu-time-share (per riga)
                    ollama_pids_used=getattr(local, "ollama_pids_used", "") or "",
                    d_ollama_cpu_s=getattr(local, "d_ollama_cpu_s", 0.0),
                    d_busy_s=getattr(local, "d_busy_s", 0.0),
                    n_samples_in_window=getattr(local, "n_samples_in_window", 0),
                    # rev_metodo §2(b): intervallo e capacita' del denominatore
                    cpu_share_window_s=getattr(local, "cpu_share_window_s", 0.0),
                    cpu_busy_capacity_cores=getattr(
                        local, "cpu_busy_capacity_cores", 0),
                    # P5: integrita' del numeratore e tick osservato
                    worker_exit_in_window=bool(
                        getattr(local, "worker_exit_in_window", False)),
                    cpu_time_resolution_s=_na_or(
                        getattr(local, "cpu_time_resolution_s", None)),
                )
                # Regola 12.1: rete/cloud ZERO per confine; locale e' quota attribuita.
                local_j = _attributed_local_energy(local)
                note_parts = list(local.notes) + list(evalres.notes)
                if resp_data.get("_tokens_note"):
                    note_parts.append(resp_data["_tokens_note"])
                rec["notes"] = "; ".join(note_parts)
                _finalize_energy_fields(rec, local_j, 0.0, 0.0, evalres)
                log(
                    f"[OK local] {model} | {pr['id']} | {resp_data['duration_s']:.2f}s | "
                    f"E_ollama={local.ollama_active_energy_j:.2f} J "
                    f"(share {local.cpu_time_share:.2f}) | acc={_acc_log(evalres)}"
                )
            except Exception as exc:
                attempt_end = time.perf_counter()
                summary["errors"] += 1
                rec.update(
                    timestamp_start=datetime.fromtimestamp(t_wall0, tz=timezone.utc).isoformat(timespec="seconds"),
                    timestamp_end=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
                local_j = _recover_local_attempt(
                    rec, local, resp_data, attempt_start, attempt_end, profiler,
                    profile_attempted=profile_attempted)
                _finalize_failed_attempt(rec, exc, evalres, local_j, 0.0, 0.0)
                log(f"[ERRORE local] {model} | {pr['id']} | {type(exc).__name__}: {exc}")
            _append_note(
                rec,
                f"baseline_calibration_mode={calibration_mode}; "
                f"baseline_calibration_replicates="
                f"{config.IDLE_CALIBRATION_MODES[calibration_mode]['repetitions']}; "
                f"baseline_calibration_cv_max_pct="
                f"{config.IDLE_CALIBRATION_MODES[calibration_mode]['cv_max_pct']}; "
                f"baseline_calibration_window_s="
                f"{config.idle_calibration_window_s(config.IDLE_CALIBRATION_WINDOW_S):g}",
            )
            records.append(rec)
            done += 1
            progress(done, total_tasks)
            _flush_incremental(records, log)
        if summary["cancelled"]:
            break

    # ---- 9. modelli cloud ----------------------------------------------------
    if not summary["cancelled"]:
        for sel in cloud_selection:
            prov_id = sel.get("provider")
            model = sel.get("model")
            pcfg = providers_by_id.get(prov_id)
            if not pcfg or not pcfg.get("api_key"):
                log(f"[SKIP cloud] provider '{prov_id}' senza API key configurata")
                continue
            for pr in prompts:
                if stop_event.is_set():
                    summary["cancelled"] = True
                    break
                rec = _basic_record(
                    run_id, session_id, model, f"{prov_id} | {model}", prov_id,
                    "cloud", primary_pid, pr, evalres_placeholder(),
                )
                t_wall0 = time.time()
                attempt = {}
                resp_data = cloud_res = net_res = None
                evalres = evalres_placeholder()
                try:
                    resp_data, cloud_res, net_res = query_cloud(
                        pcfg, model, pr["text"], temperature, timeout_s,
                        estimator=cloud_estimator, attempt=attempt,
                    )
                    evalres = evaluate_response(
                        resp_data["text"], is_tool=bool(resp_data.get("tool_calls")),
                        ground_truth=pr.get("ground_truth"),
                        mode=_resolve_eval_mode(pr, eval_mode_override),
                        judge_fn=_judge_via_energy_session,
                        answer_type=pr.get("answer_type", "auto"),
                    )
                    client_local = cloud_res["client_local"]
                    est = cloud_res["estimation"]

                    rec.update(
                        model_response=resp_data["text"],
                        timestamp_start=datetime.fromtimestamp(t_wall0, tz=timezone.utc).isoformat(timespec="seconds"),
                        timestamp_end=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        duration_s=resp_data["duration_s"],
                        input_tokens=resp_data["prompt_tokens"],
                        output_tokens=resp_data["completion_tokens"],
                        total_tokens=resp_data["prompt_tokens"] + resp_data["completion_tokens"],
                        token_provenance=resp_data.get("token_provenance", ""),
                        tokens_per_second=(
                            round(resp_data["completion_tokens"] / resp_data["duration_s"], 3)
                            if resp_data["duration_s"] > 0 else ""
                        ),
                        tool_calls=1 if resp_data.get("tool_calls") else 0,
                        # client-local (stessa formula causale, applicata al PC utente)
                        package_energy_j=client_local.package_energy_j,
                        idle_power_w=client_local.idle_power_w,
                        baseline_energy_j=client_local.baseline_energy_j,
                        active_energy_j=client_local.active_energy_j,
                        # P2: stessi campi grezzi anche per la riga cloud
                        package_energy_raw_j=_na_or(
                            getattr(client_local, "package_energy_raw_j", None)),
                        active_energy_raw_j=getattr(
                            client_local, "active_energy_raw_j", 0.0),
                        active_valid=bool(
                            getattr(client_local, "active_valid", False)),
                        ollama_active_energy_j=client_local.ollama_active_energy_j,
                        cpu_time_share=client_local.cpu_time_share,
                        # P3: quota senza clamp e anomalia dichiarata
                        cpu_time_share_raw=_na_or(
                            getattr(client_local, "cpu_time_share_raw", None)),
                        share_anomaly=(
                            getattr(client_local, "share_anomaly", "") or ""
                        ),
                        # rev_metodo §2(b): denominatore dichiarato anche qui
                        cpu_share_window_s=getattr(
                            client_local, "cpu_share_window_s", 0.0),
                        cpu_busy_capacity_cores=getattr(
                            client_local, "cpu_busy_capacity_cores", 0),
                        # P5: integrita' del numeratore e tick osservato
                        worker_exit_in_window=bool(
                            getattr(client_local, "worker_exit_in_window", False)),
                        cpu_time_resolution_s=_na_or(
                            getattr(client_local, "cpu_time_resolution_s", None)),
                        gpu_available=client_local.gpu_available,
                        gpu_board_energy_j=client_local.gpu_board_energy_j,
                        gpu_energy_attributed_j=client_local.gpu_energy_attributed_j,
                        gpu_energy_attributed_raw_j=getattr(
                            client_local, "gpu_energy_attributed_raw_j", 0.0),
                        gpu_utilization_share=client_local.gpu_utilization_share,
                        # Punto 2: provenienza idle GPU (calibrated|missing)
                        gpu_idle_provenance=(
                            getattr(client_local, "gpu_idle_provenance", "") or ""
                        ),
                        cpu_attribution_method=client_local.cpu_attribution_method,
                        gpu_attribution_method=client_local.gpu_attribution_method,
                        # riga cloud: il canale locale che ha misurato il
                        # traffico in uscita dal client (non il server)
                        energy_calculation_method=(
                            getattr(client_local, "energy_calculation_method", "") or ""
                        ),
                        # D14: anche la riga cloud dichiara se il contatore
                        # del CLIENT e' esterno (il server non si misura qui)
                        external_counter=bool(
                            getattr(client_local, "external_counter", False)),
                        # provenienza del contatore del CLIENT (il server non
                        # e' misurato qui: cloud_energy_method lo dichiara)
                        raw_start=_na_or(getattr(client_local, "raw_start", None)),
                        raw_end=_na_or(getattr(client_local, "raw_end", None)),
                        raw_unit=getattr(client_local, "raw_unit", "") or "",
                        domain=getattr(client_local, "domain", "") or "",
                        sampling_interval_observed_s=_na_or(
                            getattr(client_local, "sampling_interval_observed_s", None)),
                        backend_version=(
                            getattr(client_local, "backend_version", "") or ""
                        ),
                        measurement_boundary=(
                            client_local.measurement_boundary
                            + " | network: " + net_res.measurement_boundary
                            + " | cloud: server-side ecologits"
                        ),
                        # rete (regola 12.2)
                        network_upload_bytes=net_res.upload_bytes,
                        network_download_bytes=net_res.download_bytes,
                        network_total_bytes=net_res.total_bytes,
                        network_energy_coefficient_j_per_bit=net_res.coefficient_j_per_bit,
                        network_measurement_boundary=net_res.measurement_boundary,
                        # cloud
                        cloud_energy_method=est.method,
                        cloud_provider=prov_id,
                        cloud_model=model,
                        cloud_input_tokens=resp_data["prompt_tokens"],
                        cloud_output_tokens=resp_data["completion_tokens"],
                        cloud_estimation_boundary=(
                            "ecologits server-side estimate; hw-profile: " + est.hw_profile
                            + "; zone: " + est.country_code
                        ),
                        is_correct=_na_or(evalres.is_correct),
                        causal_accuracy=_na_or(evalres.causal_accuracy),
                        explanation_quality=_na_or(evalres.explanation_quality),
                        cosine_similarity=_na_or(evalres.cosine_sim),
                        n_correct_links=_na_or(evalres.n_correct_links),
                        acc_comp=_na_or(evalres.acc_comp),
                        eval_mode=evalres.eval_mode,
                        eval_method=getattr(evalres, "eval_method", ""),
                        semantic_similarity=_na_or(
                            getattr(evalres, "semantic_similarity", None)),
                        lexical_similarity=_na_or(
                            getattr(evalres, "lexical_similarity", None)),
                        semantic_threshold=getattr(evalres, "semantic_threshold", ""),
                    )
                    # Difetto F2: `est.energy_j or 0.0` trasformava l'assenza di
                    # stima (None) in un costo zero. `or` scatta anche su 0.0
                    # legitimo, ma qui il danno e' l'altro: la riga apparirebbe
                    # a costo cloud nullo e la somma end-to-end sarebbe bassa.
                    cloud_j = est.energy_j
                    # Banda e diagnostica della stima: min/max dello stesso range
                    # di cui cloud_energy_j e' la media, piu' i termini che hanno
                    # prodotto il numero (PUE, latenza usata/soglia/vincolo).
                    rec.update(_cloud_estimate_fields(est))
                    if est.energy_j is None:
                        rec["cloud_energy_method"] = est.method
                        rec["notes"] = "; ".join(est.notes)
                    # carbonio cloud: se EcoLogits ha fornito gwp lo riportiamo
                    if est.carbon_gco2eq is not None:
                        # L'etichetta di metodo viaggia con il valore che descrive:
                        # il template di _basic_record la lascia vuota (righe locali).
                        rec["cloud_emissions_method"] = (
                            "ecologits gwp (server-side, scope-2 incl. PUE)"
                        )
                        rec["cloud_emissions_gco2eq"] = est.carbon_gco2eq
                        rec["cloud_carbon_intensity_gco2eq_kwh"] = (
                            round(est.carbon_gco2eq / (est.energy_j / 3_600_000.0), 3)
                            if est.energy_j else ""
                        )
                        rec["cloud_carbon_intensity_zone"] = est.country_code
                        rec["cloud_carbon_intensity_source"] = "ecologits-electricity-mix-repository"
                        rec["cloud_carbon_intensity_timestamp"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    else:
                        rec["cloud_emissions_method"] = "unavailable (nessun gwp da ecologits)"

                    local_j = (
                        client_local.ollama_active_energy_j
                        + client_local.gpu_energy_attributed_j
                    )
                    _finalize_energy_fields(rec, local_j, net_res.energy_j, cloud_j, evalres)
                    extra = "; ".join(client_local.notes + net_res.notes + est.notes)
                    rec["notes"] = (rec["notes"] + "; " + extra).strip("; ")
                    log(
                        f"[OK cloud] {prov_id}/{model} | {pr['id']} | {resp_data['duration_s']:.2f}s | "
                        f"cloud={_j_log(cloud_j)} J net={_j_log(net_res.energy_j)} J "
                        f"client={local_j:.2f} J | acc={_acc_log(evalres)}"
                    )
                except Exception as exc:
                    summary["errors"] += 1
                    rec.update(
                        timestamp_start=datetime.fromtimestamp(t_wall0, tz=timezone.utc).isoformat(timespec="seconds"),
                        timestamp_end=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    )
                    # Un'eccezione non prova che la richiesta non sia partita:
                    # si conservano solo le componenti davvero acquisite in
                    # questo tentativo; le altre restano N/A, mai 0.0.
                    partial = attempt.get("resp_data") or {}
                    if partial:
                        rec.update(
                            model_response=partial.get("text", ""),
                            duration_s=partial.get("duration_s"),
                            input_tokens=partial.get("prompt_tokens"),
                            output_tokens=partial.get("completion_tokens"),
                            total_tokens=(
                                partial.get("prompt_tokens", 0)
                                + partial.get("completion_tokens", 0)
                            ) if partial.get("prompt_tokens") is not None
                            and partial.get("completion_tokens") is not None else None,
                            token_provenance=partial.get("token_provenance", ""),
                        )
                    local_j, network_j, cloud_j = _failed_cloud_components(rec, attempt)
                    _finalize_failed_attempt(rec, exc, evalres, local_j, network_j, cloud_j)
                    log(f"[ERRORE cloud] {prov_id}/{model} | {pr['id']} | {type(exc).__name__}: {exc}")
                records.append(rec)
                done += 1
                progress(done, total_tasks)
                _flush_incremental(records, log)
            if summary["cancelled"]:
                break

    # ---- 11. export finale ---------------------------------------------------
    finished_wall = datetime.now(timezone.utc)
    written = 0
    try:
        written = export_results_csv(records, config.CSV_RESULTS_PATH, mode="w")
        log(f"CSV aggiornato: {config.CSV_RESULTS_PATH} ({written} righe cumulative)")
    except Exception as exc:
        log(f"ERRORE export CSV: {exc}")
        summary["errors"] += 1

    try:
        meta = {
            "run_id": run_id,
            "started_at": started_wall.isoformat(timespec="seconds"),
            "finished_at": finished_wall.isoformat(timespec="seconds"),
            "app_version": APP_VERSION,
            "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.release()}",
            "cpu_model": platform.processor() or platform.machine(),
            "cpu_logical_cores": platform.os.cpu_count(),
            "gpu_nvml_name": SESSION._gpu.name or "",
            "gpu_nvml_available": SESSION._gpu.available,
            "cpu_energy_source_method": SESSION.source_method,
            "cpu_energy_source_notes": "; ".join(SESSION.source_notes),
            "ollama_endpoint": config.OLLAMA_API_URL,
            "ollama_models_selected": ";".join(local_models),
            "cloud_models_selected": ";".join(f"{s.get('provider')}/{s.get('model')}" for s in cloud_selection),
            "num_prompts": len(prompts),
            "test_source_mode": test_mode,
            "test_source_csv": str(csv_path or ""),
            "test_source_items_total": len(prompts_all),
            "test_ground_truth_count": n_gt,
            "temperature": temperature,
            "timeout_s": timeout_s,
            "idle_power_w": SESSION.idle_power_w,
            "idle_calibrated_at": SESSION.calibrated_at,
            "ecologits_version": _ecologits_version(),
            "electricity_maps_used": bool(os.getenv("ELECTRICITY_MAPS_API_TOKEN", "")),
            "records_written": len(records),
            "results_csv": str(config.CSV_RESULTS_PATH),
            "notes": (
                ("cancelled" if summary["cancelled"] else "completed")
                + f"; baseline_calibration_mode={calibration_mode}; "
                f"baseline_calibration_replicates="
                f"{config.IDLE_CALIBRATION_MODES[calibration_mode]['repetitions']}; "
                f"baseline_calibration_cv_max_pct="
                f"{config.IDLE_CALIBRATION_MODES[calibration_mode]['cv_max_pct']}; "
                f"baseline_calibration_window_s="
                f"{config.idle_calibration_window_s(config.IDLE_CALIBRATION_WINDOW_S):g}"
            ),
            # D1: perche' due run con keep_alive diverso non sono confrontabili
            "ollama_keep_alive": getattr(config, "OLLAMA_KEEP_ALIVE", "")
                                 or "non inviato (default Ollama)",
        }
        write_run_metadata(meta, config.CSV_RUN_METADATA_PATH)
    except Exception as exc:
        log(f"ERRORE run metadata: {exc}")

    summary["records"] = len(records)
    _attach_evaluation_summary(summary, records)
    if not was_running:
        SESSION.stop()
    return summary


def _attach_evaluation_summary(summary: Dict, records: List[Dict]) -> Dict:
    """Pubblica il costo aggregato e i gruppi senza rivalutare le risposte.

    Il numeratore e' l'energia disponibile di tutti i tentativi e il
    denominatore tutte le corrette: un errore di richiesta non viene tolto
    dal costo solo perche' non ha prodotto una risposta corretta.
    """
    summary["evaluation"] = summarize_records(records, energy_key="end_to_end_energy_j")
    summary["evaluation_groups"] = summarize_unified_records(records)
    return summary


def evalres_placeholder():
    """Placeholder N/A per record pre-richiesta / percorsi d'errore."""
    from evaluator import evaluate_skipped

    return evaluate_skipped("richiesta non completata")


def _acc_log(evalres) -> str:
    """Rappresentazione log-friendly dell'accuratezza (N-A-aware)."""
    v = evalres.causal_accuracy
    if v is None:
        return "N/A"
    return f"{v:.2f} ({getattr(evalres, 'eval_mode', '?')})"


def _j_log(v) -> str:
    """Joule per il log, N-A-aware: una stima assente si scrive 'N/A', mai 0.000.

    Esiste perche' il formato `:.3f` su `None` solleva TypeError e il ramo di
    log non deve mascherare l'assenza della stima come un costo nullo.
    """
    return "N/A" if v is None else f"{v:.3f}"


def _flush_incremental(records: List[Dict], log) -> None:
    """Ogni tot record, salva un checkpoint incrementale (anti-crash)."""
    n = len(records)
    if n and n % 5 == 0:
        try:
            export_results_csv(records, config.CSV_RESULTS_PATH, mode="w")
        except Exception as exc:
            log(f"checkpoint CSV fallito: {exc}")


def _ecologits_version() -> str:
    try:
        import ecologits

        return getattr(ecologits, "__version__", "unknown")
    except Exception:
        return "not-installed"
