Userò il percorso di analisi architetturale per ricostruire le catene energetiche reali, i loro ambiti e le evidenze verificabili, restando in sola lettura e senza toccare T3.6.

Ora delimito i moduli effettivi e le interfacce chiamate dal percorso di acquisizione; le evidenze saranno distinte da comportamenti dedotti e da dettagli da confermare sull’hardware.

La ricerca semantica automatica è scaduta; passo a letture mirate e separo in parallelo CPU, GPU e percorso di calcolo, senza sovrapporre le analisi.

L’analisi sarà limitata alle porzioni GPU dei moduli indicati e ai relativi test. Userò soltanto letture e ricerche nel codice, senza eseguire Git, test o codice, né modificare alcun file.

Procedo in sola lettura, limitandomi ai moduli e ai contratti indicati. Ricostruirò i passaggi con riferimenti `file:riga` e distinguerò esplicitamente valori misurati, attribuiti e non prodotti.

La ricerca sarà in sola lettura, limitata ai backend CPU, alle parti CPU/campionamento/baseline di `acquisition.py` e ai relativi test mirati. Non eseguirò Git né test, e non leggerò `calculation.py`, il runner o lo schema CSV.

Il passaggio centrale è già emerso: `calculation.py` produce un `LocalEnergyResult`, mentre l’export CSV accetta esclusivamente dizionari. Sto verificando ora i confini tra valori misurati e derivati, i sentinelli di indisponibilità e le divergenze tra contratti, schema e implementazione.

## Rapporto tecnico statico — sola lettura

Non sono stati eseguiti Git, test o codice di scrittura. `benchmark_v4.py`, i backend CPU/GPU e T3.6 sono esclusi. Di seguito i percorsi assoluti sono abbreviati per compattezza

- **CALC**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py`
- **ACQ**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py`
- **LOCAL**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/local_energy.py`
- **SESSION**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/energy_session.py`
- **CSV**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/casualwatt_csv_export.py`
- **PROV**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/core/contracts/acquisition.py`
- **GPU-P**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/core/contracts/gpu_sampler.py`
- **EC**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/core/contracts/energy_counter.py`
- **BASE**: `C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/core/models/energy.py`

### 1. Flusso sessione → provider → calcolo

`LOCAL` e `SESSION` sono soli re-export: la prima espone `LocalEnergyResult` e il profiler (`LOCAL:3-21`), la seconda importa dall’acquisizione sessione, adapter, campioni e contratti GPU (`SESSION:24-84`).

Il profiler crea `_EnergySessionAsProvider(lambda: SESSION)` (`CALC:776-777`). L’adapter risolve il singleton a ogni chiamata, non lo congela (`ACQ:1887-1891`), e inoltra

- campioni ed energia esatta (`ACQ:1893-1897`);
- bordi di misura, contatore e TTFT (`ACQ:1899-1906`);
- calibrazione e settling (`ACQ:1908-1912`);
- provenance del contatore (`ACQ:1970-1976`);
- stato idle, canale e identità GPU (`ACQ:1923-1968`).

`profile_window` riceve tempi, PID, delta CPU diretti, sottofinestre escluse, bordi e `baseline_pre_w` (`CALC:971-988`). L’ordine effettivo è: definizione della finestra (`:1024-1042`), esclusioni (`:1044-1059`), campioni (`:1090`), baseline e canale (`:1101-1137`), provenance grezza (`:1144-1158`), energia package (`:1165-1330`), baseline/attiva (`:1338-1355`), ripartizione TTFT (`:1357-1467`), quota CPU (`:1486-1681`), GPU (`:1683-1937`) e confine metodologico (`:1939-1996`).

**Limite di serializzazione:** il calcolo restituisce una dataclass (`CALC:1022,1995-1996`), mentre `export_results_csv` richiede `List[Dict]`, riempie le chiavi mancanti con celle vuote e ignora quelle extra (`CSV:290-310`). Nei moduli esaminati non esiste un adattatore `LocalEnergyResult → dict`: la popolazione effettiva del CSV dipende dal chiamante esterno e non è dimostrabile nel perimetro assegnato.

### 2. Baseline e durata

- La calibrazione **non è eseguita dal profilo**: `profile_window` non chiama `calibrate_idle` o `settle_idle`. Consuma soltanto `session.idle_power_w` oppure `baseline_pre_w` (`CALC:1101-1125`). La regola “tre finestre ≥30 s, mediana” è quindi delegata al provider/chiamante; il contratto `calibrate_idle` restituisce solo un float (`PROV:25-29`).
- Il modello `Baseline` contiene repliche, mediana, backend, timestamp e note (`BASE:21-34`), ma non è usato da CALC. Di conseguenza queste informazioni non vengono propagate automaticamente nella riga.
- La baseline energetica è calcolata come `P_idle * dt_W_s` (`CALC:1348-1349`) e l’attiva come `E_package - baseline`, conservando il segno (`:1353-1355`).
- `dt_W_s` preferisce i timestamp del contatore, poi il tempo monotono (`CALC:2065-2089`); `duration_s` viene allineato a `dt_W_s` (`:1061-1088`). La finestra CPU dichiarata può invece usare `t_cpu_mid` (`:1539-1548`).

**Criticità sulla baseline:**

1. Quando viene fornito `baseline_pre_w`, cambia la potenza ma **non** `idle_provenance`, letta prima dell’override (`CALC:1101-1125`). Una baseline valida può quindi risultare `active_valid=False` se la sessione dichiara `None`/`uncalibrated`; inversamente non è applicata alcuna validazione finita/positiva del valore passato.
2. L’adapter converte `idle_power_w=None` in `0.0` (`ACQ:1923-1925`), rendendo irraggiungibile nel percorso produzione il ramo esplicito `if idle_power_w is None` (`CALC:1113-1123`). La dichiarazione `uncalibrated` e la relativa nota dipendono interamente da `idle_provenance`.
3. Le esclusioni CPU sono sommate senza fusione (`CALC:1044-1057`); sovrapposizioni possono sottrarre due volte la stessa durata da `dt` e quindi dalla baseline. Il ramo GPU, invece, ritaglia e fonde le esclusioni (`CALC:254-278`).

### 3. Classificazione dei valori

| Grandezza | Produzione | Classificazione metrologica |
|---|---|---|
| `package_energy_j` | Delta diretto o lettura esatta; fallback dai campioni (`CALC:1165-1330`) | Misurata solo sul percorso `exact-counter`; derivata dai campioni su `samples-fallback` |
| `baseline_energy_j` | `P_idle * dt_W_s` (`:1348-1349`) | Derivata da baseline stimata e durata |
| `active_energy_j` | Package meno baseline (`:1353-1355`) | Energia netta derivata, non lettura diretta |
| `ollama_active_energy_j` | `active_energy_j * d_ollama/d_busy` (`:1611-1616`) | **Stima di attribuzione** |
| Quote TTFT | Ripartizione proporzionale del valore di riga (`:1395-1438`) | **Stima**, non due misure |
| `gpu_board_energy_j` | Delta contatore o integrale di potenza (`:846-891`) | Misurata nel ramo contatore; stimata nell’integrale |
| `gpu_energy_attributed_j` | Board meno idle GPU sullo stesso span (`:890-894`) | Netto whole-device derivato, non attribuzione al processo Ollama |
| `gpu_process_energy_j` | Solo se il protocollo opzionale restituisce valori per tutti i PID (`:930-968`) | Attribuzione informativa, mai sommata |
| `igpu_energy_j` | PP1 informativo (`:1907-1935`) | Misura informativa, mai aggiunta al package |

