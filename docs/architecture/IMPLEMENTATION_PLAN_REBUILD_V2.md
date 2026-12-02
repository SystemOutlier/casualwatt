# Piano di implementazione — CasualWatt Architecture v2

**Stato:** piano operativo iniziale  
**Aggiornato:** 2 dicembre 2026  
**Branch di lavoro:** `architecture/rebuild-v2`  
**Baseline verificata:** `f55ae1ebfbe5e504711d5480c96b4b3bb56bdde9`  
**Stato al 2 dicembre 2026:** Fasi 0 e 1 chiuse; Fase 2 in corso.

## 1. Obiettivo

Portare la nuova architettura da una slice applicativa e da adapter iniziali a un
percorso riproducibile end-to-end: acquisizione fisica, protocollo di baseline
sessione, workload osservato, risultato tipizzato, persistenza con provenienza,
export e validazione distinta per software, metodo di misura e qualità del
workload.

## Fonti e decisioni

Il piano riconcilia quattro livelli di evidenza, in quest’ordine:

1. `ricerche/architettura software.md` — versione 0.1: modular monolith,
   separazione di provider/workload/valutazione e obiettivo riproducibile.
2. Le deep research e le revisioni metodologiche salvate in `ricerche/` —
   definiscono gli stimandi e i limiti della misura; i claim sono stati
   ricontrollati nell’audit e non sono accettati solo perché presenti nei file.
3. `ricerche/CasualWatt_Repository_Audit_Architecture_Mapping_2026-12-02.md` —
   mappa il codice precedente e identifica cosa riusare.
4. `ricerche/CasualWatt_Architecture_Blueprint_v0.3.md` — target aggiornato
   dopo ricerca e audit; prevale sulla struttura proposta nella v0.1.

Il codice e i test di `architecture/rebuild-v2` determinano lo stato realizzato;
questo piano versionato determina l’ordine operativo. Se ricerca, blueprint e
codice divergono, registrare il punto come decisione aperta e risolverlo prima
di implementare la parte interessata.

## 2. Stato osservato

Alla baseline indicata sono presenti:

- dominio immutabile con tipi distinti per energia misurata, derivata e allocata;
- porte per sorgente energetica, baseline, clock e osservazione workload;
- adapter iniziali per Windows EMI e Linux RAPL e factory multipiattaforma;
- campionatore da contatore cumulativo e collector adattivo per finestre di
  baseline;
- analizzatore pre/post con stabilità, deriva e incertezza statistica;
- workflow di sessione monouso (`begin()` / `finish()`) con finestre distinte;
- `MeasurementService` che può coordinare il workflow attorno alla callable del
  workload, usa la baseline solo se stabile e registra campioni e diagnostica
  nel risultato;
- test deterministici per dominio, adapter, collector, analisi, coordinatore e
  servizio.

### Verifica della pipeline

La run CI `46886905316` sul commit `82e90596a` è conclusa con successo sui
runtime Python 3.11, 3.12 e 3.13. La causa della precedente run fallita
`46883733123` (`evaluator.py:774`, sintassi f-string non compatibile con Python
3.11) è stata corretta in `362755d62` senza cambiare il testo prodotto. Il
Il cleanup segnala che `cpuepower` compare come submodule senza URL
corrispondente in `.gitmodules`; va verificato separatamente. La destinazione
del submodule non è dimostrata e non è stata inventata né modificata.

Questa CI non dimostra l’accuratezza metrologica. I test sintetici dimostrano
solo il comportamento software dei contratti e delle regole codificate.

## 3. Architettura obiettivo

```mermaid
flowchart LR
    CLI[CLI / GUI / harness] --> App[Application orchestration]
    App --> Session[Measurement session]
    Session --> Base[Adaptive pre/post baseline]
    Session --> Workload[Workload adapter]
    Session --> Observer[Process observer]
    Session --> SourcePort[Energy source port]
    SourcePort --> EMI[Windows EMI adapter]
    SourcePort --> RAPL[Linux RAPL adapter]
    SourcePort --> GPU[GPU adapters, later]
    App --> Domain[Typed estimands and quality status]
    App --> Store[Append-only raw journal + versioned result store]
    Store --> Export[CSV / JSON / Parquet exporters]
    Domain --> Evaluation[Independent workload evaluation]
```

La dipendenza resta verso il dominio: adapter e entry point implementano le
porte; policy, criteri di ammissibilità e trasformazioni non dipendono da OS,
runtime Ollama, GUI o schema CSV storico.

