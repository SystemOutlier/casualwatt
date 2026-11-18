# Script Python: analisi automatica risultati BackgroundMonitor
# Uso: python analyze_background_monitor.py <directory_risultati>

import json
import csv
import sys
import os
from pathlib import Path
from collections import Counter

def analyze_json(json_path):
    """Analizza background_monitor.json."""
    print("=" * 60)
    print("ANALISI background_monitor.json")
    print("=" * 60)
    
    if not os.path.exists(json_path):
        print(f"[ERRORE] File non trovato: {json_path}")
        return None
    
    with open(json_path, 'r', encoding='utf-8') as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            print(f"[ERRORE] JSON non valido: {e}")
            return None
    
    records = data.get("block_verdicts", [])
    print(f"\nRecord totali: {len(records)}")
    
    if not records:
        print("[AVVISO] Nessun record trovato")
        return data
    
    # Analizza verdetti
    local_verdicts = [r.get("bg_local_verdict", "N/A") for r in records]
    global_verdicts = [r.get("bg_global_verdict", "N/A") for r in records]
    
    local_counts = Counter(local_verdicts)
    global_counts = Counter(global_verdicts)
    
    print(f"\nVerdetti LOCALI:")
    for verdict, count in local_counts.items():
        print(f"  {verdict}: {count}")
    
    print(f"\nVerdetti GLOBALI:")
    for verdict, count in global_counts.items():
        print(f"  {verdict}: {count}")
    
    # Analizza overhead
    overheads = [r.get("overhead_s", 0) for r in records if r.get("overhead_s") is not None]
    if overheads:
        print(f"\nOverhead campionamento:")
        print(f"  Min: {min(overheads):.3f}s")
        print(f"  Max: {max(overheads):.3f}s")
        print(f"  Media: {sum(overheads)/len(overheads):.3f}s")
        print(f"  Totale: {sum(overheads):.3f}s")
    
    # Verifica batch_id e block_id
    batch_ids = [r.get("batch_id") for r in records]
    block_ids = [r.get("block_id") for r in records]
    
    print(f"\nBatch ID unici: {len(set(batch_ids))}")
    print(f"Block ID unici: {len(set(block_ids))}")
    
    # Verifica duplicati
    key_pairs = [(r.get("batch_id"), r.get("block_id")) for r in records]
    if len(key_pairs) != len(set(key_pairs)):
        print("[ERRORE] Record duplicati rilevati!")
    else:
        print("[OK] Nessun record duplicato")
    
    # Classificazione processi
    classifications = []
    for r in records:
        pre_sig = r.get("pre_signature", {})
        for proc in pre_sig.get("processes", []):
            classifications.append(proc.get("classification", "N/A"))
    
    if classifications:
        class_counts = Counter(classifications)
        print(f"\nClassificazione processi:")
        for cls, count in class_counts.items():
            print(f"  {cls}: {count}")
    
    return data

