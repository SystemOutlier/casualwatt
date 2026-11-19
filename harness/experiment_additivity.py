#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
experiment_additivity.py - La quota di tempo CPU e' additiva sull'energia?

Perche' esiste. ``E_worker = E_attiva * d_ollama/d_busy`` e' la STIMA di
attribuzione usata in produzione: ripartisce l'energia incrementale del
dominio PKG con la quota di tempo CPU BUSY di sistema consumata dall'albero
del motore. L'ipotesi non e' un teorema: vale se il tempo CPU e' un proxy
proporzionale dell'energia. Questo harness la confronta con la somma reale dei
carichi, senza inventare soglie.

Disegno (protocollo v4 per la baseline, non per i criteri):

  * baseline PRE: 3 finestre da 30 s a riposo, P_pre = mediana (P1.3), applicata;
  * baseline POST: altre 3 finestre da 30 s alla fine, diagnostica, MAI applicata;
  * blocchi: ogni blocco contiene le tre condizioni in ordine casuale
    (``--seed`` fisso, l'ordine e' stampato e salvato), cosi' la deriva lenta
    della macchina non favorisce una condizione;
  * (A) UNA richiesta Ollama, nessun altro carico: la finestra e' [prima della
    POST, risposta ricevuta];
  * (B) solo ``--n-procs`` processi busy-loop Python (multiprocessing) per
    ``--load-s`` secondi;
  * (C) UNA richiesta Ollama (la stessa) con i busy-loop gia' attivi: cosi' A e
    C fanno lo stesso lavoro del modello e il confronto E_worker(C) contro
    E_active(A) non e' confuso da una throughput diversa. B ha una durata
    propria: l'additivita' in energia si confronta a tasso
    (``E_active(B) * dt_C / dt_B``), e il fattore e' stampato;
  * perche' "la stessa richiesta" sia lo stesso lavoro serve decodifica
    greedy (``--temperature 0``): con temperatura > 0 il modello si ferma a
    lunghezze diverse e le due condizioni non sono piu' confrontabili
    direttamente (il run lo dichiara e stampa i token di ogni prova);
  * per ogni prova la finestra energetica e' [t0, t1] sul contatore EMI esatto
    e la quota e' letta agli stessi estremi (``SESSION.read_cpu_edge``).

Che cosa produce, per prova: E_attiva grezza CON SEGNO, d_ollama, d_busy,
share grezzo e limitato, anomalia, E_worker, identita' dei worker, flag di
uscita e ritardo residuo delle letture di bordo. Alla fine: media e intervallo
[min, max] con semi-range per condizione (mai una deviazione standard: con
pochi blocchi non e' una stima di varianza, P4.12) e il confronto
E_worker(C) contro E_active(A), piu' E_active(C) contro E_active(A)+E_active(B).
Con ``--n-procs-list`` la stessa cosa si ripete per ogni livello di carico e
al posto del confronto unico esce una tabella per livello.

Limiti dell'attribuzione, dichiarati. ``E_worker = E_attiva * s`` e' il limite
INFERIORE dell'intervallo in cui si riporta l'energia del worker, ``E_attiva``
il limite SUPERIORE: ``s <= 1`` per costruzione, quindi ``E_worker <=
E_attiva`` sempre, ed e' ``E_attiva`` il valore primario quando il benchmark
gira in isolamento (non richiede alcuna ipotesi di ripartizione). Nel run a un
core di carico estraneo il bordo inferiore sta 8,3% sotto ``E_attiva(A)`` in A
e 15,5% in C (``additivity_20261025_analisi.md``). L'intervallo non e' una
banda di confidenza e non dimostra che ``E_worker`` sottostimi in ogni
condizione: un carico con potenza per ciclo piu' alta della media (AVX) puo'
invertire il verso. Le formule non cambiano: ``E_attiva = E_pkg - P_idle*dt``,
``s = d_ollama/d_busy``, ``E_worker = E_attiva*s``.

NON stampa giudizi di accettazione: non c'e' una banda preregistrata per
questo esperimento, quindi i numeri si riportano e basta.

Vincoli operativi:
  * serve SOLO il canale EMI (``emi-counter``), nessun amministratore: lo
    script si ferma se il canale attivo e' un altro;
  * il server Ollama deve essere gia' in esecuzione (una richiesta fallita
    ferma il run, non produce una riga a zero);
  * prima della calibrazione PRE vanno chiusi browser, Qoder e HWiNFO (sono
    carico e sporcano la baseline), e non vanno aperti fino alla POST;
  * i processi busy-loop sono figli di questo processo, non dell'albero
    Ollama: restano fuori dal numeratore e dentro il denominatore, che e'
    esattamente il punto del test. Sono processi veri (``ctx.Process`` con
    contesto ``spawn``), non thread: ogni loop ha un PID proprio e il suo
    ``cpu_times``, e la sonda stampa i core consegnati per PID -- un unico
    processo con N thread darebbe N nello script e un core solo nella realta';
  * il carico dichiarato deve essere quello reale: prima di ogni prova B/C si
    misura quanta CPU hanno consumato i busy-loop e il run si ferma se sono
    meno della meta' dell'atteso (una sandbox che limita la CPU del gruppo
    lascerebbe N processi vivi con molto meno di N core). I core consegnati si
    riportano due volte: dalla sonda prima della finestra e da ``d_busy/dt``
    dentro la finestra;
  * questo harness non termina processi che non ha avviato: se trova un runner
    del modello fuori dall'albero lo dichiara e prosegue. Non chiude browser,
    editor ne' monitor di terze parti: se disturbano la baseline, la baseline
    lo registra e la riga va letta con quel contesto;
  * il sampler della sessione e questo harness costano CPU in tutte le
    condizioni: e' un carico comune, dichiarato, non una correzione.