`ttft_available=True` attesta la presenza del bordo temporale, non la calcolabilità delle sei quote: queste possono restare `None` se una sottofinestra non è leggibile (`CALC:1365-1370,1395-1459`).

### 4. Token di metodo e provenance

- `energy_calculation_method` è copiato da `session.source_method` (`CALC:1127-1137`). CALC riconosce `emi-counter`, `pawnio-counter`, `rapl`, `energy-file`, `unavailable` e descrive i token storici `power-integration`, `librehardwaremonitor-energy`, `librehardwaremonitor` (`:1943-1980`). Il contratto CPU enumera i quattro canali correnti (`EC:65-68`).
- Tale token indica il canale **selezionato**, non necessariamente una lettura riuscita: una riga `unavailable` può mantenere `energy_calculation_method="emi-counter"`. Il successo è dato da `package_window_source`, `emi_edge_source` e `active_valid`.
- `package_window_source`: `exact-counter | samples-fallback | counter-invalid | unavailable` (`CALC:680-681,1171-1330`).
- `emi_edge_source`: `direct-ioctl | buffer-interp | samples-fallback | counter-invalid | unavailable` (`:767-768`).
- `edge_time_source`: `emi-counter-ts | python-monotonic | python-window` (`:762-763,2065-2089`).
- `gpu_attribution_method` usa `nvml-energy`, `nvml-energy-approximate`, `nvml-power-integral`, equivalenti AMD, oppure `unavailable (...)`; il ramo iGPU usa `igpu-included-in-package` (`CALC:571-613,846-899,1907-1937`).
- `gpu_idle_provenance` produce esclusivamente `calibrated | identity-unavailable | invalid-baseline | device-changed`, oppure stringa vuota (`:675-678,801-844`).
- `cpu_share_source`: `direct-edge | samples-fallback | not-computed-tree-changed | not-observable` (`:746-749,1573-1599`).
- `share_anomaly`: `d_busy=0 | d_busy>capacita' | d_ollama>d_busy` (`:664-666,1553-1570`).

### 5. Negative energy, contatore fermo, fallback e N/A

**CPU**

- Delta negativo ai bordi: conservato in `package_energy_j`, finestra `counter-invalid`, nessun fallback (`CALC:1171-1182`).
- Timestamp del registro fermo o regressivo: delta conservato ma invalidato, nessun fallback (`:1194-1208`). Timestamp assente non rende decidibile il fermo.
- Delta negativo sul percorso esatto a campioni: conservato e invalidato (`:1261-1270`).
- Fallback ai campioni: somma firmata dei delta (`:1294-1320`), ma **non rileva esplicitamente reset/negativi interni**; un reset seguito da ripresa può produrre un totale positivo senza anomalia.
- Nessun campione: `package_energy_j=0.0`, `package_window_source="unavailable"`, `active_valid=False` (`:1321-1330,1473-1478`). Lo zero è quindi un sentinella, non una misura.

**GPU**

- Delta negativo o finestra non valida → integrale di potenza, mai clamp a zero (`CALC:131-170,218-232,571-613`).
- Timestamp device AMD fermo → contatore rifiutato e integrale; zero con timestamp avanzante è accettato come zero legittimo (`:214-232`).
- Energia GPU netta negativa dopo baseline resta firmata (`:890-909`).
- Processo non disponibile: il campo resta `None`; la ragione è soltanto in `notes` (`:930-968`). Nel CSV diventa cella vuota, non il letterale `N/A`.
- GPU disponibile ma senza metodo energetico: `gpu_available=True`, metodo `unavailable`, mentre board/attribuito restano ai valori predefiniti `0.0` (`:791,856-862`).

### 6. Doppio conteggio

Il livello di calcolo evita esplicitamente

- quota CPU sulla capacità dopo aver già sottratto la baseline: usa `d_ollama/d_busy` (`CALC:12-24`);
- moltiplicazione GPU per utilizzo: è solo diagnostico (`:69-74,883-899`);
- somma tra energia GPU per processo e whole-device (`:930-959`);
- aggiunta dell’iGPU già inclusa nel package (`:75-79,1907-1935`).

Non è invece presente in CALC il calcolo di `local_energy_j` o `end_to_end_energy_j`: l’assenza di doppio conteggio nell’aggregato finale non è verificabile senza il chiamante escluso.

### 7. Divergenze tra schema, documentazione e codice

1. **Vocabolario GPU stantio:** lo schema dichiara `gpu_idle_provenance` come `calibrated|missing` (`CSV:81-82`), mentre il codice non produce mai `missing` e usa gli altri quattro token (`CALC:675-678,822-844`).
2. **Campi “raw” duplicati:** `package_energy_j` e `package_energy_raw_j` sono assegnati allo stesso valore (`CALC:1336-1337`); lo stesso accade per `active_energy_j/raw` (`:1353-1355`) e GPU attribuita/raw (`:891-894`). Il commento che presenta `package_energy_raw_j` come privo del clamp di `package_energy_j` è quindi stantio (`:643-645`).
3. **Contratto provider non allineato:** `package_energy_exact_between` è dichiarata a due argomenti (`PROV:20`) ma adapter e calcolo usano anche `exclude_windows` (`ACQ:1896-1897`; `CALC:1244,1374-1381`). Anche `read_igpu_energy_j` è dichiarata a due argomenti (`PROV:32`), mentre il ramo legacy ne passa tre (`CALC:1915-1919`).
4. **Inversione di dipendenza:** `PROV` importa `SystemSample` da `energy.energy_session` (`PROV:10-12`), cioè dal re-export, contrariamente al principio documentato in `core/contracts/sampler.py:7-12`.
5. **Diagnostica GPU perduta:** `IntegrationResult` espone copertura, segmenti e interpolazioni (`GPU-P:127-141`), ma `_select_gpu_method` restituisce solo token, energia, span e nota (`CALC:602-613`); questi dati non finiscono nel risultato/CSV.
6. **Utilizzo GPU inventato quando manca:** in assenza di campioni validi `gpu_utilization_share` diventa `1.0`, cioè 100% (`CALC:883-892`).
7. **Validità CPU non robusta:** manca un controllo esplicito di finitezza nei delta CPU (`CALC:2009-2019,2092-2112`). Un `NaN` può innescare silenziosamente il fallback; un `inf` può essere accettato come `exact-counter`.
8. **Percorso `worker_exit_in_window`:** dopo aver calcolato `ollama_active_energy_j`, il ramo storico pone `cpu_time_share_valid=False` ma non azzera l’energia attribuita (`CALC:1611-1616,1629-1635`). Il valore può dunque restare numerico nonostante la quota sia dichiarata non utilizzabile.
9. **Campi schema non prodotti da CALC:** aggregati `local_energy_j/end_to_end_energy_j` (`CSV:43-46`), repliche/budget/post-baseline (`:148-152`), dati del giudice (`:159-165`) e `token_provenance` (`:204-206`). Possono essere aggiunti dal chiamante, ma non dal profilo.
10. **Validazione CSV soltanto strutturale:** `validate_csv` verifica la presenza delle colonne, non finitezza, coerenza energetica o provenance (`CSV:336-345`). Inoltre `ensure_header` può riscrivere integralmente il file in migrazione o dopo un errore di lettura (`:258-287`), quindi non è rigorosamente append-safe in tutti i casi.

