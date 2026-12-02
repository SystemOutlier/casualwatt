# Piano di implementazione — CasualWatt Architecture v2

**Stato:** piano operativo iniziale  
**Aggiornato:** 2 dicembre 2026  
**Branch di lavoro:** `architecture/rebuild-v2`  
**Baseline verificata:** `f55ae1ebfbe5e504711d5480c96b4b3bb56bdde9`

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
  nella struttura `metadata` del risultato;
- test deterministici per dominio, adapter, collector, analisi, coordinatore e
  servizio.

### Verifica della pipeline

La run CI `46883733123` sul commit `9be16ce` è conclusa con errore. Nel job
Python 3.11 lint e tutti i test v2 configurati passano (50 test); il self-test
legacy fallisce prima di avviarsi perché `cwEnergyModular/evaluator.py:774`
contiene un f-string che Python 3.11 non riesce a parsare (`f-string expression
part cannot include a backslash`). I job Python 3.12 e 3.13 sono stati cancellati
dalla successiva esecuzione concorrente durante il cleanup/installazione: non
sono esiti di test. Il cleanup segnala inoltre che `cpuepower` compare come
submodule senza URL corrispondente in `.gitmodules`; va verificato separatamente
dopo aver ristabilito un self-test riproducibile.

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

**Stato:** aperta; i test v2 passano, il self-test legacy mantiene la CI rossa.

1. Correggere il costrutto incompatibile con Python 3.11 in
   `cwEnergyModular/evaluator.py` mantenendo inalterata la semantica del testo.
2. Eseguire il self-test legacy e la suite v2 su Python 3.11, 3.12 e 3.13.
3. Tenere traccia dell’avviso di cleanup su `cpuepower`: l’indice contiene un
   gitlink, `.gitmodules` è assente e il clone locale del componente non ha un
   remote configurato. La destinazione del submodule non è quindi dimostrata;
   non aggiungere URL o convertire il gitlink per silenziare l’avviso.
4. Raccogliere una run CI completata e verde, non annullata dalla concorrenza.

**Gate:** self-test legacy e tutti i test v2 passano sulle tre versioni Python;
eventuali avvisi non bloccanti di cleanup sono registrati e non aggirati con
modifiche non supportate. Non modificare la logica scientifica in questa fase.

### Fase 1 — Contratto del risultato di sessione e gestione dei fallimenti

**Stato:** slice iniziale implementata; serve consolidamento dopo la Fase 0.

1. Rendere esplicito il risultato `BaselineSessionResult` nel risultato di
   misura invece di nascondere la provenienza completa in un dizionario
   `metadata` libero.
2. Conservare separatamente dati grezzi delle finestre, diagnostica del
   collector e analisi derivata; l’export JSON deve poterli ricostruire.
3. Definire stati ed esiti quando falliscono pre-acquisition, lettura contatore,
   workload, post-acquisition o observer; non perdere una finestra già acquisita
   e non restituire `complete` se la baseline manca o è instabile.
4. Specificare se `BaselineProvider` rimane per baseline già persistite, se è
   sostituito dal workflow per la misura session-matched, o se entrambi i modi
   sono supportati con provenienza distinta.

**Gate:** test di transizione e fault injection per ogni fase; nessun dato grezzo
acquisito viene scartato silenziosamente; baseline instabile mai sottratta.

### Fase 2 — Vertical slice EMI end-to-end

**Stato:** adapter e servizio presenti; orchestrazione di workload reale assente.

1. Aggiungere un adapter workload generico che definisce prepare, start,
   completion e cleanup senza trasferire ownership dei processi al profiler.
2. Integrare un observer di processo dietro `WorkloadObserver`; rappresentare
   chiaramente processi terminati, identità non disponibile e CPU-time mancante.
3. Comporre factory EMI + session workflow + workload + service in un entry point
   minimo, senza importare il runner legacy né il singleton globale.
4. Produrre un singolo record completo con run/session ID, configurazione,
   versione protocollo e provenienza della sorgente.

**Gate:** test end-to-end con fake deterministici; smoke test EMI su Windows
documentato come prova d’integrazione, separato da una prova metrologica.

### Fase 3 — Persistenza canonica e replay

**Stato:** non implementata.

1. Definire manifest versionato con software commit, schema, protocollo, sorgente,
   hardware/OS e configurazione del workload.
2. Scrivere osservazioni raw in journal append-only; memorizzare risultati derivati
   e riferimenti/hash agli artefatti.
3. Implementare lettura e replay offline delle osservazioni per rieseguire
   derivazioni senza sensore.
4. Generare CSV compatibile come export esplicito; non usare il CSV storico come
   modello interno.

**Gate:** round-trip, replay deterministico, hash verificati e nessuna mutazione
del raw da parte dell’analisi.

### Fase 4 — Validazione metrologica e provider aggiuntivi

**Stato:** da pianificare dopo la vertical slice EMI.

1. Caratterizzare EMI contro riferimento indipendente sullo stesso boundary:
   risoluzione, intervallo, lag, identità, reset, bias, ripetibilità e incertezza.
2. Aggiungere RAPL Linux con test di contratto e matrice delle zone incluse.
3. Aggiungere provider GPU solo con identità dispositivo e boundary non
   sovrapposti; mantenere distinte energia a contatore e integrazione di potenza.
4. Aggiungere system/external meter come domini distinti, evitando somme doppie.

**Gate:** report per hardware/provider e protocollo; nessuna affermazione di
accuratezza universale da una singola macchina o dai soli test software.

### Fase 5 — Valutazione workload e reporting

**Stato:** non collegata alla nuova slice.

1. Definire un contratto di valutazione autonomo con dataset, split, scorer,
   versione, output raw, astensioni, esclusioni e adjudication.
2. Collegare qualità e misura solo tramite ID; non far dipendere l’acquisizione
   energetica dal giudice o dal punteggio.
3. Produrre metriche preregistrate: gross/incremental/allocated J, latenza,
   throughput e costo per risposta corretta quando definito.
4. Riportare conteggi validi/esclusi, incertezza per item e per run, e frontiera
   Pareto senza score composto arbitrario.

**Gate:** replay completo da artefatti, controlli di eleggibilità e analisi
appaiata quando il disegno confronta modelli sugli stessi item.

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

## 6. Ordine immediato

1. Chiudere la Fase 0 correggendo il parse error Python 3.11 e chiarendo il
   warning del submodule.
2. Chiudere i contratti di errore della Fase 1, incluso il comportamento della
   sessione quando l’acquisizione post fallisce.
3. Implementare la Fase 2 come prima vertical slice concreta: un workload
   controllato, una sorgente EMI, una sessione, un risultato riproducibile.
4. Solo dopo passare a storage canonico e campagne hardware.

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