## 4. Sequenza di lavoro e gate

### Fase 0 — Ripristino della CI e definizione dei contratti

**Stato:** completata; run CI `46886905316` verde su Python 3.11, 3.12 e 3.13.

1. [x] Correggere il costrutto incompatibile con Python 3.11 in
   `cwEnergyModular/evaluator.py` mantenendo inalterata la semantica del testo.
2. [x] Eseguire il self-test legacy e la suite v2 su Python 3.11, 3.12 e 3.13.
3. Tenere traccia dell’avviso di cleanup su `cpuepower`: l’indice contiene un
   gitlink, `.gitmodules` è assente e il clone locale del componente non ha un
   remote configurato. La destinazione del submodule non è quindi dimostrata;
   non aggiungere URL o convertire il gitlink per silenziare l’avviso.
4. Raccogliere una run CI completata e verde, non annullata dalla concorrenza.

**Gate:** self-test legacy e tutti i test v2 passano sulle tre versioni Python;
eventuali avvisi non bloccanti di cleanup sono registrati e non aggirati con
modifiche non supportate. Non modificare la logica scientifica in questa fase.

### Fase 1 — Contratto del risultato di sessione e gestione dei fallimenti

**Stato:** completata; run CI `46905631983` verde su Python 3.11, 3.12 e 3.13.

1. [x] Rendere esplicita l’evidenza `BaselineSessionResult` nel risultato di
   misura tramite `BaselineSessionEvidence`, invece di collocarla in `metadata`.
2. [x] Conservare campioni grezzi, diagnostica del collector e analisi derivata;
   `MeasurementResult.as_dict()` li serializza separatamente.
3. [x] Definire esiti per gli errori di pre/post acquisition, contatore,
   workload, observer e provider. Gli errori sono registrati in `errors`; i
   campioni parziali restano nell’evidenza; i dati energetici validi sopravvivono
   agli errori di observer o provider. Una lettura incompleta non produce energia
   incrementale e la baseline non qualificata non viene sottratta.
4. [x] Supportare entrambi i percorsi con provenienza distinta: `BaselineProvider`
   fornisce la baseline solo quando il chiamante non passa un workflow di sessione;
   una sessione esplicita fallita non attiva il fallback. L’evidenza pre/post è
   distinta nel campo `baseline_session`.

**Gate:** test di transizione e fault injection per ogni fase; nessun dato grezzo
acquisito viene scartato silenziosamente; baseline instabile mai sottratta.

### Fase 2 — Vertical slice EMI end-to-end

**Stato:** completata come smoke diagnostico; lifecycle, observer neutro, provider Windows, runner e record identificato sono implementati.

1. [x] Aggiungere `WorkloadLifecycleAdapter` per prepare, start, completion e
   cleanup senza trasferire ownership dei processi al profiler.
2. [x] Aggiungere `ProcessTreeUsageObserver` dietro `WorkloadObserver`, con stati
   espliciti per processo terminato, identità/provenienza incoerente e CPU-time
   mancante o non monotono. Il provider di snapshot resta iniettabile e
   indipendente dalla piattaforma.
   `WindowsProcessTreeUsageObserver` usa il PID root fornito dal workload,
   identità `(pid, create_time)` e discendenti ricorsivi, riutilizzando le
   funzioni testate in `energy/process_tree.py`; `energy/worker_tree.py` resta
   compatibile e l’import condiviso non inizializza `SESSION`. Se un processo
   scompare tra i due bordi, il CPU-time del workload è non disponibile e
   l’attribuzione è bloccata. Un processo nato e terminato fra i bordi non è
   osservabile con questo campionamento.
3. [x] Comporre la factory della sorgente + workflow di sessione iniettabile +
   workload + service con `MeasurementRunner`, senza importare il runner legacy
   né il singleton globale. Il runner crea e chiude la sorgente per ogni run;
   gli errori di chiusura restano nel risultato.
4. [x] Produrre un record completo con `run_id`, `result_id`, `session_id`,
   `workload_id`, configurazione e versione del protocollo. Le letture
   serializzano identità, boundary, dato grezzo, unità e versione backend della
   sorgente; questi campi registrano provenienza dichiarata dall’adapter, senza
   attestare validazione metrologica.