Agent 'general-purpose' failed. Error: Model 'inherit' is unavailable.

Agent 'general-purpose' failed. Error: Model 'inherit' is unavailable.

Due delegazioni parallele non sono partite per indisponibilità del motore; proseguo direttamente sulle fonti CPU/GPU e sul runner, mentre il percorso di calcolo e schema è già stato ricostruito.

La verifica diretta conferma i confini di misura; sto completando il controllo di temporizzazione, attribuzione e aggregazione per distinguere le grandezze effettivamente misurate da quelle stimate.

La verifica diretta conferma i confini di misura; sto completando il controllo di temporizzazione, attribuzione e aggregazione per distinguere le grandezze effettivamente misurate da quelle stimate.

L’analisi conferma che il prodotto energetico locale è un aggregato attribuito CPU più GPU, non una misura dell’intero sistema; verifico ora i valori di configurazione e il percorso di finalizzazione del record.

L’analisi conferma che il prodotto energetico locale è un aggregato attribuito CPU più GPU, non una misura dell’intero sistema; verifico ora i valori di configurazione e il percorso di finalizzazione del record.

Il controllo del record finale ha evidenziato un punto critico: il ramo v4 somma direttamente CPU attribuita e GPU senza richiamare il filtro `_attributed_local_energy`, quindi i flag di validità non proteggono automaticamente `local_energy_j`. Verifico anche lo strumento wattmetro esistente e la coerenza delle esclusioni.

Lo strumento wattmetro presente è un prototipo diagnostico, non un riferimento già validato: confronta ingresso AC e package CPU, usa finestre non rigidamente comuni e non implementa tutti i criteri dichiarati. Completo la ricostruzione delle cadenze effettive e dei campi disponibili per il dataset T4.0.

Le letture mostrano che l’aggregato v4 somma direttamente due componenti e non applica il filtro di validità presente nel percorso unificato: questo è il primo blocco da risolvere prima di trattare `local_energy_j` come risultato metrologico. Verifico ora soltanto gli ultimi contratti e punti di esportazione, senza toccare i file del percorso T3.6.

Sto verificando gli ancoraggi finali dei due blocchi più importanti — aggregazione v4 e calibrazione GPU — prima di consegnare il rapporto in otto sezioni.

# CasualWatt — valutazione tecnica preliminare per T4.0

**Statuto dell’analisi.** La valutazione è stata condotta in sola lettura sul codice presente nel repository. Non sono stati modificati o creati file, non sono state eseguite operazioni Git, test, script di produzione, misure fisiche o esperimenti. Non sono state interferite con le attività T3.6. Le evidenze hardware disponibili in questa sessione sono quindi limitate al codice e ai documenti tracciati: **disponibilità, accuratezza e riproducibilità dei canali sull’hardware reale restano da verificare**.

La distinzione adottata è la seguente

- **[I]** implementato nel codice;
- **[V]** esercitato su hardware reale con esito registrato;
- **[P]** proposto, non implementato;
- **[A]** non disponibile o non verificato.

Nessun canale è qui promosso a **[V]** sulla base dei soli test sintetici.

---

## 1. Architettura energetica effettiva

### 1.1 Percorso generale del numero

Il codice separa tre operazioni che non devono essere confuse

```text
canale di dominio
    M1: contatore cumulativo
    M2: potenza integrata
              |
              v
energia del dominio nella finestra
              |
              v
sottrazione della baseline idle
              |
              v
energia attiva del dominio
              |
              +--> CPU: quota temporale al processo Ollama, M3
              |
              +--> GPU: valore whole-device, non quota per processo
```

Per la CPU, il percorso implementato è

\[
E_{\text{package}} = E_{\text{contatore, fine}} -
                     E_{\text{contatore, inizio}}
\]

\[
E_{\text{active}} = E_{\text{package}} - P_{\text{idle}} dt_W
\]

\[
s_{\text{CPU}} = \frac{d_{\text{Ollama}}}{d_{\text{busy}}}
\]

\[
E_{\text{Ollama}} = E_{\text{active}} s_{\text{CPU}}
\]

La quota \(s_{\text{CPU}}\) assume che il tempo CPU sia un proxy della quota di energia attiva. È un’attribuzione, non una misura del consumo del processo. I relativi campi e flag sono prodotti in [calculation.py:1469-1634](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L1469).

### 1.2 CPU package

#### Windows: catena effettiva

La selezione avviene in [acquisition.py:124-139](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L124)

1. `CW_ENERGY_FILE`, se presente e utilizzabile;
2. EMI;
3. PawnIO;
4. `unavailable`.

`CW_ENERGY_FILE` non è un sensore: è un override che legge un valore numerico esterno come energia cumulativa. Il suo utilizzo deve essere escluso dalla validazione metrologica ordinaria attraverso `external_counter=True`.

| Canale | API e unità effettiva | Dominio e tipo | Temporale | Limiti principali |
|---|---|---|---|---|
| EMI | IOCTL EMI; energia cumulativa in pWh, convertita in J con \(1\ \mathrm{pWh}=3{,}6\times10^{-9}\ \mathrm{J}\) | Package CPU, M1 | Thread dedicato con attesa target 0,05 s; timestamp del registro in unità da 100 ns | Metadati e canale PKG devono essere riconosciuti; il timestamp non implica una risoluzione fisica di 100 ns; reset/wrap e validità del bordo sono distinti |
| PawnIO | Registro MSR package tramite driver PawnIO; quantum derivato dal registro delle unità | Package CPU, M1 alternativo a EMI | Thread dedicato con attesa target 0,05 s; nessun timestamp del contatore | Richiede servizio, driver, firma e privilegi adeguati; un reset senza wrap può lasciare il cumulato invariato |
| `energy-file` | File numerico interpretato come energia cumulativa | Dominio dichiarato dal chiamante, M1 esterno | Base fissata all’avvio | Non è un canale indipendente del repository; unità, dominio e provenienza dipendono dal file esterno |

