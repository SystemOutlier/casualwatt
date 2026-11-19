def _calcola_budget_pre_esecuzione(mode: str, sessione, plan: Dict) -> Tuple[float, Dict]:
    """Budget del gate misurato PRIMA dei blocchi, alla scala del controllo.

    Ritorna ``(budget_w, dettagli)``. ``budget_w`` e' in watt, come il
    ``bias_w`` di F.12 e come i ``budget_base_w`` per blocco: nessuna
    conversione fra scale, quindi nessuna riscalatura.
    """
    if mode not in ("short", "matched"):
        raise SystemExit(
            f"[BUDGET] BUDGET_MODE = {mode!r} non ammesso: le procedure "
            "pre-registrate sono 'short' e 'matched'.")
    tc = float(DT_NOM_FROZEN)
    if tc <= 0.0:
        raise SystemExit(f"[BUDGET] DT_NOM_FROZEN = {tc} non positivo")
    if tc < BUDGET_FLOOR_FINESTRA_S:
        raise SystemExit(
            f"[BUDGET] Tc = {tc:g} s sotto il pavimento del primitivo "
            f"({BUDGET_FLOOR_FINESTRA_S:g} s, energy_session.py:672): la "
            "finestra breve non esiste su questo canale. La procedura a "
            "scala Tc non e' eseguibile e non si accettano i 0,5 s del "
            "pavimento come se fossero Tc.")
    n_terne_base = int(BUDGET_N_TERNE)
    if n_terne_base < 2:
        raise SystemExit(
            f"[BUDGET] BUDGET_N_TERNE = {n_terne_base}: una semi-ampiezza su un "
            "solo campione non e' una misura di dispersione")

    # Legge parametri baseline dal piano (varco 2 + varco 3)
    baseline_params = plan.get("baseline_params", {})
    baseline_outlier_rule = baseline_params.get("baseline_outlier_rule", "iqr_1p5")
    baseline_windows_min = int(baseline_params.get("baseline_windows_min", 3))

    canali: set = set()
    if mode == "short":
        n_per_aggregato = 1
        durata_aggregato_s = tc
    else:
        n_per_aggregato = max(2, math.ceil(
            float(BUDGET_MATCHED_TARGET_S) / tc))
        durata_aggregato_s = n_per_aggregato * tc

    # Misura baseline con controllo CV e ripetizioni condizionali (varco 3)
        pre_filtrate, post_filtrate, pre, post, aggregati_pre, aggregati_post, dettagli_cv = _misura_baseline_con_cv_e_ripetizioni(
            sessione, tc, n_terne_base, n_per_aggregato, baseline_params, mode, "budget")

        n_terne = dettagli_cv["ripetizioni_usate"]
        n_finestre_totali = len(pre) + len(post)

        for f in pre + post:
            canali.add(str(f["channel"]))
        if len(canali) > 1:
            raise SystemExit(
                f"[BUDGET] canali misti nella misura del fondo: {sorted(canali)}. "
                "Un budget composto da letture di origine diversa non e' una "
                "misura, e non si decide una soglia con esso.")

        b = v4.block_baseline(pre_filtrate, post_filtrate)
        budget_w = _budget_da_termine(b, mode)

        dettagli = {
            "budget_mode": mode,
            "tc_duration_s": tc,
            "n_terne": n_terne,
            "n_per_aggregato": n_per_aggregato,
            "durata_aggregato_s": durata_aggregato_s,
            "n_finestre_usate": n_finestre_totali,
            "durata_totale_misura_s": n_finestre_totali * tc,
            "canale": sorted(canali)[0],
            "finestre_pre": pre,
            "finestre_post": post,
            "unita_pre_w": [f["power_w"] for f in pre],
            "unita_post_w": [f["power_w"] for f in post],
            "baseline": b,
            "budget_base_w": budget_w,
            "regola_aggregazione": (
                "benchmark_v4.block_baseline (P1.5-P1.7, F.1/F.4) chiamata "
                "verbatim sulle unita' di durata "
                + ("Tc" if mode == "short" else "aggregato")
                + "; pre_range/2 e |dP|/2 in quadratura"),
            "scala_30_s_applicata": False,
            "codecarbon_usato": False,
            "baseline_filtrato": {
                "regola_outlier": baseline_outlier_rule,
                "min_finestre": baseline_windows_min,
                "pre_originali": len(pre),
                "post_originali": len(post),
                "pre_filtrate": len(pre_filtrate),
                "post_filtrate": len(post_filtrate),
                "pre_rimesse": [f["power_w"] for f in pre if f["power_w"] not in pre_filtrate],
                "post_rimesse": [f["power_w"] for f in post if f["power_w"] not in post_filtrate],
            },
            "baseline_cv": {
                "cv_pre_pct": dettagli_cv["cv_pre_pct"],
                "cv_post_pct": dettagli_cv["cv_post_pct"],
                "cv_max_pct": dettagli_cv["cv_max_pct"],
                "ripetizioni_usate": dettagli_cv["ripetizioni_usate"],
                "ripetizioni_min": dettagli_cv["rep_min"],
                "ripetizioni_max": dettagli_cv["rep_max"],
                "soglia_aumento_pct": dettagli_cv["rep_increase_threshold_pct"],
                "cv_sotto_soglia": dettagli_cv["cv_sotto_soglia"],
            },
            "assunzioni": [
                "il fondo e' letto dal contatore di package "
                "(read_idle_window_j), lo stesso canale di calibrate_idle e "
                "dell'audit P6.3: non e' un integrale di campioni",
                f"le {n_terne} unita' pre e le {n_terne} post sono misurate in "
                "due gruppi consecutivi non sovrapposti: dP e' la deriva fra i "
                "due gruppi, come in P1.5, e non si assume nulla",
                "un delta negativo o una lettura assente fermano la misura: "
                "nessun clamp a zero e nessuna degradazione silenziosa",
                "budget_base_w e' un proxy conservativo di incertezza standard, "
                "non una deviazione standard (P4.12: con n = 3 non si stima "
                "una varianza) e la quadratura non e' un limite massimo "
                "garantito (P1.7)",
                "la procedura e' pre-registrata nel piano (budget_mode) e "
                "verificata da _verifica_piano PRIMA di qualunque misura",
                f"filtro outlier baseline: {baseline_outlier_rule} con min_finestre={baseline_windows_min} "
                "(varco 2 emenda: dichiarato nel piano e applicato a execute)",
                f"controllo CV baseline: max_pct={dettagli_cv['cv_max_pct']:.1f}%, "
                f"ripetizioni={dettagli_cv['ripetizioni_usate']} "
                f"(min={dettagli_cv['rep_min']}, max={dettagli_cv['rep_max']}), "
                f"soglia aumento={dettagli_cv['rep_increase_threshold_pct']:.1f}% "
                f"(varco 3 emenda: CV e ripetizioni condizionali)",
            ],
        }
        if mode == "matched":
            dettagli["aggregati_pre"] = aggregati_pre
            dettagli["aggregati_post"] = aggregati_post
            dettagli["assunzioni"].append(
                f"aggregato = {n_per_aggregato} finestre Tc consecutive, "
                f"somma(delta_j)/somma(dt_s) = {durata_aggregato_s:.3f} s "
                f"nominali (obiettivo "
                f"{BUDGET_MATCHED_TARGET_S:g} s): nessun campione singolo vale "
                "come budget")
        return budget_w, dettagli