Uso:
  py experiment_additivity.py
  py experiment_additivity.py --blocks 7 --load-s 30 --n-procs 6
  py experiment_additivity.py --n-procs-list 1,3,6,10 --blocks 3

Output:
  experiment_results/additivity_<ts>.csv    una riga per prova
  experiment_results/additivity_<ts>.json   argomenti, baseline, righe, riepilogo
"""
from __future__ import annotations

import argparse
import csv
import json
import multiprocessing as mp
import random
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cwEnergyModular"))

import psutil  # noqa: E402
import requests  # noqa: E402

import config  # noqa: E402
from energy.energy_session import SESSION  # noqa: E402
from energy.local_energy import CasualWattLocalEnergyProfiler  # noqa: E402
from energy.worker_tree import worker_cpu_delta  # noqa: E402

CONDITIONS = ("A", "B", "C")
LABEL = {
    "A": "A: Ollama da solo",
    "B": "B: solo carico CPU noto",
    "C": "C: Ollama + carico CPU",
}
PROMPT = ("Rispondi in italiano in modo breve: spiega perche' e' importante "
          "verificare le informazioni.")

CSV_FIELDS = [
    "block", "order_in_block", "condition",
    "timestamp_start", "timestamp_end", "dt_s",
    "package_energy_j", "package_energy_raw_j", "baseline_energy_j",
    "active_energy_raw_j", "active_energy_j", "active_valid",
    "d_ollama_cpu_s", "d_busy_cpu_s", "cpu_time_share_raw", "cpu_time_share",
    "share_anomaly", "ollama_active_energy_j", "worker_exit_in_window",
    "cpu_busy_capacity_cores", "cpu_share_window_s", "cpu_time_resolution_s",
    "package_window_source", "energy_calculation_method",
    "n_requests", "tokens_out", "n_busy_procs", "n_worker_procs",
    "busy_probe_cores", "busy_probe_pids", "busy_cores_window",
    "busy_pids_cores",
    "edge_start_offset_s", "edge_end_offset_s", "keep_alive_sent",
]


# ---------------------------------------------------------------------------
# carico CPU noto
# ---------------------------------------------------------------------------
def _busy_loop(stop_event) -> None:
    """Un core al 100% finche' l'evento non viene impostato (nessun I/O)."""
    x = 1
    while not stop_event.is_set():
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF


def _cpu_seconds_of(pid: int) -> float:
    try:
        t = psutil.Process(pid).cpu_times()
        return float(t.user + t.system)
    except psutil.Error:
        return -1.0


def _start_busy(ctx, n_procs: int, settle_s: float):
    """Avvia N busy-loop (processi veri) e verifica che consumino N core.

    Un processo vivo non basta. In un ambiente che limita la CPU del gruppo di
    processi (job object, power throttling, sandbox) N processi possono restare
    vivi e consumare in totale meno di un core: la condizione B misurerebbe un
    carico diverso da quello dichiarato, con N solo nel nome. Il controllo
    misura i ``cpu_times`` di TUTTI i processi sulla finestra di assestamento e
    rifiuta il carico se la somma e' sotto meta' dell'atteso.

    Ritorna ``(procs, stop, probe)``: ``probe`` dichiara i core consegnati
    misurati qui, prima della finestra, e il contributo di ogni PID. I loop
    sono ``ctx.Process`` con contesto ``spawn``: PID distinti con il proprio
    ``cpu_times``, non thread dentro un processo.
    """
    stop = ctx.Event()
    procs = [ctx.Process(target=_busy_loop, args=(stop,), daemon=True)
             for _ in range(n_procs)]
    for p in procs:
        p.start()

    probe_s = max(float(settle_s), 2.0)
    c_start = [_cpu_seconds_of(p.pid) for p in procs]
    t_start = time.monotonic()
    while time.monotonic() - t_start < probe_s:
        time.sleep(0.05)
    elapsed = time.monotonic() - t_start
    c_end = [_cpu_seconds_of(p.pid) for p in procs]

    for p in procs:
        if not p.is_alive():
            _stop_busy(procs, stop)
            raise RuntimeError(f"processo busy-loop {p.pid} morto all'avvio")
    per_pid = [max(c_end[i] - c_start[i], 0.0) / elapsed
               for i in range(n_procs)]
    consumed = sum(max(c_end[i] - c_start[i], 0.0) for i in range(n_procs))
    expected = n_procs * elapsed
    probe = {
        "n": n_procs,
        "elapsed_s": round(elapsed, 6),
        "cores": round(consumed / elapsed, 4) if elapsed > 0 else None,
        "per_pid_cores": [round(x, 4) for x in per_pid],
        "distinct_pids": len({p.pid for p in procs}),
    }
    if consumed < 0.5 * expected:
        _stop_busy(procs, stop)
        raise RuntimeError(
            f"i {n_procs} busy-loop hanno consumato {consumed:.2f} s di CPU in "
            f"{elapsed:.1f} s, cioe' {consumed / elapsed:.2f} core su "
            f"{n_procs} attesi ({expected:.1f} s): l'ambiente limita la CPU "
            "di questo gruppo di processi, quindi la condizione B non avrebbe "
            "il carico dichiarato (per PID: "
            + ", ".join(f"{x:.2f}" for x in per_pid) + " core). Lanciare "
            "l'harness da un terminale normale, non da una sandbox che limita "
            "la CPU.")
    return procs, stop, probe


def _stop_busy(procs, stop) -> None:
    stop.set()
    for p in procs:
        p.join(timeout=5.0)
        if p.is_alive():
            p.terminate()
            p.join(timeout=5.0)


# ---------------------------------------------------------------------------
# richieste Ollama
# ---------------------------------------------------------------------------
def _payload(args) -> dict:
    """Payload identico a ``benchmark_unified._ollama_payload``.

    Duplicato di proposito: importare benchmark_unified tira dentro la GUI e i
    provider cloud, che questo esperimento non usa.
    """
    payload = {
        "model": args.model,
        "prompt": PROMPT,
        "stream": False,
        "options": {"temperature": args.temperature,
                    "num_predict": args.num_predict},
    }
    if config.OLLAMA_KEEP_ALIVE:
        payload["keep_alive"] = config.OLLAMA_KEEP_ALIVE
    return payload


def _installed_models() -> list:
    r = requests.get(config.OLLAMA_TAGS_ENDPOINT, timeout=10)
    r.raise_for_status()
    return sorted(m.get("name", "") for m in r.json().get("models", []))


# ---------------------------------------------------------------------------
# una prova
# ---------------------------------------------------------------------------
def _run_trial(condition: str, args, ctx, n_procs: int | None = None) -> dict:
    if n_procs is None:
        n_procs = args.n_procs if condition in ("B", "C") else 0
    if condition == "A":
        n_procs = 0
    procs, busy_stop, busy_probe = ([], None, None)
    if n_procs:
        procs, busy_stop, busy_probe = _start_busy(ctx, n_procs, args.settle_s)

    n_requests = 0
    tokens_out = 0

    # Qualunque cosa succeda nella finestra, i busy-loop vanno spenti: un carico
    # che sopravvive alla prova sporcherebbe la calibrazione POST.
    try:
        t0 = time.monotonic()
        wall0 = time.time()
        edge0 = SESSION.read_cpu_edge()
        offset0 = time.monotonic() - t0

        if condition in ("A", "C"):
            # UNA richiesta: A e C fanno lo stesso lavoro del modello. La
            # risposta chiude la finestra; nessuna richiesta resta in volo.
            r = requests.post(config.OLLAMA_GENERATE_ENDPOINT,
                              json=_payload(args),
                              timeout=args.request_timeout_s)
            r.raise_for_status()
            tokens_out = int(r.json().get("eval_count") or 0)
            n_requests = 1
            t1 = time.monotonic()
            wall1 = time.time()
        else:
            deadline = t0 + args.load_s
            while time.monotonic() < deadline:
                time.sleep(min(0.2, max(deadline - time.monotonic(), 0.0)))
            t1 = time.monotonic()
            wall1 = time.time()

        edge1 = SESSION.read_cpu_edge()
        offset1 = time.monotonic() - t1
    finally:
        if busy_stop is not None:
            _stop_busy(procs, busy_stop)

    delta = worker_cpu_delta(edge0["worker"], edge1["worker"])
    direct_busy = max(float(edge1["busy"]) - float(edge0["busy"]), 0.0)
    pids = sorted({w.pid for w in edge0["tree"]} | {w.pid for w in edge1["tree"]})

    profiler = CasualWattLocalEnergyProfiler()
    profiler.session = SESSION
    res = profiler.profile_window(
        t0, t1,
        ollama_pids=pids,
        direct_cpu_delta=delta.d_ollama,
        direct_busy_delta=direct_busy,
        worker_exit_in_window=delta.worker_exit_in_window,
    )

    return {
        "condition": condition,
        "timestamp_start": datetime.fromtimestamp(wall0).isoformat(timespec="seconds"),
        "timestamp_end": datetime.fromtimestamp(wall1).isoformat(timespec="seconds"),
        "dt_s": round(t1 - t0, 6),
        "package_energy_j": res.package_energy_j,
        "package_energy_raw_j": res.package_energy_raw_j,
        "baseline_energy_j": res.baseline_energy_j,
        "active_energy_raw_j": res.active_energy_raw_j,
        "active_energy_j": res.active_energy_j,
        "active_valid": res.active_valid,
        "d_ollama_cpu_s": res.d_ollama_cpu_s,
        "d_busy_cpu_s": res.d_busy_s,
        "cpu_time_share_raw": res.cpu_time_share_raw,
        "cpu_time_share": res.cpu_time_share,
        "share_anomaly": res.share_anomaly,
        "ollama_active_energy_j": res.ollama_active_energy_j,
        "worker_exit_in_window": res.worker_exit_in_window,
        "cpu_busy_capacity_cores": res.cpu_busy_capacity_cores,
        "cpu_share_window_s": res.cpu_share_window_s,
        "cpu_time_resolution_s": res.cpu_time_resolution_s,
        "package_window_source": res.package_window_source,
        "energy_calculation_method": res.energy_calculation_method,
        "n_requests": n_requests,
        "tokens_out": tokens_out,
        "n_busy_procs": n_procs,
        "busy_probe_cores": (busy_probe["cores"] if busy_probe else None),
        "busy_probe_pids": (busy_probe["distinct_pids"] if busy_probe else None),
        "busy_cores_window": (round(res.d_busy_s / (t1 - t0), 4)
                              if n_procs and t1 > t0 else None),
        "busy_pids_cores": (" ".join(f"{x:.2f}"
                                     for x in busy_probe["per_pid_cores"])
                            if busy_probe else ""),
        "n_worker_procs": len(pids),
        "edge_start_offset_s": round(offset0, 6),
        "edge_end_offset_s": round(offset1, 6),
        "keep_alive_sent": (config.OLLAMA_KEEP_ALIVE
                            or "non inviato (default Ollama)"),
        "born": [f"{w.pid}:{w.name}".strip(":") for w in delta.born],
        "lost": [f"{w.pid}:{w.name}".strip(":") for w in delta.lost],
        "reused_pids": list(delta.reused_pids),
        "notes": list(res.notes),
    }


# ---------------------------------------------------------------------------
# riepilogo
# ---------------------------------------------------------------------------
def _stats(values) -> dict:
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"n": 0}
    return {
        "n": len(vals),
        "mean": sum(vals) / len(vals),
        "min": min(vals),
        "max": max(vals),
        "median": statistics.median(vals),
        "semi_range": (max(vals) - min(vals)) / 2.0,
    }


def _fmt_stats(s: dict, unit: str = "") -> str:
    if not s.get("n"):
        return "n=0"
    return (f"media {s['mean']:.3f}{unit}  "
            f"[min {s['min']:.3f}, max {s['max']:.3f}]{unit}  "
            f"semi-range {s['semi_range']:.3f}{unit}  mediana {s['median']:.3f}{unit}")


METRICS = [
    ("dt_s", "durata finestra [s]"),
    ("package_energy_raw_j", "E_package grezza [J]"),
    ("active_energy_raw_j", "E_attiva grezza (con segno) [J]"),
    ("d_ollama_cpu_s", "d_ollama [s]"),
    ("d_busy_cpu_s", "d_busy [s]"),
    ("busy_probe_cores", "core consegnati (sonda pre-finestra)"),
    ("busy_cores_window", "core consegnati (d_busy/dt in finestra)"),
    ("cpu_time_share_raw", "share grezzo d_ollama/d_busy"),
    ("ollama_active_energy_j", "E_worker = E_attiva x share [J]"),
]


def _summarize(rows: list) -> dict:
    out = {}
    for cond in CONDITIONS:
        subset = [r for r in rows if r["condition"] == cond]
        out[cond] = {key: _stats([r.get(key) for r in subset])
                     for key, _ in METRICS}
    return out


def _level_table(rows: list, levels: list) -> list:
    """Una riga per livello di carico: quanto carico, che quota, che rapporto.

    Le grandezze sono medie per livello; il rapporto C/(A+B) e' appaiato per
    blocco (A e B dello stesso blocco della C) e usa la B riportata alla
    durata della C, ``E_active(B) * dt_C/dt_B``.
    """
    a_rows = [r for r in rows if r["condition"] == "A"]
    ea_a = _stats([r.get("active_energy_raw_j") for r in a_rows])
    out = []
    for n in levels:
        b = [r for r in rows
             if r["condition"] == "B" and r.get("n_busy_procs") == n]
        c = [r for r in rows
             if r["condition"] == "C" and r.get("n_busy_procs") == n]
        eb_w = _stats([r["active_energy_raw_j"] / r["dt_s"] for r in b
                       if r.get("dt_s")])
        sh = _stats([r.get("cpu_time_share_raw") for r in c])
        ew = _stats([r.get("ollama_active_energy_j") for r in c])
        probe = _stats([r.get("busy_probe_cores") for r in b])
        window = _stats([r.get("busy_cores_window") for r in b])
        ratios, loss = [], []
        a_e = {r["block"]: r for r in a_rows}
        for rc in c:
            ra = a_e.get(rc["block"])
            rb = next((x for x in b if x["block"] == rc["block"]), None)
            if not (ra and rb) or not rb.get("dt_s"):
                continue
            try:
                den = (ra["active_energy_raw_j"]
                       + rb["active_energy_raw_j"] * rc["dt_s"] / rb["dt_s"])
                if not den:
                    continue
                ratios.append(rc["active_energy_raw_j"] / den)
                loss.append(rc["active_energy_raw_j"]
                            - ra["active_energy_raw_j"]
                            - rb["active_energy_raw_j"] * rc["dt_s"] / rb["dt_s"])
            except TypeError:
                continue
        out.append({
            "n": n,
            "n_trials_B": len(b),
            "n_trials_C": len(c),
            "cores_probe": probe,
            "cores_window": window,
            "foreign_load_w": eb_w,
            "share_c": sh,
            "worker_energy_c": ew,
            "e_active_a": ea_a,
            "ratio_worker_over_active_a": (
                ew["mean"] / ea_a["mean"]
                if ew.get("n") and ea_a.get("mean") else None),
            "ratio_c_over_a_plus_b": _stats(ratios),
            "delta_c_minus_a_minus_b": _stats(loss),
        })
    return out


def _print_level_table(table: list) -> None:
    print("\n=== Tabella per livello di carico ===")
    print("E_attiva(B)/dt e' la potenza del solo carico estraneo sopra la "
          "baseline; share(C) e' d_ollama/d_busy con il carico attivo; "
          "E_w(C)/E_a(A) e' bordo inferiore su bordo superiore; C/(A+B) e' "
          "l'additivita' a durata pareggiata, appaiata per blocco.")

    def g(row, key, sub="mean", fmt="{:.3f}"):
        v = row.get(key)
        if isinstance(v, dict):
            v = v.get(sub)
        return fmt.format(v) if v is not None else "n/d"

    print(f"  {'n':>3}  {'core sonda':>10}  {'core finestra':>13}  "
          f"{'E_a(B)/dt [W]':>13}  {'share(C)':>8}  "
          f"{'E_w(C)/E_a(A)':>13}  {'C/(A+B)':>8}  {'C-A-B [J]':>10}")
    for row in table:
        print(f"  {row['n']:>3}  {g(row, 'cores_probe').rjust(10)}  "
              f"{g(row, 'cores_window').rjust(13)}  "
              f"{g(row, 'foreign_load_w').rjust(13)}  "
              f"{g(row, 'share_c').rjust(8)}  "
              f"{g(row, 'ratio_worker_over_active_a').rjust(13)}  "
              f"{g(row, 'ratio_c_over_a_plus_b').rjust(8)}  "
              f"{g(row, 'delta_c_minus_a_minus_b').rjust(10)}")


def _print_condition_block(cond: str, summary: dict) -> None:
    n = summary[cond]["active_energy_raw_j"].get("n", 0)
    print(f"\n{LABEL[cond]}  (n={n})")
    if not n:
        return
    for key, label in METRICS:
        if not summary[cond][key].get("n"):
            continue
        print(f"  {label:<38} {_fmt_stats(summary[cond][key])}")


def _print_declared(rows: list) -> None:
    invalid = [r for r in rows if r.get("active_valid") is False]
    exits = [r for r in rows if r.get("worker_exit_in_window")]
    anomalies = [r for r in rows if r.get("share_anomaly")]
    print("\nRighe dichiarate (riportate, non scartate): "
          f"active_valid=False {len(invalid)}, "
          f"worker_exit_in_window {len(exits)}, "
          f"anomalia share {len(anomalies)}.")
    print("Nessuna soglia di accettazione: questo harness stampa i numeri, non "
          "un verdetto.")


def _print_summary(rows: list, summary: dict, levels=None) -> None:
    levels = list(levels or [])
    if levels:
        print("\n=== Riepilogo ===")
        print("Semi-range = (max - min) / 2: e' un intervallo osservato, non "
              "una deviazione standard (P4.12). Con piu' livelli di carico B e "
              "C non si aggregano: si riportano per livello, nella tabella.")
        _print_condition_block("A", summary)
        _print_level_table(_level_table(rows, levels))
        _print_declared(rows)
        return

    print("\n=== Riepilogo per condizione ===")
    print("Semi-range = (max - min) / 2: e' un intervallo osservato, non una "
          "deviazione standard (P4.12).")
    for cond in CONDITIONS:
        _print_condition_block(cond, summary)

    print("\n=== Confronti ===")
    by = {cond: [r for r in rows if r["condition"] == cond] for cond in CONDITIONS}

    def paired(a_key, b_key):
        a = {r["block"]: r.get(a_key) for r in by["A"]}
        b = {r["block"]: r.get(b_key) for r in by["C"]}
        return [b[k] - a[k] for k in sorted(set(a) & set(b))
                if a[k] is not None and b[k] is not None]

    ew_c = summary["C"]["ollama_active_energy_j"]
    ea_a = summary["A"]["active_energy_raw_j"]
    ea_b = summary["B"]["active_energy_raw_j"]
    ea_c = summary["C"]["active_energy_raw_j"]

    print("E_worker(C) vs E_active(A) - la stima di attribuzione con il carico "
          "estraneo attivo contro l'energia misurata del modello da solo:")
    print(f"  E_worker(C) media      {ew_c.get('mean', float('nan')):.3f} J")
    print(f"  E_active(A) media      {ea_a.get('mean', float('nan')):.3f} J")
    if ea_a.get("mean") is not None and ew_c.get("mean") is not None:
        print(f"  differenza (C-A)       {ew_c['mean'] - ea_a['mean']:+.3f} J")
        if ea_a["mean"]:
            print(f"  rapporto C/A           {ew_c['mean'] / ea_a['mean']:.3f}")
    d = paired("active_energy_raw_j", "ollama_active_energy_j")
    if d:
        s = _stats(d)
        print(f"  differenze appaiate per blocco (C-A)  "
              f"{_fmt_stats(s, ' J')}")

    print("\nPer token: l'unico confronto A-C che sopravvive a lunghezze "
          "diverse della risposta.")
    for cond in ("A", "C"):
        vals = [r for r in by[cond] if r.get("tokens_out")]
        if not vals:
            continue
        ea_t = _stats([r["active_energy_raw_j"] / r["tokens_out"] for r in vals])
        ew_t = _stats([r["ollama_active_energy_j"] / r["tokens_out"]
                       for r in vals])
        print(f"  {LABEL[cond]:<28} E_attiva/token {_fmt_stats(ea_t, ' J')}")
        print(f"  {'':<28} E_worker/token {_fmt_stats(ew_t, ' J')}")

    print("\nE_active(C) vs E_active(A) + E_active(B) - additivita' in energia "
          "(stesso contatore, stessa baseline).")
    print("A e C fanno UNA richiesta ciascuna e si confrontano dirette. B ha "
          "durata propria (--load-s): per la somma va riportata alla durata "
          "della C dello stesso blocco, E_active(B) * dt_C/dt_B. Il fattore "
          "e' stampato.")
    dt_b_mean = summary["B"]["dt_s"].get("mean")
    dt_c_mean = summary["C"]["dt_s"].get("mean")
    if (ea_a.get("mean") is not None and ea_b.get("mean") is not None
            and ea_c.get("mean") is not None and dt_b_mean and dt_c_mean):
        fattore = dt_c_mean / dt_b_mean
        b_scaled = ea_b["mean"] * fattore
        somma = ea_a["mean"] + b_scaled
        print(f"  fattore dt_C/dt_B      {fattore:.3f} "
              f"(dt_C {dt_c_mean:.2f} s / dt_B {dt_b_mean:.2f} s)")
        print(f"  A + B scalata (medie)  {somma:.3f} J")
        print(f"  C (media)              {ea_c['mean']:.3f} J")
        if somma:
            print(f"  differenza (C - A - B_scalata) "
                  f"{ea_c['mean'] - somma:+.3f} J   "
                  f"rapporto C/(A+B_scalata) {ea_c['mean'] / somma:.3f}")
    a_e = {r["block"]: r.get("active_energy_raw_j") for r in by["A"]}
    b_e = {r["block"]: r.get("active_energy_raw_j") for r in by["B"]}
    c_e = {r["block"]: r.get("active_energy_raw_j") for r in by["C"]}
    dt_b = {r["block"]: r.get("dt_s") for r in by["B"]}
    dt_c = {r["block"]: r.get("dt_s") for r in by["C"]}
    d2 = []
    for k in sorted(set(a_e) & set(b_e) & set(c_e)):
        if None in (a_e[k], b_e[k], c_e[k], dt_b[k], dt_c[k]) or not dt_b[k]:
            continue
        d2.append(c_e[k] - a_e[k] - b_e[k] * dt_c[k] / dt_b[k])
    if d2:
        print("  differenze appaiate per blocco (C - A - B scalata)  "
              f"{_fmt_stats(_stats(d2), ' J')}")

    print("\nControllo: E_worker(B) con il solo carico estraneo:")
    print(f"  {_fmt_stats(summary['B']['ollama_active_energy_j'], ' J')}")

    _print_declared(rows)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def _parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Additivita' della quota di tempo CPU sull'energia EMI.")
    p.add_argument("--model", default="llama3.2:3b")
    p.add_argument("--blocks", type=int, default=5,
                   help="blocchi (ognuno con A, B, C in ordine casuale; con "
                        "--n-procs-list, una coppia B/C per ogni livello)")
    p.add_argument("--load-s", type=float, default=20.0,
                   help="durata della sola condizione B [s]; A e C durano "
                        "quanto la loro unica richiesta Ollama")
    p.add_argument("--n-procs", type=int,
                   default=int(psutil.cpu_count(logical=False) or 1),
                   help="processi busy-loop per la condizione B (default: core fisici)")
    p.add_argument("--n-procs-list", default="",
                   help="livelli di carico da provare in sequenza casuale, "
                        "es. 1,3,6,10; se presente, sostituisce --n-procs "
                        "per B e C e produce una tabella per livello")
    p.add_argument("--num-predict", type=int, default=160)
    p.add_argument("--temperature", type=float, default=config.DEFAULT_TEMPERATURE)
    p.add_argument("--seed", type=int, default=20261025,
                   help="seme dell'ordine casuale dentro i blocchi")
    p.add_argument("--settle-s", type=float, default=2.0,
                   help="attesa fra prove e avvio del carico prima di t0 [s]")
    p.add_argument("--request-timeout-s", type=float, default=120.0)
    p.add_argument("--warmup-requests", type=int, default=1,
                   help="richieste prima della baseline PRE (caricano i pesi)")
    p.add_argument("--countdown-s", type=float, default=5.0,
                   help="preavviso prima della calibrazione PRE [s]")
    args = p.parse_args(argv)
    if args.blocks < 1:
        p.error("--blocks deve essere >= 1")
    if args.load_s < 1.0:
        p.error("--load-s deve essere >= 1 s")
    if args.num_predict < 1:
        p.error("--num-predict deve essere >= 1")
    if args.n_procs < 1:
        p.error("--n-procs deve essere >= 1")
    if args.warmup_requests < 0:
        p.error("--warmup-requests deve essere >= 0")
    raw = str(args.n_procs_list or "").strip()
    levels = []
    if raw:
        try:
            levels = sorted({int(x) for x in raw.replace(";", ",").split(",")
                             if x.strip()})
        except ValueError:
            p.error("--n-procs-list vuole interi separati da virgola, "
                    "es. 1,3,6,10")
        if any(x < 1 for x in levels):
            p.error("--n-procs-list: ogni livello deve essere >= 1")
    args.n_procs_list = levels
    return args


def _trial_specs(args, rng) -> list:
    """(condizione, processi) del blocco, in ordine casuale con il seme.

    Senza ``--n-procs-list``: A, B e C una volta ciascuna. Con la lista: una A
    per blocco (il riferimento non dipende dal livello) e una coppia B/C per
    ogni livello. L'ordine casuale vale su tutte le prove del blocco, cosi' la
    deriva lenta della macchina non favorisce ne' un livello ne' una
    condizione.
    """
    specs = [("A", 0)]
    if args.n_procs_list:
        for n in args.n_procs_list:
            specs.append(("B", n))
            specs.append(("C", n))
    else:
        specs.append(("B", args.n_procs))
        specs.append(("C", args.n_procs))
    rng.shuffle(specs)
    return specs


def main(argv=None) -> int:
    args = _parse_args(argv)

    print("=== experiment_additivity ===")
    print(f"Data: {datetime.now().isoformat(timespec='seconds')}")
    print(f"Host: {psutil.cpu_count(logical=True)} core logici, "
          f"{psutil.cpu_count(logical=False)} fisici; modello {args.model}")
    load_desc = (f"livelli di carico {args.n_procs_list}, una coppia B/C per "
                 "livello" if args.n_procs_list
                 else f"busy-loop {args.n_procs} processi")
    print(f"Blocchi: {args.blocks}; B dura {args.load_s:.0f} s; "
          f"A e C una richiesta; {load_desc}; seme {args.seed}")
    if args.n_procs_list:
        print("Ordine casuale su tutte le prove del blocco; E_attiva(A) e' il "
              "riferimento unico del blocco. Ogni prova dichiara i core "
              "consegnati dalla sonda e dalla finestra.")
    if args.temperature > 0:
        print("AVVISO: temperatura > 0: il numero di token generati varia fra "
              "le richieste, quindi A e C non fanno lo stesso lavoro e il "
              "confronto diretto va letto per token. Per lavoro identico "
              "usare --temperature 0.")

    try:
        installed = _installed_models()
    except Exception as exc:  # noqa: BLE001
        print(f"ERRORE: server Ollama non raggiungibile su "
              f"{config.OLLAMA_GENERATE_ENDPOINT}: {type(exc).__name__}: {exc}")
        return 2
    if args.model not in installed:
        print(f"ERRORE: modello '{args.model}' non installato. Disponibili: "
              f"{', '.join(installed) or 'nessuno'}")
        return 2

    was_running = SESSION.running
    if not was_running:
        SESSION.start()
        time.sleep(SESSION.interval_s * 2)

    if SESSION.source_method != "emi-counter":
        print(f"ERRORE: canale attivo '{SESSION.source_method}', atteso "
              "'emi-counter'. Questo esperimento e' definito sul contatore EMI "
              "(nessun amministratore richiesto); fermarsi e riportare il "
              "problema invece di misurare su un altro canale.")
        if not was_running:
            SESSION.stop()
        return 2

    tree = SESSION.find_worker_tree()
    if not tree:
        print("ERRORE: nessun processo del motore locale (Ollama offline?). "
              "Avviare il server e riprovare.")
        if not was_running:
            SESSION.stop()
        return 2
    print("Albero worker: " + ", ".join(
        f"{w.pid}:{w.name}@{w.create_time:.0f}" for w in tree))
    stray = SESSION.find_stray_runner_procs(tree)
    if stray:
        print("AVVISO: runner del modello FUORI dall'albero misurato (non "
              "attribuito): " + ", ".join(
                  f"{w.pid}:{w.name}@{w.create_time:.0f}" for w in stray))

    res_s = CasualWattLocalEnergyProfiler.probe_cpu_time_resolution()
    SESSION.cpu_time_resolution_s = res_s
    print("Risoluzione osservata dei cpu_times: "
          + (f"{res_s:.4f} s" if res_s else "non misurabile"))

    payload = _payload(args)
    for i in range(args.warmup_requests):
        print(f"Warm-up {i + 1}/{args.warmup_requests}: richiesta Ollama...")
        try:
            r = requests.post(config.OLLAMA_GENERATE_ENDPOINT, json=payload,
                              timeout=args.request_timeout_s)
            r.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            print(f"ERRORE: warm-up fallito: {type(exc).__name__}: {exc}")
            if not was_running:
                SESSION.stop()
            return 2
    time.sleep(args.settle_s)

    print(f"\nBaseline PRE: 3 finestre da 30 s a riposo, mediana (P1.3). "
          f"Chiudere browser, Qoder e HWiNFO.")
    for sec in range(int(args.countdown_s), 0, -1):
        print(f"  avvio fra {sec} s... (non generare carico)")
        time.sleep(1.0)
    try:
        p_pre = SESSION.calibrate_idle()
    except Exception as exc:  # noqa: BLE001
        print(f"ERRORE: calibrazione PRE fallita: {type(exc).__name__}: {exc}")
        if not was_running:
            SESSION.stop()
        return 2
    reps_pre = list(getattr(SESSION, "_idle_reps", []) or [])
    print(f"P_pre = {p_pre:.3f} W (mediana di "
          f"{[round(x, 3) for x in reps_pre]})")

    ctx = mp.get_context("spawn")
    rng = random.Random(args.seed)
    rows = []
    orders = {}
    aborted = None
    try:
        for block in range(1, args.blocks + 1):
            specs = _trial_specs(args, rng)
            orders[block] = [(f"{cond}[{n}]" if n else cond) for cond, n in specs]
            print(f"\n--- Blocco {block}/{args.blocks}: ordine "
                  f"{' -> '.join(orders[block])} ---")
            for pos, (cond, n_procs) in enumerate(specs, 1):
                if pos > 1:
                    time.sleep(args.settle_s)
                row = _run_trial(cond, args, ctx, n_procs)
                row["block"] = block
                row["order_in_block"] = pos
                rows.append(row)
                label = (LABEL[cond] + (f" n={n_procs}"
                                        if args.n_procs_list else ""))
                print(f"  [{pos}/{len(specs)}] {label:<32} "
                      f"dt={row['dt_s']:.2f}s | "
                      f"E_attiva={row['active_energy_raw_j']:+.2f}J | "
                      f"d_ollama={row['d_ollama_cpu_s']:.3f}s | "
                      f"d_busy={row['d_busy_cpu_s']:.3f}s | "
                      f"share={row['cpu_time_share_raw'] if row['cpu_time_share_raw'] is not None else float('nan'):.4f} | "
                      f"E_worker={row['ollama_active_energy_j']:.2f}J | "
                      f"req={row['n_requests']} tok={row['tokens_out']}"
                      + (f" | core sonda={row['busy_probe_cores']:.2f}"
                         if row.get("busy_probe_cores") is not None else "")
                      + (f" | anomalia={row['share_anomaly']}"
                         if row["share_anomaly"] else "")
                      + (" | WORKER PERSO" if row["worker_exit_in_window"] else "")
                      + ("" if row["active_valid"] else " | active_valid=False"))
    except KeyboardInterrupt:
        aborted = "interrotto dall'utente"
        print("\nInterrotto dall'utente: i blocchi completati restano nei file.")
    except Exception as exc:  # noqa: BLE001 - fermarsi, ma non perdere le righe
        aborted = f"{type(exc).__name__}: {exc}"
        print(f"\nRUN FERMATO al blocco {len(orders)}: {aborted}. "
              "Le prove completate vengono comunque scritte.")
    finally:
        print("\nBaseline POST: 3 finestre da 30 s a riposo (diagnostica, "
              "NON applicata).")
        try:
            p_post = SESSION.calibrate_idle()
            reps_post = list(getattr(SESSION, "_idle_reps", []) or [])
        except Exception as exc:  # noqa: BLE001
            p_post, reps_post = None, []
            print(f"AVVISO: calibrazione POST fallita: {type(exc).__name__}: {exc}")
        SESSION.idle_power_w = p_pre
        if not was_running:
            SESSION.stop()

    print(f"P_post = {'n/d' if p_post is None else f'{p_post:.3f} W'} "
          f"(mediana di {[round(x, 3) for x in reps_post]}); P_pre resta la "
          f"baseline applicata.")

    summary = _summarize(rows)
    _print_summary(rows, summary, args.n_procs_list)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "experiment_results"
    out_dir.mkdir(exist_ok=True)
    csv_path = out_dir / f"additivity_{ts}.csv"
    json_path = out_dir / f"additivity_{ts}.json"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump({
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "args": vars(args),
            "host": {
                "logical_cores": psutil.cpu_count(logical=True),
                "physical_cores": psutil.cpu_count(logical=False),
                "source_method": "emi-counter",
                "cpu_time_resolution_s": res_s,
            },
            "baseline": {
                "p_pre_w": p_pre, "reps_pre_w": reps_pre,
                "p_post_w": p_post, "reps_post_w": reps_post,
                "applied": "pre",
            },
            "orders": orders,
            "levels": args.n_procs_list,
            "levels_table": (_level_table(rows, args.n_procs_list)
                             if args.n_procs_list else []),
            "aborted": aborted,
            "keep_alive_sent": (config.OLLAMA_KEEP_ALIVE
                                or "non inviato (default Ollama)"),
            "rows": rows,
            "summary": summary,
        }, fh, ensure_ascii=False, indent=2)

    print(f"\nCSV:  {csv_path}")
    print(f"JSON: {json_path}")
    if aborted:
        print(f"Run NON completo: {aborted}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