Ancoraggi

- cadenza del thread EMI/PawnIO: [acquisition.py:102-115](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L102) e [acquisition.py:205-258](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L205);
- letture cumulative, domini e timestamp EMI: [emi_backend.py:526-624](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/emi_backend.py#L526);
- quantum e gestione reset PawnIO: [pawnio_backend.py:503-604](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/pawnio_backend.py#L503).

EMI e PawnIO non vanno sommati: sono percorsi alternativi dello stesso dominio package.

#### Linux: RAPL

Il backend enumera `/sys/class/powercap`, seleziona soltanto le zone il cui nome comincia con `package-`, deduplica le zone omonime e legge `energy_uj`. PSYS, DRAM e le zone core non vengono aggiunte al package. Una zona inaffidabile produce `None`, non una somma parziale.

Il riporto viene ricostruito soltanto se `max_energy_range_uj` è leggibile. La potenza `read_power_w()` è derivata da \(\Delta E/\Delta t\): il canale resta M1, anche quando ne viene derivata una potenza.

Ancoraggi

- selezione delle zone: [rapl_backend.py:128-183](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/rapl_backend.py#L128);
- lettura cumulativa e wrap: [rapl_backend.py:190-228](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/rapl_backend.py#L190);
- potenza e finestra idle: [rapl_backend.py:230-299](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/rapl_backend.py#L230).

RAPL non viene letto direttamente da `read_counter_edge()`: nella finestra di richiesta può quindi ricorrere al fallback sui campioni generali.

### 1.3 Campionamento generale e bordi

Il loop generale ha intervallo configurato di 0,5 s; il loop EMI/PawnIO ha attesa target di 0,05 s. Questi sono intervalli richiesti dal software, non frequenze fisiche misurate sull’hardware.

`_record_once()` legge package CPU, potenza GPU e contatore GPU nello stesso campione e li registra nell’adapter GPU. La history GPU è quindi alimentata dal loop generale, non da letture dedicate ai bordi della richiesta. L’adapter non acquisisce direttamente hardware e non integra energia: normalizza e conserva le osservazioni della sessione.

Ancoraggi

- loop generale: [acquisition.py:1137-1145](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1137);
- registrazione del campione congiunto: [acquisition.py:1314-1353](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1314);
- adapter GPU: [gpu_sampler.py:144-238](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/gpu_sampler.py#L144).

I bordi CPU diretti sono disponibili per EMI e PawnIO attraverso `read_counter_edge()` e `read_measurement_edge()`. Il tempo monotono governa le durate; l’orario UTC è conservato per tracciabilità. `edge_spread_s` registra lo spread delle letture ai bordi.

### 1.4 GPU NVIDIA

Il monitor NVML

- apre il device selezionato;
- legge UUID, nome e PCIe Bus ID;
- sonda `nvmlDeviceGetTotalEnergyConsumption`;
- legge `nvmlDeviceGetPowerUsage` in mW e la converte in W;
- legge `nvmlDeviceGetUtilizationRates`.

`nvmlDeviceGetTotalEnergyConsumption` restituisce energia cumulativa in mJ: è M1. La potenza NVML è M2 se integrata. Non viene esposto un timestamp device del contatore energetico.

La selezione segue argomento esplicito, `CW_GPU_INDEX`, quindi selezione non dichiarata. Un indice richiesto fuori intervallo è un errore e non apre la GPU 0.

Ancoraggi

- apertura, identità e contatore: [acquisition.py:744-830](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L744);
- selezione del device: [acquisition.py:1030-1084](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1030).

**Limite di attribuzione:** `nvmlDeviceGetProcessUtilization` non costituisce attualmente una via producibile di energia per processo. Il codice può incontrare campioni senza durata utilizzabile e `_last_window_board_active_j` non viene assegnato da alcun percorso. Il valore per processo resta quindi informativo o N/A, mai sostituisce l’energia whole-device.

### 1.5 GPU AMD

Il monitor AMD SMI

- enumera i processor handle;
- legge identità, UUID e BDF;
- usa `amdsmi_get_energy_count`;
- converte l’accumulatore con la risoluzione fornita dall’API

\[
E_{\mathrm{mJ}} =
\text{energy\_accumulator}\times
\text{counter\_resolution}_{\mu J}/1000
\]

- conserva il timestamp device;
- legge la potenza cercando, nell’ordine, `socket_power`, `current_socket_power` e `average_socket_power`;
- legge `gfx_activity`.

Il contatore è M1; la potenza è M2. Il timestamp device è un controllo di avanzamento, non una durata. Una risoluzione nulla o un accumulatore assente disabilitano il contatore.

Ancoraggi: [acquisition.py:901-1018](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L901).

Il campo `gpu_board_energy_j` non deve essere interpretato automaticamente come consumo AC dell’intero sistema. La copertura fisica esatta del contatore e della potenza AMD SMI deve essere confermata sul modello hardware e sulla versione dell’API.

### 1.6 Selettore GPU e baseline

Il selettore preferisce il contatore cumulativo quando disponibile e senza sottofinestre escluse; altrimenti usa l’integrale di potenza. Le letture del contatore devono racchiudere la finestra e rispettano classi `standard`, `approximate` o `invalid`.

L’integrazione

- fonde le esclusioni;
- conserva i campioni invalidi nella sequenza;
- interpola soltanto entro i limiti previsti;
- usa il trapezio;
- valuta copertura, gap e segmenti.

Tuttavia, la diagnostica strutturata dell’integrazione non viene propagata integralmente nel record finale.

Ancoraggi

- classificazione delle letture: [calculation.py:131-232](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L131);
- integrazione: [calculation.py:449-552](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L449);
- selettore: [calculation.py:571-613](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L571);
- baseline e risultato GPU: [calculation.py:779-968](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L779).

La baseline GPU richiede monitor disponibile, contatore cumulativo, tre finestre con pavimento di 30 s e identità stabile prima e dopo la calibrazione. In assenza di baseline valida, il codice sottrae zero e conserva una sovrastima dichiarata tramite `gpu_idle_provenance`.

### 1.7 Baseline CPU, settling e sequenza v4

La baseline CPU è la mediana di tre finestre. `calibrate_idle()` applica un pavimento di 30 s; il runner v4 richiede 30 s. La baseline post è diagnostica e non viene sottratta.

Il settling cerca due finestre CPU consecutive e, quando presente, due finestre GPU. Il timeout restituisce assenza di stabilizzazione, senza trasformare automaticamente il blocco in errore bloccante.

Ancoraggi

- settling: [acquisition.py:1635-1684](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1635);
- calibrazione CPU: [acquisition.py:1686-1743](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1686);
- calibrazione GPU: [acquisition.py:1745-1811](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1745);
- sequenza del blocco: [benchmark_v4.py:1874-1916](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_v4.py#L1874).

### 1.8 Significato dell’aggregato locale

Il runner v4 calcola

```python
local_j = (local.ollama_active_energy_j
           + local.gpu_energy_attributed_j)
```

in [benchmark_v4.py:2040-2042](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_v4.py#L2040).

L’aggregato combina quindi

1. una stima CPU attribuita al processo Ollama;
2. un valore GPU whole-device al netto idle.

Non è una misura diretta per processo e non è una misura dell’intero sistema. Nel percorso locale, rete e cloud sono posti a zero per confine; conseguentemente `end_to_end_energy_j` può coincidere con `local_energy_j`, ma il nome non deve far dedurre una copertura whole-system.

Restano esclusi, salvo implementazioni esterne non presenti nel percorso analizzato, almeno DRAM non inclusa nel package, motherboard, alimentatore, ventole, periferiche e perdite di conversione.

---

## 2. Matrice di validabilità

### 2.1 Criteri

Si distinguono tre evidenze

- **coerenza software**: conversioni, controlli, fixture, integrazione e comportamento deterministico;
- **confronto fra software**: parser, unità, allineamento temporale e implementazioni diverse;
- **validazione fisica**: riferimento indipendente, calibrato e tracciabile sullo stesso dominio e sulla stessa finestra.

I gate sono

- **G0**: interfaccia disponibile;
- **G1**: unità, dominio e conversione verificati;
- **G2**: integrità della finestra, monotonia, reset, wrap e copertura;
- **G3**: confine fisico e assenza di doppio conteggio;
- **G4**: confronto con riferimento fisico indipendente.

G0–G3 riguardano l’utilizzabilità del canale. G4 riguarda la possibilità di chiamarlo “validato”.

### 2.2 Matrice

| Dominio | Coerenza software dimostrabile dal codice | Confronto fra software | Che cosa servirebbe per G4 | Stato attuale |
|---|---|---|---|---|
| Windows CPU package — EMI | Conversioni pWh→J, metadati, canale PKG, timestamp, bordi e fallback | EMI contro PawnIO/SRUM può verificare parser e implementazione, non indipendenza fisica | Riferimento calibrato sullo stesso package o catena metrologica documentata dalle rail di alimentazione al package | [I]; G4 [A] |
| Windows CPU package — PawnIO | Quantum, firma, privilegi, wrap e reset | Utile contro EMI, ma non evidenza indipendente | Come per EMI; inoltre occorre verificare reset senza timestamp | [I]; G4 [A] |
| Linux CPU package — RAPL | Enumerazione zone, deduplicazione, wrap e assenza di somma parziale | Altri lettori powercap possono verificare parsing e selezione | Riferimento indipendente sullo stesso package o catena rail documentata | [I]; hardware [A] in questa sessione |
| NVIDIA GPU | NVML, mJ→J, mW→W, identità e selezione device | `nvidia-smi` o altri lettori NVML condividono generalmente la stessa interfaccia | Riferimento calibrato sul dominio GPU/board dichiarato e sulla stessa finestra | [I]; hardware e G4 [A] |
| AMD GPU | AMD SMI, risoluzione accumulatore, timestamp e potenza | Altri client AMD SMI non costituiscono automaticamente un riferimento indipendente | Riferimento calibrato sul dominio effettivo di `energy_count` e della potenza selezionata | [I]; versione API, hardware e G4 [A] |
| Intero sistema | Nel codice non esiste un percorso whole-system completo | CodeCarbon, EnergiBridge o stime non sono ground truth | Wattmetro AC/DC calibrato sul confine dichiarato, con misura anche delle componenti escluse | Canale whole-system [A] |

### 2.3 Conseguenze metodologiche

1. **Due letture dello stesso registro non sono due validazioni.** Un accordo perfetto può confermare soltanto che due implementazioni leggono coerentemente lo stesso contatore.
2. **Un wattmetro AC non valida automaticamente il package CPU.** Misura un confine differente, che include perdite e altri componenti.
3. **Un wattmetro DC sulle rail non vale senza una catena di misura documentata.** Devono essere note tensioni, correnti, canali, intervalli e perdite non coperte.
4. **I test con monitor finti dimostrano logica software.** Non dimostrano accuratezza, deriva termica o riproducibilità hardware.
5. **La disponibilità del canale non prova il successo della singola finestra.** Metodo selezionato, lettura riuscita, numero valido e validazione fisica sono stati distinti.

---

## 3. Protocollo sperimentale proposto

Il protocollo seguente è una proposta per T4.0. Non è stato eseguito e non modifica il protocollo corrente.

### 3.1 Obiettivi e preregistrazione

Prima di acquisire dati devono essere fissati

- dominio e confine di ciascun canale;
- riferimento fisico, modello, numero di serie, calibrazione e incertezza dichiarata;
- versione di driver, sistema operativo, backend e software;
- identità CPU/GPU e dispositivo selezionato;
- definizione di finestra valida;
- carichi di lavoro e relativa quantità di lavoro;
- ordine delle condizioni e seme di randomizzazione;
- criterio statistico di accettazione o, in sua assenza, obiettivo di stima dell’incertezza.

Il criterio di accuratezza non deve essere scelto dopo aver osservato i risultati.

### 3.2 Fasi e durate

| Fase | Durata proposta | Ripetizioni | Motivazione |
|---|---:|---:|---|
| Preflight e identità | Prima di ogni sessione | Una verifica per sessione | Evita di attribuire la misura a un device o a un driver diversi |
| Assestamento termico e del sistema | Fino a condizione stazionaria predefinita; non usata nei dati | Una per condizione | Separa transitori e deriva dalle misure stazionarie |
| Baseline CPU | 3 finestre da 30 s, come da protocollo corrente | 3 per blocco/sessione | Coerente con la baseline esistente e sufficiente a stimare ripetibilità, non varianza a \(n=3\) |
| Baseline GPU | 3 finestre da 30 s, esplicitamente invocate | 3 per device/sessione | Allinea la GPU al trattamento della CPU e verifica l’identità |
| Carico CPU controllato | Finestre stazionarie di almeno 300 s per livello | 3 repliche iniziali; numero finale dal pilota | Riduce il contributo del rumore e permette di stimare la varianza prima del dimensionamento |
| Carico GPU controllato | Finestre stazionarie di almeno 300 s per livello | 3 repliche iniziali; numero finale dal pilota | Come sopra; il carico deve essere descritto da lavoro misurabile, non soltanto percentuale |
| Carico CPU+GPU | Finestre stazionarie di almeno 300 s | 3 repliche iniziali | Verifica interazione e non-additività |
| Inferenza LLM | Durate naturali delle richieste; nessun padding | 3 richieste per blocco, già previste da `M_REQUESTS=3`; blocchi/task dal pilota | L’unità statistica è il task; le richieste ripetute non creano indipendenza |
| Post-baseline | 3 finestre da 30 s | 3 | Diagnostica di deriva; non usata per correggere retroattivamente la baseline |

I 300 s non sono una soglia di accuratezza: sono una durata iniziale per caratterizzare rumore e deriva. La durata definitiva deve essere rivalutata in base all’incertezza ottenuta nel pilota.

### 3.3 Carichi controllati

Per la CPU è preferibile un carico con lavoro deterministico e misurabile, per esempio un kernel a operazioni fisse o un numero dichiarato di iterazioni. La sola percentuale di utilizzo non descrive il carico.

Per la GPU è preferito un kernel di calcolo con dimensioni, precisione, numero di iterazioni e dispositivo dichiarati. Devono essere registrati

- lavoro eseguito;
- clock e stato termico osservabili;
- utilizzo come diagnostica;
- eventuali limiti di potenza o throttling;
- processi concorrenti.

L’ordine delle condizioni deve essere bilanciato o randomizzato per separare il carico dalla deriva temporale.

### 3.4 Finestre comuni con il riferimento

Il riferimento deve produrre energia o potenza integrata sulla stessa finestra \([t_0,t_1]\). Devono essere registrati

- istanti di inizio e fine di entrambe le catene;
- incertezza di sincronizzazione;
- eventuale latenza di trigger;
- campioni mancanti;
- reset o overflow;
- intervallo effettivamente coperto.

Una media aritmetica di campioni di potenza non equivale necessariamente all’integrale della finestra. Se il riferimento non può allineare la finestra, il confronto deve essere classificato come approssimativo.

### 3.5 Inferenza LLM e separazione delle fasi

La sequenza proposta è

1. **caricamento a freddo**, solo se costituisce un obiettivo sperimentale distinto;
2. **warm-up non misurato**, con criteri di stazionarietà fissati prima del run;
3. **richiesta misurata**;
4. **eventuale scarico o attesa controllata**, dichiarata.

Il codice esistente esegue già due warm-up e conserva i conteggi del motore, ma la convergenza osservata dipende soprattutto dalle durate. Non dimostra da sola stabilità energetica o termica. La residenza è verificata tramite `/api/ps`; non è però riverificata prima di ogni blocco.

Ancoraggi: [machine_state.py:150-180](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/machine_state.py#L150) e [benchmark_v4.py:2725-2732](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_v4.py#L2725).

Per TTFT, prompt processing e generazione

- i valori `*_ttft_j` e `*_generation_j` attuali sono **ripartizioni** dell’energia di riga;
- il bordo TTFT viene letto dopo la fine dello streaming, non nell’istante del primo token;
- non esiste una separazione energetica GPU fra le due fasi.

Pertanto T4.0 può validare l’energia totale della richiesta, ma non può dichiarare validata la separazione TTFT/generazione senza una finestra fisica indipendente o una strumentazione temporale adeguata. Il bordo post-streaming è in [benchmark_v4.py:1950](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_v4.py#L1950).

### 3.6 Dimensionamento delle repliche

Il numero finale di repliche deve derivare dalla varianza pilota e dalla precisione richiesta

\[
n \geq
\left(
\frac{z_{1-\alpha/2}s}{u_{\text{target}}}
\right)^2
\]

dove \(u_{\text{target}}\) è la semiampiezza o l’errore massimo accettabile per l’uso previsto. Se le osservazioni sono clusterizzati per task, serve un correttivo per l’effetto di cluster

\[
n_{\text{eff}} \approx \frac{n}{D}
\]

con \(D\) stimato dai dati pilota. Il numero iniziale di tre repliche serve a stimare \(s\), non a fissare un intervallo conclusivo.

### 3.7 Regole di arresto

Una sessione deve essere sospesa o marcata non valida quando

- cambia l’identità del device;
- il contatore non avanza in modo interpretabile;
- compaiono reset o wrap non ricostruibili;
- la finestra non è coperta;
- la baseline non è riproducibile secondo il criterio preregistrato;
- intervengono throttling, sospensione o cambio di alimentazione;
- il carico di fondo non rispetta la condizione dichiarata;
- il riferimento perde sincronizzazione o calibrazione.

Il codice esistente tratta alcuni di questi eventi come flag o warning. T4.0 deve preregistrare quali siano diagnostici e quali invalidino la finestra.

---

## 4. Dataset e struttura dei dati

### 4.1 Dati esistenti

Lo schema delle righe è definito in [casualwatt_csv_export.py:17-209](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/casualwatt_csv_export.py#L17). I riepiloghi di blocco e punto sono definiti rispettivamente alle righe 217-232 e 234-242.

Per T4.0 sono indispensabili almeno

- identità di run, sessione, blocco, punto e richiesta;
- tempi UTC e monotoni;
- `duration_s` e `dt_W_s`;
- canale e metodo;
- valori grezzi e valori derivati;
- baseline e repliche;
- flag di validità CPU;
- metodo, baseline e valori grezzi GPU;
- provenienza dei token;
- note e cause di invalidazione.

Campi particolarmente importanti sono

```text
package_window_source
active_valid
cpu_time_share_valid
engine_tree_changed
worker_exit_in_window
share_anomaly
gpu_attribution_method
gpu_idle_provenance
gpu_energy_attributed_raw_j
energy_calculation_method
emi_edge_source
external_counter
dt_W_s
edge_spread_s
```

### 4.2 Regole di filtro

Non si deve presumere che un valore numerico sia una misura valida.

Per la CPU

- `active_valid=True` è necessario per utilizzare l’energia attiva;
- `cpu_time_share_valid=True` è necessario per utilizzare la quota Ollama;
- `package_window_source=unavailable` non è una misura fisica zero;
- `energy_calculation_method` indica il canale selezionato, non il successo della singola finestra.

Per la GPU

- occorre verificare metodo, copertura della finestra, provenienza idle e disponibilità;
- `gpu_idle_provenance=identity-unavailable` indica baseline non utilizzabile;
- `gpu_energy_attributed_j` è whole-device al netto idle, non energia del processo;
- in assenza di campioni validi, `gpu_utilization_share` può valere 1,0 per convenzione diagnostica.

Non esiste un flag GPU equivalente ad `active_valid`: la validità va ricostruita da più campi e note.

### 4.3 Dataset aggiuntivo proposto

Senza modificare lo schema P5, T4.0 dovrebbe affiancare al CSV un dataset di validazione separato

| Tabella | Contenuto |
|---|---|
| `run_manifest` | Versioni, driver, commit del codice, identità hardware, condizioni ambientali |
| `device_inventory` | CPU, package, GPU, vendor, UUID/BDF, indice selezionato |
| `raw_acquisition` | Campioni grezzi con timestamp, unità, dominio, validità e motivo di esclusione |
| `reference_readings` | Letture del riferimento, timestamp, calibrazione e intervallo coperto |
| `aligned_pairs` | Coppie CasualWatt–riferimento sulla stessa finestra |
| `quality_decisions` | Esito G0–G4, cause, revisore e momento della decisione |
| `statistical_results` | Stime, intervalli, bootstrap, budget d’incertezza e seed |

Il file CSV conserva il risultato di produzione; il dataset aggiuntivo conserva l’evidenza necessaria a verificarlo. I due insiemi devono essere collegati da `run_id`, `block_id` e identificativi stabili della finestra.

---

## 5. Analisi statistica

### 5.1 Errori appaiati

Per ogni finestra \(i\), sullo stesso dominio

\[
e_i = E_{\mathrm{CasualWatt},i} - E_{\mathrm{rif},i}
\]

\[
e_{\mathrm{rel},i} =
\frac{e_i}{E_{\mathrm{rif},i}}
\]

L’errore relativo non deve essere calcolato senza una regola per denominatori nulli o vicini a zero. Le finestre non valide non diventano zeri.

### 5.2 Stime richieste

Per condizione di carico

- errore assoluto medio e intervallo di confidenza;
- bias firmato;
- errore relativo medio e distribuzione;
- RMSE

\[
\mathrm{RMSE} =
\sqrt{\frac{1}{n}\sum_i e_i^2}
\]

- deviazione standard di ripetibilità;
- coefficiente di variazione, soltanto con media non nulla e significato fisico definito;
- numero efficace di repliche;
- limiti di accordo, se giustificati dalla distribuzione delle differenze.

I limiti di accordo descrivano la concordanza fra strumenti; non sono automaticamente una soglia di accuratezza.

### 5.3 Bias e deriva

Il bias deve essere stimato separatamente per

- condizione di carico;
- dominio;
- dispositivo;
- sessione;
- periodo termico.

La baseline post serve a diagnosticare la deriva, non a correggere retroattivamente la baseline pre. Una prova con deriva dominante è inconclusiva, non “costo nullo”.

### 5.4 Budget d’incertezza

Per una grandezza derivata

\[
u_c^2 =
\sum_i
\left(\frac{\partial f}{\partial x_i}\right)^2u_i^2
+
2\sum_{i<j}
\frac{\partial f}{\partial x_i}
\frac{\partial f}{\partial x_j}
\operatorname{cov}(x_i,x_j)
\]

I contributi da dichiarare sono almeno

1. incertezza del riferimento e calibrazione;
2. sincronizzazione temporale;
3. risoluzione e quantizzazione;
4. letture mancanti e interpolazione;
5. stima della baseline;
6. durata della finestra;
7. reset/wrap;
8. incertezza del carico;
9. attribuzione CPU tempo→energia;
10. modello di combinazione CPU+GPU.

L’incertezza dell’attribuzione M3 deve essere separata dall’incertezza di misura M1/M2: non va nascosta dentro una generica deviazione standard.

### 5.5 Unità statistica nei benchmark LLM

La richiesta ripetuta sullo stesso task non è un’osservazione indipendente. L’unità statistica è il task.

Per accuratezza ed energia per task

- bootstrap a cluster sui task;
- seed preregistrato;
- numero di task distinti dichiarato;
- task esclusi contati e motivati.

Il codice esistente adotta già bootstrap a livello di task con 2000 ricampionamenti e seed `20261104`; T4.0 deve mantenere una scelta esplicita e documentata.

Per confrontare due sistemi sugli stessi task non si usano intervalli sovrapposti come test: serve un confronto appaiato, per esempio McNemar per l’esito binario e analisi appaiata per l’energia.

### 5.6 Criterio di accettazione

Un possibile criterio di equivalenza è

\[
\operatorname{CI}_{95\%}(\text{bias})
\subset [-M,M]
\]

dove \(M\) è fissato prima dei dati in funzione

- dell’uso previsto;
- dell’incertezza del riferimento;
- della risoluzione della finestra;
- della variabilità accettabile per la decisione.

Senza \(M\) preregistrato, T4.0 produce una stima di bias e incertezza, non un verdetto pass/fail. Una differenza non significativa non dimostra equivalenza.

---

## 6. Limiti e rischi metrologici

| ID | Rischio | Effetto | Evidenza |
|---|---|---|---|
| R1 | Il runner v4 somma direttamente CPU attribuita e GPU senza applicare il filtro di validità presente nel percorso unificato | Uno zero convenzionale può diventare `local_energy_j=0.0` e propagarsi alle metriche | [benchmark_v4.py:2040-2042](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_v4.py#L2040) |
| R2 | Il filtro unificato non verifica esplicitamente disponibilità e validità del canale GPU | Una GPU assente o non valida può essere indistinguibile da un costo zero | [benchmark_unified.py:591-626](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_unified.py#L591) |
| R3 | `benchmark_v4.py` non chiama `calibrate_gpu_idle()` | Un’esecuzione headless può usare GPU totale, con sovrastima dichiarata ma non corretta | L’unica chiamata di produzione trovata è [benchmark_panel.py:741](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/gui/benchmark_panel.py#L741) |
| R4 | La sessione singleton non viene azzerata fra ripetizioni se già in esecuzione | History e stati di calibrazione possono persistere fra ripetizioni | [benchmark_v4.py:2648-2712](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_v4.py#L2648) e [acquisition.py:1358-1375](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1358) |
| R5 | Il tempo CPU è usato come proxy dell’energia attribuita | `ollama_active_energy_j` non è una misura per processo | [calculation.py:1605-1615](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L1605) |
| R6 | Le quote TTFT/generazione sono ripartizioni e il bordo TTFT è post-streaming | Non sono due misure indipendenti delle fasi | [calculation.py:1357-1467](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L1357) |
| R7 | Non esiste split energetico GPU fra TTFT e generazione | Una separazione GPU delle fasi non è validabile con il dataset attuale | Assenza di campi dedicati nello schema |
| R8 | PawnIO non espone timestamp; un reset può lasciare invariato il cumulato | Un reset può apparire come intervallo a energia zero | [pawnio_backend.py:577-604](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/pawnio_backend.py#L577) |
| R9 | Le esclusioni CPU non vengono fuse | Sovrapposizioni possono ridurre due volte `dt`; nel fallback generale possono essere sottratte due volte | [calculation.py:1044-1057](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L1044) e [acquisition.py:1452-1472](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1452) |
| R10 | Lo zero può rappresentare `unavailable` o stima non calcolabile | Analisi naïve possono abbassare medie e metriche | [calculation.py:1160-1337](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L1160) |
| R11 | La coppia GPU usata per il delta non è congelata atomicamente rispetto alla coppia usata per lo span | Energia e durata possono riferirsi a letture diverse se il sampler avanza | [calculation.py:864-870](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L864) |
| R12 | La monotonia dell’integrazione GPU è verificata sull’intera history passata | Campioni esterni alla finestra possono influenzarne la validità | [calculation.py:489-492](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L489) |
| R13 | Utilizzo GPU predefinito a 1,0 in assenza di campioni | Il campo diagnostico può sembrare un’osservazione reale | [calculation.py:889-892](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/calculation.py#L889) |
| R14 | La calibrazione GPU non ha un controllo CV equivalente a quello CPU | Stabilità fra repliche non è valutata con lo stesso criterio | [acquisition.py:1745-1811](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1745) |
| R15 | Stato termico e alimentazione non sono completamente verificati | Throttling o alimentazione non dichiarati possono alterare la misura | [machine_state.py:537-604](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/machine_state.py#L537) e [machine_state.py:872-933](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/machine_state.py#L872) |
| R16 | Il carico di fondo è un flag, non una condizione necessariamente bloccante | Una sessione instabile può produrre righe utilizzabili solo con riserva | [benchmark_v4.py:2700-2707](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/benchmark_v4.py#L2700) |
| R17 | Il tool wattmetro esistente non chiude G4 | Confronta domini diversi, non allinea finestre comuni e usa soglie non derivate dall’incertezza | [wattmeter_validation.py:166-299](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/tools/wattmeter_validation.py#L166) |
| R18 | AMD SMI non risulta pinnata nei requisiti interrogati | Risultati non riproducibili fra versioni API | Dipendenze da verificare sull’ambiente reale |
| R19 | Il tipo di `settle_idle` nel contratto non coincide con l’implementazione | Possibili errori di integrazione o interpretazione | [core/contracts/acquisition.py](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/core/contracts/acquisition.py) e [acquisition.py:1911](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/energy/acquisition.py#L1911) |
| R20 | Documentazione e commenti conservano token o descrizioni stantii | Il dataset può essere interpretato con un vocabolario non prodotto dal codice | Per esempio [casualwatt_csv_export.py:81-82](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/casualwatt_csv_export.py#L81) |

I rischi R1–R4 sono blocchi preliminari: devono essere risolti o esplicitamente neutralizzati nel disegno sperimentale prima di interpretare `local_energy_j` come risultato metrologico.

---

## 7. Prerequisiti per T4.0

### 7.1 Prerequisiti software e metodologici

1. **Chiarire il contratto di validità dell’aggregato.** Un valore zero deve significare zero misurato o zero dichiarato dal confine, mai stima assente.
2. **Rendere esplicita la baseline GPU nel percorso headless.** Se T4.0 non passa dalla GUI, la calibrazione GPU deve essere eseguita e registrata nel runner o in una fase sperimentale separata equivalente.
3. **Isolare le ripetizioni.** History, baseline e stato del sampler devono essere associati senza ambiguità a una ripetizione.
4. **Definire un flag di validità GPU.** Devono essere distinguibili canale assente, baseline mancante, finestra non coperta, valore valido e valore non valido.
5. **Filtrare le righe prima dell’aggregazione.** Il filtro unificato è un punto di partenza, ma non copre completamente la GPU.
6. **Dichiarare il confine del risultato.** `local_energy_j` deve essere etichettato come aggregato CPU attribuita + GPU whole-device.
7. **Preregistrare il trattamento di TTFT e generazione.** Se si validano soltanto le richieste complete, le quote di fase restano stime.
8. **Verificare le dipendenze e le versioni.** NVML, AMD SMI, driver, sistema operativo, interprete e backend devono essere registrati.
9. **Eseguire test di regressione dopo eventuali correzioni.** In questa sessione non sono stati eseguiti test e nessun esito può essere dichiarato.

### 7.2 Prerequisiti hardware

- CPU e chipset identificati;
- package e canale energetico disponibili;
- GPU, vendor, UUID/BDF e indice selezionato identificati;
- driver e permessi verificati;
- alimentazione e piano energetico dichiarati;
- condizioni termiche e carico di fondo controllati;
- strumento di riferimento disponibile, calibrato e documentato;
- possibilità di allineare temporalmente le due catene.

### 7.3 Prerequisiti del riferimento

Per il package CPU occorre uno dei seguenti

- riferimento che misuri direttamente lo stesso package;
- analisi energetica delle rail con catena di misura e incertezza documentate;
- riferimento esterno indipendente con modello di collegamento al package validato.

Per la GPU occorre un riferimento sullo stesso dominio fisico esposto dal backend.

Per il sistema completo occorre un wattmetro AC/DC e una definizione esplicita del confine. Il wattmetro da solo non sostituisce la validazione del package o della GPU.

### 7.4 Uso dello strumento wattmetro esistente

[wattmeter_validation.py](file:///C:/Users/Massimo/Documents/CasualWatt/CWProject/cwEnergyModular/tools/wattmeter_validation.py) è un prototipo diagnostico, non una chiusura di G4. Il codice

- confronta package CPU e ingresso AC;
- usa finestre prime/ultime separate;
- calcola la media dei campioni wattmetro invece di un integrale su una finestra comune;
- non avvia il carico dichiarato nella docstring;
- non implementa tutti i criteri documentali annunciati;
- usa una soglia di 1 W non derivata dall’incertezza dello strumento.

Può essere adattato in un lavoro successivo, ma non va citato come evidenza di validazione già disponibile.

---

## 8. Informazioni da confermare sulla macchina reale

| Informazione | Perché è necessaria |
|---|---|
| Modello CPU, stepping, chipset, BIOS | Determina disponibilità e comportamento dei contatori package |
| Sistema operativo, build, kernel | Determina driver, powercap e API disponibili |
| Modello GPU, vendor, memoria, VRM | Determina dominio fisico e percorso NVML/AMD SMI |
| UUID e BDF della GPU | Evita misure attribuite al device sbagliato |
| Numero di GPU e indice selezionato | Evita fallback impliciti o selezione ambigua |
| Versione NVML, driver NVIDIA, `pynvml` | Determina campi e comportamento del contatore |
| Versione AMD SMI e firmware | Determina risoluzione, timestamp e significato dei campi |
| Stato dei servizi e permessi PawnIO/EMI | Determina G0 e il canale effettivamente aperto |
| Risoluzione osservata e cadenza reale dei campioni | Verifica G2 e il costo del campionamento |
| Comportamento di reset/wrap del package e delle GPU | Determina integrità delle finestre lunghe |
| Piano energetico, alimentazione, batteria | Evita misure in condizioni non controllate |
| Ventole, throttling, clock e temperatura | Permette di separare carico e deriva termica |
| Processi e servizi concorrenti | Determina il carico di fondo |
| Modello Ollama, versione, contesto, `keep_alive` | Determina caricamento, warm-up e prestazioni |
| Tipo esatto di carico CPU/GPU e lavoro eseguito | Rende il carico riproducibile |
| Modello e calibrazione del riferimento | Determina se G4 è chiudibile |
| Risoluzione temporale e sincronizzazione del riferimento | Determina la finestra comune |
| Incertezza dichiarata del riferimento | Determina il criterio statistico, non una soglia arbitraria |

**Conclusione operativa.** Il codice è sufficiente per predisporre un esperimento rigoroso, ma non per dichiarare già chiusa la validazione metrologica. T4.0 può iniziare con preregistrazione e preflight; la produzione di un verdetto G4 richiede la chiusura dei quattro blocchi preliminari e un riferimento fisico indipendente sullo stesso dominio e sulla stessa finestra.