def analyze_csv(csv_path):
    """Analizza casualwatt_v4_results.csv."""
    print("\n" + "=" * 60)
    print("ANALISI casualwatt_v4_results.csv")
    print("=" * 60)
    
    if not os.path.exists(csv_path):
        print(f"[ERRORE] File non trovato: {csv_path}")
        return
    
    with open(csv_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    
    print(f"\nColonne totali: {len(fieldnames)}")
    print(f"Righe totali: {len(rows)}")
    
    # Verifica schema P5
    if len(fieldnames) == 174:
        print("[OK] Schema CSV P5: 174 nomi congelati")
    elif len(fieldnames) == 182:
        print("[OK] Schema CSV P5: 174 + 8 colonne TTFT (working tree)")
    else:
        print(f"[ERRORE] Schema CSV P5: {len(fieldnames)} colonne (atteso 174 o 182)")
    
    # Analizza note
    notes_with_bg = 0
    notes_with_chain = 0
    chain_status_counts = Counter()
    
    for row in rows:
        notes = row.get("notes", "")
        if "bg_local:" in notes or "bg_global:" in notes:
            notes_with_bg += 1
        if "chain_status:" in notes:
            notes_with_chain += 1
            # Estrai token chain_status
            for part in notes.split(";"):
                if part.strip().startswith("chain_status:"):
                    token = part.strip().split("chain_status:")[1].strip()
                    chain_status_counts[token] += 1
    
    print(f"\nNote con verdetto background: {notes_with_bg}/{len(rows)}")
    print(f"Note con chain_status: {notes_with_chain}/{len(rows)}")
    
    if chain_status_counts:
        print(f"\nChain Status token:")
        for token, count in chain_status_counts.items():
            print(f"  {token}: {count}")
    
    # Verifica che le note preservino task_id
    notes_with_task_id = sum(1 for row in rows if "CW_TASK_ID_V1" in row.get("notes", ""))
    print(f"\nNote con task_id: {notes_with_task_id}/{len(rows)}")

def compare_phases(fase_a_json, fase_b_json):
    """Confronta Fase A (stabile) vs Fase B (variabile)."""
    print("\n" + "=" * 60)
    print("CONFRONTO Fase A vs Fase B")
    print("=" * 60)
    
    if not os.path.exists(fase_a_json):
        print(f"[AVVISO] Fase A non trovata: {fase_a_json}")
        return
    if not os.path.exists(fase_b_json):
        print(f"[AVVISO] Fase B non trovata: {fase_b_json}")
        return
    
    with open(fase_a_json, 'r', encoding='utf-8') as f:
        data_a = json.load(f)
    with open(fase_b_json, 'r', encoding='utf-8') as f:
        data_b = json.load(f)
    
    records_a = data_a.get("block_verdicts", [])
    records_b = data_b.get("block_verdicts", [])
    
    # Confronta verdetti
    stable_a = sum(1 for r in records_a if r.get("bg_local_verdict") == "stable")
    stable_b = sum(1 for r in records_b if r.get("bg_local_verdict") == "stable")
    
    unstable_a = sum(1 for r in records_a if r.get("bg_local_verdict") == "unstable")
    unstable_b = sum(1 for r in records_b if r.get("bg_local_verdict") == "unstable")
    
    insufficient_a = sum(1 for r in records_a if r.get("bg_local_verdict") == "insufficient_data")
    insufficient_b = sum(1 for r in records_b if r.get("bg_local_verdict") == "insufficient_data")
    
    print(f"\nVerdetti LOCALI:")
    print(f"  {'':20s} {'Fase A':>10s} {'Fase B':>10s}")
    print(f"  {'-'*42}")
    print(f"  {'stable':20s} {stable_a:10d} {stable_b:10d}")
    print(f"  {'unstable':20s} {unstable_a:10d} {unstable_b:10d}")
    print(f"  {'insufficient_data':20s} {insufficient_a:10d} {insufficient_b:10d}")
    
    # Confronta overhead
    overheads_a = [r.get("overhead_s", 0) for r in records_a if r.get("overhead_s") is not None]
    overheads_b = [r.get("overhead_s", 0) for r in records_b if r.get("overhead_s") is not None]
    
    if overheads_a and overheads_b:
        avg_a = sum(overheads_a) / len(overheads_a)
        avg_b = sum(overheads_b) / len(overheads_b)
        print(f"\nOverhead medio:")
        print(f"  Fase A: {avg_a:.3f}s")
        print(f"  Fase B: {avg_b:.3f}s")
    
    # Verifica che Fase B abbia piu' instabilita'
    if unstable_b > unstable_a:
        print(f"\n[OK] Fase B ha piu' instabilita' di Fase A ({unstable_b} > {unstable_a})")
    else:
        print(f"\n[AVVISO] Fase B non ha piu' instabilita' di Fase A ({unstable_b} <= {unstable_a})")
        print(f"         Verifica che il processo CPU-intensivo fosse attivo durante Fase B")

def main():
    if len(sys.argv) < 2:
        print("Uso: python analyze_background_monitor.py <directory_risultati>")
        print("\nEsempio:")
        print("  python analyze_background_monitor.py experiment_results/background_monitor_validation_20261116")
        sys.exit(1)
    
    results_dir = sys.argv[1]
    
    # Trova file
    json_files = list(Path(results_dir).glob("background_monitor_*.json"))
    csv_files = list(Path(results_dir).glob("casualwatt_v4_results*.csv"))
    
    if not json_files:
        print(f"[ERRORE] Nessun file JSON trovato in {results_dir}")
        sys.exit(1)
    
    # Analizza ogni JSON
    for json_file in json_files:
        analyze_json(str(json_file))
    
    # Analizza CSV se presente
    if csv_files:
        analyze_csv(str(csv_files[0]))
    
    # Confronta fasi se presenti
    fase_a = Path(results_dir) / "background_monitor_fase_a.json"
    fase_b = Path(results_dir) / "background_monitor_fase_b.json"
    if fase_a.exists() and fase_b.exists():
        compare_phases(str(fase_a), str(fase_b))
    
    print("\n" + "=" * 60)
    print("ANALISI COMPLETATA")
    print("=" * 60)

if __name__ == "__main__":
    main()