**Gate software:** test end-to-end con fake deterministici superati su Python
3.11–3.13 e self-test legacy verde. **Gate hardware d’integrazione:** smoke test
EMI diagnostico eseguito e documentato qui sotto; la baseline breve non è
ammissibile. Il process tree resta un canale di osservazione/attribuzione
distinto dall’energia EMI del package, come indicato dall’audit e dal Blueprint
v0.3. La caratterizzazione metrologica resta aperta in Fase 4.

La prova hardware diagnostica del 02-12-2026 ha eseguito il runner con EMI reale
su Windows (`emi-counter`, `cpu_package`), il process observer e le finestre
pre/post. Entrambe le letture di bordo del contatore sono arrivate; il risultato
è `incomplete` perché le finestre di circa 4 s non soddisfano i minimi di
durata e stabilità del profilo di prova. Il sistema non ha calcolato energia
incrementale né attribuzione. La prova verifica il collegamento e il fail-closed
del flusso; non è una baseline qualificata né una validazione del contatore.

### Fase 3 — Persistenza canonica e replay

**Stato:** journal, export e replay implementati; blocchi baseline ripetuti ora
serializzati e rianalizzati nel replay; verifica CI e gate finale in corso.

1. [x] Definire `RunManifest` versionato con software commit, protocollo,
   host fingerprint privacy-safe fornito dal chiamante, sorgente, hardware/OS e
   configurazione.
2. [x] Scrivere letture contatore e osservazioni di baseline in journal JSONL
   append-only con hash chain; registrare il risultato versionato con riferimenti
   agli ID raw. Tutti i blocchi pre/post sono conservati, inclusi quelli della
   fase estesa; i campioni di potenza da contatore conservano le due letture
   sorgente. Restano anche i campi alias a blocco singolo per compatibilità.
3. [x] Implementare il replay offline delle letture di bordo e dei campioni
   counter-derived. I parametri effettivi di acquisizione e del protocollo sono
   serializzati; il replay riesegue l’analisi dei blocchi ripetuti pre/post, ricalcola
   gross/baseline/incremental joules e confronta le decisioni e i valori col
   risultato archiviato. I record precedenti senza configurazione restano
   leggibili ma consentono solo il replay aritmetico.
4. [x] Generare CSV v2 come export esplicito e versionato; il CSV storico non è
   usato come modello interno.

**Gate:** round-trip serializzato, hash verificati, duplicati rifiutati,
alterazione rilevata, ricalcolo dai raw, export CSV, timestamp UTC host accanto
ai tempi monotoni su EMI/RAPL e artefatti copiati con riferimenti hash verificati.
Il replay esclude le transazioni abortite; i file finali troncati non sono
riparati automaticamente. Dettagli:
`CANONICAL_STORAGE_V2.md`.

### Fase 4 — Validazione metrologica e provider aggiuntivi

**Stato:** supporto software iniziale implementato; prova fisica e provider
aggiuntivi ancora aperti.

1. [~] Aggiungere il confronto descrittivo di intervalli su boundary comune,
   con differenza firmata, offset temporale e propagazione esplicita
   dell’incertezza; nessuna soglia decisionale. La caratterizzazione EMI contro
   riferimento indipendente (risoluzione, intervallo, lag, identità, reset,
   bias, ripetibilità e incertezza) richiede ancora un wattmetro indipendente.
2. Aggiungere RAPL Linux con test di contratto e matrice delle zone incluse.
3. Aggiungere provider GPU solo con identità dispositivo e boundary non
   sovrapposti; mantenere distinte energia a contatore e integrazione di potenza.
4. Aggiungere system/external meter come domini distinti, evitando somme doppie.

**Gate:** report per hardware/provider e protocollo; nessuna affermazione di
accuratezza universale da una singola macchina o dai soli test software.
Dettagli del comparatore software: `SOURCE_VALIDATION_V2.md`.

### Fase 5 — Valutazione workload e reporting

**Stato:** contratto valutazione, join, intervalli Wilson per accuracy e
frontiera Pareto descrittiva implementati; adattatori dataset/scorer, intervalli
run-level e analisi appaiata ancora aperti.

1. [x] Definire `EvaluationRecord` autonomo con dataset/revisione/split,
   scorer/versione, output raw via artifact ID, astensioni, esclusioni e
   riferimenti di adjudication; storage append-only separato.
2. [x] Collegare qualità e misura soltanto tramite `(run_id, workload_id)`;
   l’acquisizione energetica non dipende dal giudice o dal punteggio.
