# Pacchetto di valutazione della correttezza

`cwEnergyModular.correctness` espone in un'unica API il valutatore primario,
il valutatore deterministico a contratti, l'adattatore per query causali e
controfattuali MUDILAB, gli aggregati e la validazione del giudice. Le
implementazioni restano nei moduli già usati dal benchmark: il package non
duplica né cambia formule, soglie o verdetti.

## Uso Python

```python
from cwEnergyModular.correctness import evaluate_contract

result = evaluate_contract(
    "Risposta: 0.2117",
    {
        "answer_type": "number",
        "accepted_answers": ["0.2117"],
        "absolute_tolerance": 0.0005,
    },
)
print(result.verdict)
```

Per un caso MUDILAB si carica il riferimento con `load_case` e si chiama
`evaluate_case`; il verdetto end-to-end mantiene distinti esito della label,
traduzione, risposta, chiamata al tool e prova del forwarding. Un caso
controfattuale verifica entrambi gli estremi dichiarati nel riferimento.

### Inferenza MUDILAB del docente

Il nucleo controfattuale è utilizzabile e testabile senza avviare l'agente:

```python
from cwEnergyModular.correctness.mudilab import counterfactual_inference

answer = counterfactual_inference(
    {"input": {"DrivQuality": "Poor"}, "output": {"Accident": "Severe"}}
)
```

Per impostazione predefinita, `insurance_grafo.bif` e `dati.csv` sono letti
dalla cartella del modulo, non dalla directory corrente; entrambi i percorsi
possono essere passati esplicitamente. I limiti sono calcolati sui record con
valori osservati sia per intervento sia per esito. Il loader preserva `None`
come stato categoriale e considera mancanti solo `?` e le celle vuote. La query
d'esempio produce limiti ordinati `0.298–0.3024` sia sul CSV del docente
(2.000 righe) sia sul campione pubblico descritto sotto (5.000 righe). Il
meccanismo dei dati mancanti non è stimato e questo risultato non costituisce
da solo una validazione indipendente del grafo o del modello causale.

Come campione alternativo è incluso `mudilab/insurance_zenodo_0.csv`, estratto
dal record [Zenodo 24567570](https://doi.org/10.5281/zenodo.24567570), versione
1.2 del 26-11-2026, di Pablo Torrijos (licenza CC BY 4.0). È uno dei 100
campioni da 5.000 righe generati dal modello Insurance di bnlearn: è utile per
prove di compatibilità e del flusso di calcolo, non come riferimento causale
indipendente. L'archivio sorgente `insurance.zip` è stato verificato con MD5
`3ae0399292198dc1878f4cee198bc14a`.

### Esecuzione e valutazione con un SLM locale

`correctness.mudilab.local_runner` usa l'API locale di Ollama, senza SDK o
dipendenze cloud. Il CSV dei casi deve contenere `task_id`, `task_type`,
`question` e i riferimenti attesi dal valutatore (`expected_probability` oppure
`expected_lower_graph`/`expected_upper_graph`, oltre a variabile, stato ed
evidenze/interventi attesi). Il modello non riceve i riferimenti attesi. Il
runner registra label, traduzione, argomenti ed esito del tool, risposta del
modello e audit del dataset selezionato con `--data`; produce i dati grezzi, i
punteggi per caso e un riepilogo. Per i casi controfattuali, `--data` consente
di usare anche il campione Zenodo incluso.

Con Ollama avviato, scarica una volta il modello richiesto:

```powershell
ollama pull hf.co/lmstudio-community/Qwen3-0.6B-GGUF:Q6_K
```

Il runner usa questo modello per impostazione predefinita e il campione Zenodo
può essere selezionato esplicitamente:

```powershell
py -3.15 -m cwEnergyModular.correctness.mudilab.local_runner `
  --ground-truth cwEnergyModular\correctness\mudilab\examples\smoke_cases.csv `
  --data cwEnergyModular\correctness\mudilab\insurance_zenodo_0.csv `
  --runs cwEnergyModular\results\mudilab_local_runs.jsonl `
  --evaluated cwEnergyModular\results\mudilab_local_evaluated.jsonl `
  --summary cwEnergyModular\results\mudilab_local_summary.json
```

La connessione è limitata a `localhost`/loopback per non inviare query o dati
MUDILAB a un endpoint remoto. `influence` è classificabile ma non eseguibile
dal tool deterministico iniziale; un controfattuale che non supera i controlli
sui dati viene registrato come errore del tool. Anche con label, traduzione e
numero corretti, `end_to_end` resta `indeterminate` finché manca la ricevuta di
forwarding attendibile richiesta dall'adapter: l'uguaglianza del numero, da
sola, non dimostra che il modello abbia adottato il risultato del tool. Il caso
dimostrativo verifica una probabilità condizionata del BIF; non è una validazione
indipendente della struttura causale né del metodo controfattuale.

Nel controllo dimostrativo del 27-11-2026, `qwen2.5:7b` ha superato label,
traduzione e risposta numerica; `qwen2.5:0.5b` ha classificato male la query e
prodotto una traduzione non valida. Un solo caso non stima l'accuratezza del
modello: è un controllo funzionale del percorso.

Nel controllo del 28-11-2026, `hf.co/lmstudio-community/Qwen3-0.6B-GGUF:Q6_K`
ha risposto alla query condizionata con label `counterfactual` e ha aggiunto
quattro evidenze non presenti nella domanda; la chiamata al tool è fallita e il
caso è stato valutato `incorrect` (`0/1`). L'audit simultaneo del campione
Zenodo ha confermato 5.000 righe, 27 variabili e nessun valore mancante o fuori
dominio. Lo schema JSON limita i nomi e gli stati a quelli del BIF, ma non
garantisce la correttezza semantica della traduzione: il risultato è un singolo
smoke test e non una stima generale del modello.

## Uso da riga di comando

```text
python -m cwEnergyModular.correctness --ground-truth riferimento.csv --input outputs.jsonl --output evaluated.jsonl --summary summary.json
```

Lo stesso comando è installabile come `casualwatt-correctness`. Per eseguire
la suite di regressione del repository: `pytest cwEnergyModular`.