3. [x] Produrre accuratezza con denominatori espliciti e intervalli di Wilson
   al 95% (incertezza binomiale per item); energia per richiesta e per risposta
   corretta. Le misure incomplete/invalid non entrano negli aggregati energetici;
   mantengono però l'evidenza diagnostica.
4. [x] Riportare conteggi validi/esclusi e frontiera Pareto descrittiva su
   accuratezza, copertura ed energia per corretta senza score composto arbitrario.
   ECPC con zero risposte corrette è esplicitamente indefinito.
5. [ ] Implementare confronto appaiato e bootstrap a cluster di task, con
   intervalli per differenze di accuracy/energia e trattamento esplicito dei
   bootstrap ECPC senza successi. La specifica metodologica è in
   `STATISTICAL_COMPARISON_V2.md`; il codice e i test sono ancora da realizzare.

**Gate:** replay completo da artefatti, controlli di eleggibilità e analisi
appaiata quando il disegno confronta modelli sugli stessi item.
Dettagli del contratto corrente: `EVALUATION_V2.md`.
Frontiera descrittiva: `PARETO_V2.md`.
Protocollo inferenziale pianificato: `STATISTICAL_COMPARISON_V2.md`.

### Fase 6 — Migrazione e adozione progressiva

**Stato:** non iniziata.

1. Mantenere il percorso legacy operativo mentre si confrontano output e boundary.
2. Migrare una funzione per volta dietro adapter/exporter e confrontare risultati
   su raw comuni.
3. Dichiarare ogni differenza con protocollo, motivo e dati coinvolti.
4. Spostare entry point e GUI alla nuova application API solo dopo i gate delle
   fasi 0–3.
5. Valutare rimozione o archiviazione legacy in un piano separato di retention.

**Gate:** equivalenza dove attesa o differenze spiegate; documentazione utenti e
rollback al percorso precedente fino all’adozione esplicita.

## 5. Modalità di esecuzione

Si lavora in ordine, una slice per volta. Ogni ticket ha un solo obiettivo,
modifica minima, test deterministici, controllo di regressione pertinente e un
commit autonomo. Il push avviene solo sul branch `architecture/rebuild-v2`.
Una fase passa a completata solo quando il suo gate è verificato; l’esito viene
riportato qui con commit e output osservabili. Non si iniziano fasi che dipendono
da un gate aperto.

## 6. Ordine immediato (aggiornato)

1. Implementare il modulo di confronto statistico appaiato definito in
   `STATISTICAL_COMPARISON_V2.md`, con test deterministici e seed riproducibile.
2. Integrare l'output nel reporting senza score composito; mantenere metriche,
   coverage, energia e qualità come dimensioni separate.
3. Eseguire CI sui commit del branch e registrare il risultato reale. Le prove
   EMI/RAPL, multi-sessione e con riferimento indipendente sono prove locali
   dell'utente e restano gate scientifici aperti.

Ogni voce che cambia codice deve avere test pertinenti e un commit concettualmente
unitario. I risultati hardware sono evidenza separata e non vengono simulati nei
test software. I push sono limitati al branch `architecture/rebuild-v2` fino a
una decisione esplicita di integrazione.

## 7. Criteri di completamento del progetto

- installazione e test deterministici riproducibili su Python 3.11–3.13;
- vertical slice EMI/workload che conserva raw, derivazioni, diagnostica ed errori;
- baseline session-matched pre/post usata solo quando qualificata;
- archiviazione canonica versionata e replay offline;
- provider validati separatamente per OS e boundary;
- qualità workload indipendente dalla misura e collegata tramite identificatori;
- validazione software, metrologica e scientifica dichiarata a livelli distinti;
- percorso legacy mantenuto o dismesso con decisione e tracciabilità.


## 8. Decisione progettuale — eleggibilità e protocollo statistico (2026-12-02)

La valutazione energetica non aggrega più misure incomplete o invalide. Una
misura parziale resta nel record per audit e diagnosi, ma non contribuisce a
energia totale, energia per richiesta o ECPC. Il Pareto rifiuta ECPC quando
accuracy scored è zero: un rapporto senza risposte corrette non ha denominatore.

La specifica `STATISTICAL_COMPARISON_V2.md` stabilisce il disegno appaiato per
confronti sul medesimo task set. Non è dichiarata implementata: il passo di
codice successivo è il bootstrap task-clustered, seguito da CI e verifica locale.
Questa distinzione evita di presentare una scelta documentata come una capacità
software già verificata.
