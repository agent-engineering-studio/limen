# Changelog

All notable changes to Limen are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

* **`limen backtest` legge l'umidità del suolo anche dall'istanza meteo propria
  (#1066).** Senza un modello nominato l'istanza risponde vuoto, e la misura usava
  un valore neutro senza dirlo. Se l'umidità manca ancora, ora il comando avvisa.
* **Un'area con un pericolo non misurato e gli altri calmi è grigia, non calma
  (#1066).** `v_comune_tiles` e `multi_hazard_at` elencano i pericoli senza misura
  in `unmeasured_hazards`, `v_region_tiles` espone `measured` (migrazione 140).
  Dopo una migrazione il server delle tile si riavvia. Punteggi e classi invariati.
* **`limen cycle`, `forecast-history`, `monitor-once` e gli strumenti MCP
  equivalenti si fermano se il servizio meteo locale non ha un indirizzo dove
  girano (#1066).** Lanciati a mano dal computer sostituivano la previsione buona
  con una «non misurata». Il messaggio dice come rimediare.
* **«Salute» riconosce il servizio meteo locale (#1066).** Con
  `OPENMETEO__PROFILE=autonomous` restava «senza notizie»: la pagina guardava
  solo gli URL singoli, che col profilo sono vuoti.
* **Il rapporto nazionale non chiama più «allerte operative» le segnalazioni
  registrate (#1066).** Con le notifiche spente nessuna è stata inviata.
* **Le misure pubblicate nel manuale sono quelle nazionali in archivio, con il
  numero di casi e i limiti (#1066).** Prima citavano la sola Basilicata.

* **`scripts/mac.sh avvia` accende anche la mappa e il server per Claude (#1066).**
* **Senza il modello del terreno le frane di una regione sono «non misurate», non
  «calme» (#1066).** In un'installazione nuova la mappa restava tranquilla finché
  non arrivava. Il punteggio non cambia. Una regione aggiunta a un sito già
  pubblicato ferma l'aggiornamento finché i suoi dati non ci sono.
* **L'installazione calcola il riferimento storico della pioggia (#1066).** Senza,
  le frane usavano il metodo di riserva e segnalavano anche a cielo sereno,
  diversamente dalla mappa pubblica. Serve il servizio meteo locale.
* **La mappa di un pericolo non mostra più i colori degli altri (#1066).** Con
  «Frana» scelto, i comuni si coloravano anche per un incendio o un allagamento.
* **«Nessun avviso previsionale» non dice più che nessuna area è prevista in classe
  alta (#1066):** la mappa può mostrarne anche senza avviso.
* **Il ripristino funziona anche su un'installazione con gli strati ISPRA già
  caricati (#1066).** Prima si fermava a metà, senza la verifica finale.
* **L'installazione si può rilanciare anche senza un indirizzo pubblico (#1066).**
* **L'installazione scarica da sola i dati essenziali che mancano (#1066).** La
  guida lo prometteva, ma i download partivano solo chiedendoli dal browser.
  Nuova opzione: `limen data download --missing`. IRENE resta spento: riservava
  7 GB senza che nessuno lo chiamasse; chi lo usa scrive `LIMEN_IRENE=1`.
* **L'installazione evita le porte di altri programmi (#1066).** Su `localhost`,
  se 80 o 443 sono occupate, ne sceglie altre e stampa l'indirizzo giusto.
* **La macchina virtuale del Mac parte anche con i backup dentro la cartella di
  Limen (#1066).**
* **`.mcp.json`**: `copernicus-ems` e `imageserver-export` alle versioni che
  contengono ancora il server MCP.

### Security

* filelock 4.7, setuptools 84 e, per le prove nel browser, Playwright 1.55.1.
  Restano senza una versione corretta APScheduler, LightGBM e Pillow: i difetti
  segnalati stanno in funzioni che Limen non usa o su file che produce da sé.

### Changed

* **Librerie aggiornate, dentro la stessa versione maggiore.** dpc-radar 0.9.1
  (stesso codice della 0.9.0), MLflow 3.19, FastAPI 0.168, uvicorn 0.58, i client di
  Anthropic e OpenAI, scikit-learn 1.10, torch 2.16, MapLibre 6.23, Mantine
  9.9.2, Vite 8.4.6. Restano ferme, da fare a parte, le versioni maggiori
  (cryptography 51, pyarrow, protobuf), asyncpg 0.32, che ha un difetto noto, e
  SQLAlchemy 2.1, che con `postgresql://` cerca un driver non installato.
  MLflow 3.19 aggiorna da solo lo schema del registro: dopo, una versione
  precedente non lo apre più.
  Le librerie dei calcoli (fwi-chain, rainfall-thresholds, limen-core) erano
  già all'ultima versione: nessun punteggio cambia per loro.
* **rainfall-thresholds 0.8.0 e limen-core 0.17.3.** `limen measure-trigger`
  (#676) ha una tabella in più: per ogni lettura, la soglia col TSS più alto
  sulle finestre di taratura (`best_cutoff`), e il suo TSS e le frane colte
  sulle finestre di verifica. La soglia è letta sui dati del passato: conta il
  TSS in verifica. Per `caine` la lettura «senza evento» non è una soglia da
  scegliere. Nessun punteggio cambia: è solo il report della misura.
* **limen-core 0.16.0**, con limen-agents 0.6.5 e limen-ml 0.1.10. Le
  novità di limen-core (pioggia radar per l'innesco, affidabilità IFFI,
  modello unico di piena, mappe ShakeMap automatiche e stime, predittori
  statici, harness di backtest) entrano come campi e opzioni facoltativi,
  tutti spenti: Limen non li riempie né li accende ancora, e i punteggi
  restano quelli di prima. L'unica differenza: una cella di frana con
  pericolosità idraulica e pioggia o portata esattamente 0,0 ha ora un
  piccolo bonus H (circa +0,0005 sul punteggio), perché 0,0 non si legge più
  come «mancante». Il lavoro sulla suscettibilità senza IFFI prosegue in
  #815.

* **L'analista dice cosa non ha letto.** Il piano delle evidenze passa da
  `gather` a `gather_report` (limen-core 0.15): una lettura chiesta e non
  riuscita (timeout, errore, fonte non configurata, budget finito) arriva
  all'analista come `NOT READ`, con il perché, invece di sparire; una fonte
  muta non si legge più come «niente pioggia». Resta nella traccia in
  `notes["evidenze_non_lette"]`. Con limen-agents 0.6.4.

* **limen-core 0.15.0**, con limen-agents 0.6.3, limen-ml 0.1.9,
  copernicus-ems 0.14.0 e dpc-radar 0.9.0 (le versioni che limen-core 0.15
  chiede).
  - La frana dice quali segnali del giorno sono arrivati (`pioggia`, `api`,
    `umidita_suolo`, `soglia_regionale`, `pericolo_idraulico`): hanno un nome
    in `NOMI_SEGNALI` e entrano nella completezza. `pai`, che limen-core dà
    pure come segnale, non si conta due volte: è già un dato di base.
  - Una cella di frana senza pioggia ora si salva con `measured = false`.
  - `RainfallSample.precipitation_mm` può essere `None` (un'ora non
    misurata): `ml_engine` e `backtest.rain_was_measured` la lasciano fuori,
    come prima lasciavano fuori un campione assente.
  - `landslide.yaml` ha il blocco `sensor_scales`: la pioggia di un sensore
    si confronta con la curva di Caine della cella e non satura più a 2 mm
    (con `italy_default`, 2/20/80 mm valgono 0/0,44/1 invece di 1/1/1). La
    pressione dei pori resta divisa per 60, ora in kPa.

* **firms-client 0.13.0 (#714).** Limen non chiama nessuna delle funzioni
  che ora chiedono `today=`, né il `RetryPolicy` della libreria: il codice
  non cambia. Cambia un'etichetta: la maschera delle fonti fisse dà ora
  `detection_type = 1` a una rilevazione quasi in tempo reale entro 8 km
  dalla cima di un vulcano attivo (Etna, Stromboli) che cade fuori dalle
  celle fisse imparate, dove prima restava `NULL`. Quei punti non contano più
  fra i fuochi che fanno ricalcolare una regione (`aoi_hotspot_counts`).
  `select()` scarta i punti vicini ai vulcani solo con `vegetation_only`, che
  Limen non usa; lo storico tiene il tipo degli archivi NASA: nessun numero
  di backtest o di misura cambia. La sorgente predefinita della libreria
  passa al NOAA-20 (il VIIRS S-NPP NRT tace dal 2 novembre 2026): Limen ha
  la sua lista (`FIRMS__SOURCES`, S-NPP, NOAA-20 e NOAA-21). Con
  `limen-core[evidence]~=0.13.1`, che accetta firms-client 0.13 nell'extra
  `evidence`.
* **effis-client 0.5.0 e limen-core 0.11.2 (#714).** I perimetri EFFIS si
  leggono **pagina per pagina** (`read_pages` di effis-client, con il retry di
  `_http`): il server si ferma a `maxfeatures` e la finestra di date si
  applica dopo, quindi una sola pagina poteva perdere in silenzio incendi
  dentro la finestra (effis-client#13). Le pagine di `ms:modis.ba.poly`
  arrivano corte e sovrapposte: si uniscono per id e il ciclo finisce su una
  pagina vuota, una richiesta in più per sincronizzazione. Il pericolo
  incendio dell'evidenza (`Facts.danger`, via limen-core) porta ora
  `issued_at` e `lead_days` per giorno e scrive la classe in minuscolo
  (`"very high"`), da limen-common.
* **IRENE parte con `make up` (dpc-radar#55).** Alla fine dello stack, dopo il
  seed; `make down` lo ferma. `LIMEN_IRENE=0` nel `.env` lo toglie da
  `make up`; se non parte (memoria, rete), `make up` lo dice e va avanti senza.
* **dpc-radar 0.8.0 e limen-core 0.11.1.** dpc-radar 0.8.0 aggiunge
  `dpc_radar.irene`, il motore IRENE facoltativo via HTTP (dpc-radar#55), che lo
  stack `make irene-up` serve; limen-core 0.11.1 è la stessa 0.11 che accetta
  dpc-radar 0.8. Nient'altro cambia per Limen.

### Added

* **L'EEA nella pagina «Salute» (#618).** L'ImageServer dell'EEA (Copernicus
  Land: impermeabilizzazione e acqua temporanea dell'alluvione) è una fonte di
  `salute_fonti`. Le sue chiamate partono solo con l'ingest, via
  `imageserver-export`, quindi un nuovo job `limen-verifica-eea` lo interroga
  ogni giorno alle 05:40 UTC: una richiesta `?f=json` di pochi KB, senza
  ritentare. Conta come raggiungibile solo un 200 che è la descrizione del
  layer: il 3 dicembre 2026 il servizio rispondeva 503 con una pagina HTML di
  manutenzione su ogni host `discomap`. Un servizio sospeso è un avviso del job,
  non un errore. `limen data-status` elenca le fonti esterne il cui ultimo esito
  è un errore, da guardare prima di un `make imperviousness-data`.

* **IRENE, il nowcast appreso di FBK, come stack docker (dpc-radar#55).**
  `make irene-up` costruisce il servizio dal repository Hugging Face fermo al
  commit `6a37e54`, scarica i pesi (770 MB) sulla macchina e ne verifica lo
  sha256, e lo avvia in un container senza privilegi, in sola lettura, con
  7 GB di memoria, su `127.0.0.1:8086` e come `irene:8000` sulla rete dello
  stack. Lo chiama `dpc_radar.irene` (dpc-radar 0.8). Gli autori non hanno
  ancora detto se la licenza del codice copre anche i pesi.

* **L'analista del rischio sceglie da sé le letture, dove il fornitore lo
  permette (#781, fase 2).** Con `EVIDENZE__STRUMENTI=true` (spento di
  default) `RiskAnalystNode` usa il ciclo a strumenti di limen-agents 0.6: su
  Anthropic, OpenAI e Foundry (Claude e Azure OpenAI) il modello chiama gli
  strumenti di sola lettura sulle celle in testa (pioggia radar, frane IFFI,
  terremoti, portate, attivazioni EMS, movimento del suolo, incendi), entro
  `EVIDENZE__STRUMENTI_MAX_GIRI` (3), `_MAX_CHIAMATE` (8), `_TIMEOUT_S` (20),
  `_BUDGET_S` (120) e `_DISTANZA_KM` (50); `_PER_PERICOLO` cambia la tabella
  degli strumenti. Con llama.cpp, Ollama o lo stub, o se il ciclo fallisce,
  l'analista torna al piano della fase 1 (`EVIDENZE__ENABLED`), letto solo
  allora. Il controllo dei numeri non fondati vale anche per quello che gli
  strumenti hanno letto; `notes["analista"]` e il log
  `workflow.risk_analyst.percorso` dicono il percorso, perché si è tornati al
  piano e quante chiamate, senza chiavi né prompt. Il Claude di Foundry di
  Limen ha ora `chat_with_tools`, con il tetto di spesa mensile. Spento, il
  nodo è quello di prima.
* **`limen-ops` porta anche i dati aperti.** Con `MCP__DATI_APERTI=true`
  (default) il server MCP aggiunge ai 23 `tool_*` i 14 strumenti di sola
  lettura di limen-agents (`rain_at`, `flood_water`, `flood_activation_summary`,
  `ground_motion_before`, `evidence`, `check_numbers`, …), e alle sue
  istruzioni le regole delle fonti. `false` torna ai soli `tool_*`.

* **`dpc-radar` 0.3.0, e lo stato dei radar.** `integrations.dpc.client.get_radar_status(at=None)`
  dice quali radar il visualizzatore del DPC dà per accesi, ora o a un'ora
  delle ultime due settimane; `None` se non si sa. Passa dal client condiviso
  come il resto. È un indizio: il file non è documentato né ha una licenza, e
  non sempre concorda con il mosaico (limen#643). Nessun motore lo usa ancora:
  punteggi e allerte non cambiano.
* **Dopo un terremoto forte, nella cella la soglia di pioggia scende, e risale
  piano (#441).** Un nuovo blocco opzionale in `landslide.yaml`,
  `seismic.soglia_pioggia` (`riduzione_max`, `memoria_giorni`,
  `lookback_giorni`), moltiplica α di Caine per `1 − r`. Lo stesso fattore vale
  per la pioggia di riferimento della cumulata e per la soglia minima del
  tiering. `r` è la scossa più pesante degli ultimi `lookback_giorni`: la curva
  di E sulla PGA dell'evento, per `exp(−Δt / memoria_giorni)`. Il termine
  additivo E dura giorni, mentre un versante scosso frana con piogge più deboli
  per mesi; il backtest cosismico (#436) mostra che E da solo non vede questo
  rischio. Senza il blocco i punteggi non cambiano. Lo sweep legge i terremoti
  di `max(lookback_days, lookback_giorni)` giorni. Nel breakdown, la riduzione
  applicata è in `meteo_terms.riduzione_sismica`. Nel backtest,
  `LIMEN_BACKTEST_SOGLIA_SISMICA` (`no`, oppure `riduzione_max,memoria_giorni`)
  la misura prima di scriverla nella YAML.
* **`limen backtest-cosismico`: la componente sismica E misurata sulle frane
  che un terremoto ha innescato.** Il backtest #287 l'aveva misurata su
  ITALICA, che ha solo frane da pioggia, e non poteva premiarla. Qui la verità
  è un inventario di frane cosismiche per evento (il CEDIT della Sapienza,
  pubblicato da USGS in CC0) e il confronto è caso-controllo sui punti della
  ShakeMap INGV: i punti franati contro tutta la terra in mappa (i confini del
  seme nazionale, senza database). AUC di PGA, PGV e MMI accanto alla sola
  distanza dall'epicentro, sull'intera mappa e nel **campo vicino** (dove E è
  acceso, PGA ≥ `pga_min_g`): sull'intera mappa vince qualunque misura che
  cresca verso l'epicentro. Recall, carico e lift per soglia di PGA, compresa
  quella di E. Le ShakeMap stanno in cache; tre eventi del 2016 in ~7 s.

### Fixed

* **La licenza dei mosaici ISPRA è CC BY-SA 4.0, non CC BY 4.0.** Lo dice il
  PDF in ogni ZIP, per frane e per idraulica. README, `data/README.md` e la
  pagina Fonti ora lo scrivono, con le citazioni che ISPRA chiede.

### Security

* **I container GeoServer passano la chiave al gateway LiteLLM.** Il gateway
  `:8091` ora richiede una master key; `geoserver-mcp` e `geoserver-webui` la
  leggono da `GEO_OPENAI_API_KEY` (con ripiego su `OPENAI_API_KEY`). Non si usa
  `OPENAI_API_KEY` nel `.env` dello stack perché farebbe passare Limen stesso
  al provider OpenAI; api e worker usano già `LLM__LLAMACPP_API_KEY`.

### Changed

* **Le soglie a carico del backtest vengono da `limen-core` 0.11.** `_soglia_a_carico`
  e `_soglia_quota` di `cli/backtest.py` chiamano `cutoff_for_share` e
  `cutoff_at_most` di `limen_core.verification`, con le stesse risposte (le
  copie di Limen sono congelate e confrontate nei test di limen-core). I numeri
  pubblicati non cambiano.

* **La scelta del modello linguistico la fa limen-agents 0.3.** `resolve_llm_factory`
  chiede il fornitore a `limen_agents.llm.resolver` (`resolve` con `builders`):
  stesso ordine (`LLM__PROVIDER`, poi Anthropic, OpenAI, Foundry, llama.cpp),
  stessa prova dell'SDK. Le fabbriche restano quelle di Limen, e così gli
  eventi di log (`llm.resolver.*`, con `note` e `base_url`) e i messaggi
  d'errore con le variabili d'ambiente. Dipendenza `limen-agents~=0.3.0`.
* **Il server MCP `limen-ops` sull'SDK ufficiale, da `limen-agents` 0.1.1.**
  `limen.mcp.server` usa `limen_agents.mcp_server.create_server` (nome
  `limen-ops`, le sue istruzioni, `evidence_tools=False`): gli stessi 23
  strumenti `tool_*` con gli stessi parametri, i tre admin annotati `WRITES`,
  gli altri di sola lettura. L'estensione Events (`MCP__EVENTI=true`) è
  un'`Extension` dell'SDK. `limen mcp-serve` resta su stdio o HTTP
  (`LIMEN_MCP_HTTP_HOST`/`PORT`, 0.0.0.0:8766), con la protezione dal DNS
  rebinding dell'SDK su loopback e spenta su un indirizzo pubblico, come con
  FastMCP. Il gruppo `mcp` installa `limen-agents[mcp]` al posto di `fastmcp`.
* **I modelli linguistici e i controlli di fedeltà da `limen-agents` 0.1.0.**
  `agents.llm_factory` passa per la libreria: i Protocol (`ChatMessage`,
  `ChatClient`, `LlmFactoryError` sono le classi di `limen_agents.llm`), i
  client Anthropic, OpenAI, Azure OpenAI su Foundry, llama.cpp e Ollama
  (sottoclassi con i nomi di Limen: `SecretStr`, `ruolo`, `timeout_seconds`),
  e il conto del tetto mensile (`MonthlyBudget` sopra `spesa_llm`). llama.cpp e
  Ollama usano ancora `fetch_with_retry` sul client condiviso, iniettato come
  `Post`. `chat_agents.briefing_eval` riesporta `limen_agents.checks`. Restano
  in Limen il resolver, lo stub, il client Claude su Foundry, il `llm.usage`
  con i token di ragionamento e il server MCP `limen-ops` (FastMCP).
  Comportamento invariato; l'avviso di una spesa non registrata ora si chiama
  `llm.spend_not_recorded`.
* **Il machine learning da `limen-ml` 0.1.1.** `limen.ml` passa per la
  libreria: la matrice, il suo SHA-256 e la potatura delle colineari
  (`limen_ml.matrix`), i fold spaziali (`limen_ml.folds`), Optuna, la CV, il
  confronto degli algoritmi, il modello finale, l'isotonica e SHAP
  (`limen_ml.train`), AUC-PR, operating point e bande conformi
  (`limen_ml.metrics`), la deriva e il trigger (`limen_ml.drift`), la rete
  della pioggia (`limen_ml.rainfall_cnn`). Restano qui gli schemi delle
  feature, le baseline, il gate di promozione, MLflow e il database. Stessi
  semi, stesse matrici, stessi fold: le metriche non cambiano. `ml/fire_features`
  resta com'è, cambiarlo cambia le feature.

* **`ispra-idrogeo` 0.10.1.** Pin `~=0.10.1` (pyproject, `.mcp.json`, il
  servizio `idrogeo-mcp` in compose, README e appendice C). Release di sole
  correzioni, senza cambi di API: sulla Mappa dei dati i punti delle frane
  stanno sopra i poligoni e le frane datate sopra i punti IFFI, i testi della
  pagina sono in italiano, i file statici arrivano `no-cache`; in più `make
  start` e la documentazione. Per Limen non cambia nulla nel codice.

* **`ispra-idrogeo` 0.10.0.** Pin `~=0.10.0` (pyproject, `.mcp.json`, il
  servizio `idrogeo-mcp` in compose, README e appendice C). Porta, senza
  cambiare le risposte esistenti: `mosaic("pai_frane_2024")` (#670),
  `dated_landslides` con la precisione di data e posizione (#668),
  `reliability` per Comune (#669), `freshness`, `predisposition`, i tool MCP
  `data_reliability` e `data_freshness`, e la correzione dei warehouse in sola
  lettura aperti insieme. Download e indicatori PIR non cambiano: punteggi e
  allerte restano uguali. Primo passo di #672.

* **`ispra-idrogeo` 0.8.0.** Pin `~=0.8.0` (pyproject, `.mcp.json`, il
  servizio `idrogeo-mcp` in compose, README e appendice C). Ogni risposta di
  `idrogeo-mcp` ora porta la fonte con la licenza (IFFI ed eventi CC BY-SA
  4.0, indicatori CC BY 4.0) e l'ora di lettura; le liste arrivano sotto
  `results`; c'è un tool `check_answer` per i numeri inventati. Gli agenti che
  usano il server (Claude Code, mcp-geo-server) leggono la nuova forma senza
  modifiche; nessun codice di Limen legge quel JSON. Download e indicatori PIR
  non cambiano: punteggi e allerte restano uguali.

* **`ispra-idrogeo` 0.7.1.** Pin `~=0.7.1` (pyproject, `.mcp.json`, il
  servizio `idrogeo-mcp` in compose, README e appendice C). La 0.7.1 corregge
  le ricerche delle frane, che dal 9/11 ricevevano HTTP 400 da IdroGEO
  (ispra-idrogeo#9), e porta i campi di data e di accuratezza della posizione.
  Riconosce anche che IFFI ed eventi sono CC BY-SA 4.0, come già dice
  `config/dati.yaml`. Limen usa solo i download e gli indicatori PIR, che non
  cambiano: punteggi e allerte restano uguali.

* **L'installazione carica anche gli eventi alluvione.** `make init` e
  `nuovo_host.sh --da-zero` lanciano `ingest-events --hazard flood`: il truth
  set di `backtest-flood` e i perimetri sulla mappa ci sono subito, non dopo la
  prima notte. Se Copernicus EMS non risponde, l'installazione prosegue.

* **`dpc-radar` 0.2.1: via gli aggiramenti di Limen.** Il pacchetto ora protegge
  da solo la cache dei fotogrammi, conta come fallito un fotogramma con una
  risposta non JSON o un `OSError` e accetta `send=` sui bollettini: le tre
  chiamate a GitHub non sono più qui. I suoi log diventano
  `integration.degraded`, anche per un fotogramma non ancora pubblicato.

* **Le trappole delle fonti esterne nella guida.** `docs/guida/integrazioni`
  (IT e EN) racconta quelle di Open-Meteo, GloFAS e SINAnet, che non sono
  diventate una libreria.

* **Archivio «Merging» e bollettini DPC dal pacchetto `dpc-radar` 0.2.**
  `integrations/dpc/merging_archive.py` usa `dpc_radar.archive` (download
  idempotente, ricostruzione oraria: 0 differenze su 20 fotogrammi reali) e
  `bollettini.py` le parti pure di `dpc_radar.bulletins`; l'HTTP resta su
  `_http`. I nuovi fotogrammi persi vanno in `absent.txt`, i vecchi
  `assenti.txt` si leggono ancora. `sri_archive.py` resta di Limen: il
  pacchetto corregge la prima ora persa della finestra, e cambiare i numeri
  del backtest chiede un backtest.

* **INGV passa per il pacchetto `ingv-shakemap` 0.2** (estratto da qui,
  Apache-2.0). `integrations/ingv/` resta come adattatore: il client gli passa
  `send=` su `fetch_with_retry`, quindi retry e degradazione restano quelli di
  Limen; il parser e la lettura del catalogo sono del pacchetto. La PGA per
  cella si calcola in una chiamata NumPy (`celle_scosse`, la stessa nel job e
  nel backtest): identica al parser di prima su 100.000 punti di una griglia
  reale, 28 volte più veloce.
* **Una ShakeMap si riscarica quando cambia versione, non dopo 24 ore.** Il job
  legge `info.json` (pochi kB) e scarica `grid.xml` solo se la versione è
  diversa da quella in `seismic_events.attributes.shakemap_version`. La Mw 5.5
  del Tirreno meridionale del 23 ottobre 2026 ha avuto quattro versioni,
  l'ultima quaranta ore dopo: la regola «stabile dopo 24 ore» la perdeva. Le
  24 ore restano il ripiego quando `info.json` non si legge, e la versione
  nuova si scrive solo con la griglia in mano.

* **Lo storico registra i cambiamenti, non i fotogrammi** (#135). Lo sweep
  orario scriveva una riga per cella a ogni giro — 312.550 celle × 3 pericoli
  × 24 giri, misurate 18.898.377 righe nella sola partizione del 20 settembre
  — e il 28 settembre hanno riempito i 200 GB di `/srv/pgfast`, mandando
  Postgres in crash loop durante il recovery. Dal #125 lo stato corrente vive
  in `latest_risk` ed è completo per costruzione, quindi `risk_assessments`
  può registrare solo ciò che è una notizia: cella mai vista, cambio di
  classe, scostamento oltre `SCORING__HISTORY_MIN_DELTA` (0,02), o battito
  scaduto (`SCORING__HISTORY_HEARTBEAT_HOURS`, 24 h). Il battito non è un
  dettaglio: senza, la retention farebbe scadere l'ultima riga di una cella
  immobile e il trend mostrerebbe il vuoto dove c'è la calma.
* `attach_narrative` raggiunge `latest_risk` per `run_id` invece di unirsi a
  `risk_assessments` su tre colonne: con lo storico rado quell'unione avrebbe
  trovato le sole celle cambiate, e il briefing sarebbe arrivato a una
  manciata di celle invece che all'area intera.

### Removed

* **Il membro uv `geodata/`**, con il comando `limen geodata`, il profilo
  compose `geodata` e la sua immagine (`limen/geodata`, `-geodata` su GHCR),
  l'MCP `ispra-geo` e il job `limen-geodata-export`. Il percorso operativo
  lo aveva già sostituito: il download passa da `ispra-idrogeo`
  (`integrations/idrogeo`), il caricamento da `geoserver_source`, i fattori
  per cella da `bootstrap-static`, gli strumenti per gli agenti da
  `idrogeo-mcp`. L'export (spento di default) riscriveva con `COALESCE`
  cinque colonne di `cell_static_factors` che il bootstrap riempie già, il
  manifest dichiarava una licenza sbagliata (PAI e idraulica sono CC BY-SA
  4.0) e importava un solo scenario idraulico. Spariscono anche
  `GeodataSettings`, `docs/geodata.md` e
  `infra/docker/docker-compose.geodata.yml`.

### Added

* **Contributi degli esperti dall'ispettore della cella.** Sotto «Come nasce
  questo numero» c'è «Sei un esperto? Correggi questa valutazione»: un
  geologo che non scrive codice dice cosa non torna e lascia la fonte come
  link, senza passare da GitHub. Si firma con nome e cognome oppure con il
  profilo LinkedIn, più l'email e, se vuole, il dipartimento o l'ente.
  `POST /api/contributi` manda una mail di solo testo a
  `CONTRIBUTI__DESTINATARI` con il server di `NOTIFICATIONS__EMAIL`, il
  `Reply-To` di chi ha scritto e i numeri della cella in quel momento.
  **Limen non salva niente**: per questo la mail parte prima della risposta,
  e se non parte il modulo lo dice (503) invece di perdere il contributo in
  silenzio. Difese senza servizi esterni: campo esca, tempo minimo di
  compilazione, limite per indirizzo (da `X-Real-IP`, che `X-Forwarded-For`
  si falsifica) e limite complessivo orario, in memoria e atomici. Nessun
  contributo cambia i numeri.
* Passo notturno **`storage`**: registra quanto pesa il database e quali
  tabelle pesano, e avvisa oltre `SCORING__DB_SIZE_WARN_GB`. Lo spazio libero
  del filesystem da SQL non si vede, ma la crescita sì — e il 28 settembre
  nessuno se n'era accorto perché niente guardava.
* Migrazione 049: `latest_risk.history_at` (quando è stata scritta l'ultima
  riga di storico, che non è l'ultimo calcolo) e `latest_risk.run_id`.

### Added

* **Documentazione divulgativa** in `docs/divulgazione/` (issue #129): sei
  pagine più glossario e indice, scritte per chi non fa questo mestiere —
  come si calcola il rischio di una cella con i pesi veri e un esempio
  numerico seguito fino al colore, cosa fanno (e cosa non fanno) il motore
  deterministico, lo sfidante ML e gli agenti, le fonti dati aperte una per
  una con licenza e cadenza, l'LLM che gira in casa, trasparenza e
  riproducibilità. I limiti sono in apertura di ogni pagina, e i numeri
  scomodi — il backtest frane che oggi fallisce tutti e tre i gate §2.5
  (#122) — stanno scritti accanto a quelli buoni.
* **Sezione «Documentazione» nella SPA** (`#/documentazione`, con una
  sotto-rotta per pagina): rende gli stessi Markdown, senza copiarli.
  Collegata dalla navigazione e da `#/come-funziona`.
* `RiskFlowDiagram` — lo schema «dati → punteggio → classe → avviso»
  riusabile, con una prop che evidenzia la fase; nei Markdown è un blocco
  Mermaid preceduto da `<!-- schema-fase: … -->`, così GitHub mostra il
  diagramma e la SPA il componente.
* `lib/markdown.ts` — parser Markdown minimo (niente nuove dipendenze: il
  contenuto è nostro e arriva a build time, quindi il problema che una
  libreria risolverebbe non si pone).
* `make docs-bundle` + `scripts/build_docs_bundle.py` — porta i Markdown nel
  bundle della SPA, perché il contesto Docker del frontend non contiene
  `docs/`; un test verifica che il generato sia allineato ai sorgenti.
* `make docs-links` + `scripts/check_doc_links.py` — un link interno rotto
  ora fallisce il gate invece di aspettare un lettore. Incluso in
  `make check`.

## [0.6.0-impl-complete] — 2026-06-04 — Backlog closure + ready-for-testing

Closes the post-Phase-12 audit: every "deferred by design" item from
the original prompts has either been implemented or has a tested
opt-in pipeline ready for production data. The only remaining
deferred item is Clerk auth (operator-deferred). Branch is now
feature-complete; next session begins formal testing.

### Added — Point C — validation gate from prompt 12 §6

* +27 integration tests against a real testcontainers PostGIS:
  - 8 importer tests (PAI/IFFI/Dizionari with SRID + valid-geometry
    guarantees, composite-id collision avoidance, lookup roundtrip);
  - 6 init runner e2e (skip-if-unchanged idempotency, per-dataset
    failure isolation, `--only` / `--force` / `--dry-run`, incomplete
    archive aborts only the offending dataset);
  - 13 MCP tools e2e (`hazard_at` most-severe-on-overlap,
    `iffi_query` decodes via the Dizionario LEFT JOIN, bbox + region
    filters, `pai_summary` per-class geodesic km², `dataset_status`
    DISTINCT ON, `refresh` fail-closes without admin token).
* `docker build -f geodata/Dockerfile -t limen/geodata:0.1 .` now
  succeeds: tippecanoe v2.50.0 compiled from source in a builder
  stage, uv venv shebangs aligned with `/app` WORKDIR, `--group mcp`
  resolution against the root pyproject. Image is 1.14 GB, no data
  baked in.

### Added — D + E — frontend + scheduler

* Static PMTiles overlays for `pai_landslide_hazard.pmtiles` +
  `iffi_landslides.pmtiles` in the MapLibre `RiskMap`, opt-in via
  `VITE_PAI_PMTILES_URL` / `VITE_IFFI_PMTILES_URL`. Hidden by default
  for LegendPanel toggle. `pmtiles@^3.2.0` added to the frontend.
* `JOB_GEODATA_EXPORT` APScheduler job — runs
  `geodata.exports.features.export_cell_features` on the configured
  cadence (default weekly), gated by `geodata.enable_periodic_export`.
  Three fail-soft paths: disabled flag, missing `limen-geodata`
  install, exporter raising.

### Added — B + A.minor — escalation evidence

* `build_escalation_evidence(ctx, top_k=5)` replaces the
  `build_escalation_workflow` no-op. Pure function returning typed
  `EscalationEvidence` rows ordered by descending score; each row
  carries the dominant component (S/M/E/F/H/K) and the V1.5
  hard-escalation flag.
* `EscalationGateExecutor` attaches the evidence bundle to
  `ctx.notes["escalation_evidence"]` for the operator console.

### Added — A.1-A.5 — static-factor pipelines + ML full body

* `limen.integrations.dem` — pure-numpy Horn-algorithm
  slope/aspect/curvature + rasterio zonal stats; opt-in via
  `LIMEN_DEM_RASTER` (TINITALY 10 m or any metric DEM).
* `limen.integrations.corine` — categorical-raster majority class
  per cell; opt-in via `LIMEN_CORINE_RASTER`.
* `limen.integrations.geological` — shapefile-driven lithology
  dominance (area-weighted) + nearest-fault Haversine distance
  capped at 50 km. `LITHO_WEIGHTS` maps argille/flysch/calcari/...
  to the §2.3 susceptibility weights.
* Both `limen.integrations.dem` + `corine` + `geological` are
  wired into `static_bootstrap/orchestrator.py` — replaces the
  three legacy `static_bootstrap.skip` warnings.
* `MLScoringEngine.score()` full body — SHAP-attributed S/M/E/F/H/K
  component breakdown re-normalised to the calibrated probability.
  Three fallback paths (SHAP missing, no feature_names, mismatched
  row).
* Seed AOIs replaced with official ISTAT 2024 regional boundaries
  (sourced from openpolis/geojson-italy CC-BY-4.0) simplified at
  0.002° (Puglia 74 KB / 713 vertices, Basilicata 39 KB / 378).

### Added — Flood module (this session)

* `011_flood_factors.sql` migration adds `flood_hazard_class` +
  `flood_hazard_norm` columns to `cell_static_factors` with CHECK
  constraints + partial index.
* Engine `H` (hydrology) now reads `flood_hazard_norm` when set,
  else stays `0.0` (V1 baseline byte-for-byte preserved). The
  geodata exporter joins the ISPRA Mosaicatura Idraulica into the
  per-cell SQL and emits the new columns; `idraulica` flipped from
  `enabled: false` to `enabled: true` in the manifest.

### Added — EFFIS bulk Shapefile fallback (this session)

* `EffisHttpClient.fetch_perimeters_bulk` — downloads a ZIPped
  shapefile, safe-extracts (path-traversal guarded), reprojects to
  EPSG:4326, then filters locally by bbox + firedate. Same GeoJSON
  shape as the WFS path so the sync job's parser is unchanged.
  Degrades to `[]` on 5xx / bad-archive.

### Status

* 448 tests green (352 unit + 96 integration + 2 sklearn-gated skips).
* mypy --strict clean; ruff clean.
* Coverage 82.17%.
* Docker image `limen/geodata:0.1` builds.
* Every scoring component (S/M/E/F/H/K) has at least one tested
  data-feed pipeline; all are opt-in via env so the default behaviour
  is the V1 baseline.

## [0.5.0-geodata] — 2026-06-04 — Geo-Data Service + ispra-geo MCP (Phase 12)

Phase 12 — adds the **opt-in** `geodata` compose profile per
§3.3.4-ter. Dedicated VPS-only stack that downloads heavy ISPRA
datasets into its own PostGIS volume and serves them three ways:
per-cell features for the operational DB (Neon stays light), PMTiles
for the map (zero DB load at view time), and an `ispra-geo` MCP
server for agents (read-only + admin-guarded refresh). Never on
Neon, never in the hourly critical path.

### Added

* New top-level workspace member `geodata/` (`limen-geodata` 0.1.0)
  — self-contained Python package, designed to be extractable into
  a standalone repo with a one-directory move (`from geodata.* import`
  never depends on `limen.*`).
* `geodata.manifest` — Pydantic v2 schema that refuses any URL
  outside `https://idrogeo.isprambiente.it/` by construction, plus
  the shipped `datasets.yaml` covering the national PAI mosaic,
  per-region IFFI ZIPs (Puglia + Basilicata × line/poly/aree/dgpv),
  the IFFI Dizionari JSONs, and the disabled flood `idraulica` entry.
* `geodata.init` — streaming downloader (httpx + tenacity, retries
  5xx/429/transport, no full file in memory), `safe_unzip` (refuses
  path-traversal + absolute paths + symlinks), format-specific
  pyogrio importers (PAI / IFFI shapefiles + Dizionari JSONs), and
  a runner with `--only` / `--region` / `--force` / `--dry-run`.
  Per-dataset failures never abort the others.
* `geodata.db` — own PostGIS DDL (`dataset_versions`,
  `pai_landslide_hazard`, `idraulica_hazard`, `iffi_landslides`,
  `iffi_lookup_*`) + idempotent schema bootstrap + skip-if-unchanged
  checksum lookup.
* `geodata.exports.features` — `limen geodata export-features --to
  <dsn>` upserts `pai_class_norm` + `iffi_density_500` +
  `distance_to_iffi_m` into the operational `cell_static_factors`.
  Only numeric columns cross the wire; Neon stays light.
* `geodata.exports.pmtiles` — `limen geodata make-pmtiles` streams
  GeoJSON FeatureCollections (asyncpg cursor with prefetch) and
  shells out to `tippecanoe` for `.pmtiles` per layer.
* `geodata.mcp` — `ispra-geo` FastMCP server with five tools:
  `hazard_at`, `iffi_query` (decodes `movement_type` via the
  Dizionario), `pai_summary` (km² area via geodesic), `dataset_status`,
  and admin-token-guarded `refresh`. `stdio` + `http` transports.
* `limen geodata` nested CLI dispatcher (`list / init / export-features
  / make-pmtiles / mcp`). Lazy-imports `geodata.*` so the main CLI
  doesn't pull pyogrio / fastmcp.
* `geodata/Dockerfile` — small image (no data baked in) carrying
  Python + GDAL/PROJ + tippecanoe.
* `infra/docker/docker-compose.geodata.yml` — `geodata` profile with
  `geodata-db` (port 55432), `geodata-init` (one-shot), `ispra-geo-mcp`
  (HTTP 8765). Resource limits + healthchecks + opt-in profile.
* `geodata/claude_desktop_config.example.json` — drop-in Claude
  Desktop entry pointing at `limen geodata mcp --transport stdio`.
* `docs/geodata.md` — full operator guide.

### Tests

* +72 unit: manifest schema (unofficial-URL refusal, duplicate-name
  guard, region filter, name pattern), parser aliasing + PAI class
  normalisation + defensive shape, downloader streaming + 5xx retry
  + safe-unzip path-traversal / absolute-path / directory entries,
  runner filter (only / region / combined / dry-run / no-target),
  export feature aggregation (PAI ladder monotonicity, most-severe
  selector, IFFI density saturation, GeoJSON feature serialisation),
  MCP tools (lat/lon range, lon/lat ordering, region normalisation,
  Dizionario JOIN, SQL shape, admin-token gate truth table, refresh
  permission errors). 279 unit total green; mypy --strict clean;
  ruff clean.

## [0.4.0-v2.x] — 2026-06-04 — KG grounding (V2.x)

Phase 11 — adds the **advisory** knowledge-graph grounding layer. The
deterministic V1 engine and the V2 ML champion's numeric outputs are
NEVER affected; this layer only enriches the Italian briefing with
citations drawn from the team's `knowledge-graph` sidecar.

### Added

* `KgSettings` — off by default. Knobs: `enabled`, `base_url`,
  `thread_id` (default `landslide-kb`), `timeout_seconds` (default 3s),
  `cache_ttl_seconds`, optional bearer token, `top_k`.
* `limen.knowledge.ontology` — landslide-domain ontology (§2.8):
  Paper / Author / RainfallThreshold / TriggerMechanism / LandslideType
  / Lithology / Region / Area / HistoricalEvent / NormativePlan and the
  six relations (DEFINES_THRESHOLD / VALID_FOR_REGION / TRIGGERED_BY /
  DOCUMENTED_IN / OCCURRED_IN / SUPPORTS_PARAMETER). Versioned bundle
  shipped to the sidecar at ingest time.
* `limen.knowledge.schema` — narrow Pydantic v2 payloads for
  `POST /ingest` (`IngestDocument`, `IngestRequest`) and `POST /query`
  (`GroundingQuery`, `Passage`, `GroundingResult`). `extra=forbid` so
  sidecar API drift surfaces as a validation error, not silent breakage.
* `limen.knowledge.ingest` + `limen ingest-kb` CLI — offline-batch
  loader walking a corpus directory (suffix-to-kind mapping for paper /
  PAI / ISPRA / IFFI event / past briefings), idempotent via the
  sidecar's natural-key dedup + Limen's `dataset_versions` content hash.
* `limen.agents.grounding.kg_client.KgClient` — REST wrapper over
  `POST /query`; every failure path returns an empty result.
* `limen.agents.grounding.service.GroundingService` —
  `(region, mechanism)` cache layer over `app_cache`. Different
  `top_k` requests reuse the same cached set sliced client-side.
  Empty results are cached so an un-ingested sidecar doesn't generate
  repeat traffic.
* `limen.agents.grounding.format.format_citations` — deterministic
  Markdown citation block in Italian appended *after* the 250-word
  narrative (citations sit outside the word count).
* `BriefingAgent` accepts an optional `grounding: GroundingService`:
  launches the KG task **concurrently** with the LLM call so total
  latency stays at `max(LLM, kg.timeout_seconds)`; cancels the task
  on any LLM failure; splices citations onto every success / trim /
  retry return path.
* `WorkflowDeps.grounding_service` + `AppDependencies.grounding_service`
  + lifespan wiring — KG service is built only when `kg.enabled`.
* `infra/docker/docker-compose.demo.yml` — new `kg` profile + LLM
  provider coherence env-threading (§3.7).
* `docs/grounding.md` + `.env.example` `KG__*` block.

### Tests

* +20 unit (KG client happy-path / 5xx / timeout / decode error / top_k
  cap / query payload shape; service cache key stability across top_k
  and case-insensitive region; cache hit on second identical query;
  empty result cached; different mechanism misses separately; briefing
  without grounding has no citations; briefing with grounding up has
  citations; KG timeout doesn't leak into critical path (<1s); KG
  disabled bypasses entirely; briefing without analysis skips KG; KG
  failure during LLM-fail path doesn't block fallback).

## [0.3.0-v2] — 2026-06-04 — ML engine & MLOps (V2)

Phase 10 — adds the V2 ML engine, training pipeline, EGMS InSAR
features, DL sub-model, and drift monitoring **alongside** V1. The
deterministic engine remains the champion until a ML challenger
beats the V1 baseline on spatial-block CV + the §2.5 backtest.

### Added

* `ScoringEngine` Protocol — V1 + V2 share the same bundle→RiskScore
  surface (runtime-checkable). Engine selected via
  `SCORING__ENGINE=deterministic|ml`; failures fall back to V1.
* `SCORING__MODE=champion_only|shadow` champion-challenger toggle.
  `ShadowChallengerExecutor` runs the other engine in parallel, writes
  predictions to `model_runs`, and **never** mutates `cell_results`.
* Migration `010_ml_tables.sql` — `training_samples` (point-in-time
  correct features + `split_block` for spatial-block CV),
  `cell_insar_features` (EGMS aggregates), `model_runs` (challenger
  predictions).
* `limen.ml.feature_store` — IFFI-positive + balanced background
  sampler, coarse spatial-block grid, deterministic round-robin
  CV partition (no leakage by construction).
* `limen.ml.train` (`limen train`) — Optuna TPE over LightGBM hyperparams
  (objective = AUC-PR), spatial-block CV, isotonic calibration on
  out-of-fold predictions, SHAP TreeExplainer, full MLflow tracking
  + Model Registry registration. Promotion gate enforces auc_pr_min /
  brier_max / hit_rate_min / far_max / lead_time_hours_min AND requires
  the ML AUC-PR to beat the V1 baseline AUC-PR on the same partition.
* `limen.core.scoring.ml_engine.MLScoringEngine` — drop-in V2 engine
  loaded from MLflow.
* `limen.integrations.egms` (`limen sync-egms`) — Copernicus EGMS
  scatterer fetch + per-cell aggregation into `cell_insar_features`.
* `limen.ml.dl` — 1D-CNN over a 1-week hourly rainfall window, trained
  offline (PyTorch) and served via ONNX runtime.
* `limen.ml.monitoring` — PSI, KS, prediction drift, RetrainingTrigger.
  APScheduler job `limen-drift-monitor` (gated by
  `MONITORING__ENABLE_DRIFT_MONITORING`).
* Optional dependency groups: `ml` (lightgbm, mlflow, optuna, shap,
  scikit-learn, onnxruntime, numpy, pandas) and `dl` (torch, onnx).
* `docs/ml.md` — pipeline + promotion gate + champion-challenger +
  storage.

### Tests

* +35 unit tests across Stages A–F: Protocol satisfaction + resolver
  fallback, spatial-block CV correctness + balance, dataset packing,
  promotion-gate truth table, shadow-executor cell_results invariance
  and persistence-failure suppression, EGMS aggregation (median
  robustness, period envelopes, point→cell join), DL pad/trim and
  neutral fallback, PSI/KS/prediction-drift correctness +
  RetrainingTrigger fan-out.

## [0.2.0-v1.5] — 2026-06-04 — In-situ IoT (V1.5)

Adds a hybrid MQTT + SensorThings ingestion path and a new kinematic
component K so the deterministic engine can consume directly-measured
rainfall / pore pressure / soil moisture / displacement on
sensored cells. Gated by `enable_insitu`; with it off the system is
byte-for-byte the V1 behaviour (`test_invariance_no_sensors_matches_v1`
proves this).

### Added

* Migration `009_sensor_tables.sql` — `sensor_devices`, the
  partitioned `sensor_observations`, `sensor_features_hourly`, and the
  `ensure_sensor_partition_for_month()` helper.
* `limen.integrations.iot` — SensorThings-aligned `Observation`
  schema, `run_qc()` pipeline (range / spike / flatline / gap / unit),
  partition rollover helper, `MqttIngestor` (`aiomqtt` subscriber on
  `limen/v1/+/+/+/+/obs` with the LWT pattern), and `run_hourly_rollup`.
* Three sensor repos: `sensor_devices_repo`, `sensor_observations_repo`,
  `sensor_features_hourly_repo`.
* `compute_kinematic()` + the engine's regime renormalization
  (`w_K + (1 - w_K) * pure_V1_sum`).
* Measured-over-modeled override on M (Caine, API, soil) with the
  overridden inputs recorded on `MeteoBreakdown.measured_overrides`.
* Hard-escalation flag on `RiskScore` and `CellRiskRecord` — set by
  the engine on acceleration / inverse-velocity alarm, propagated
  through `EscalationGateExecutor`, and consumed by
  `AlertDispatchExecutor` to bypass the `min_level` threshold.
* Two new APScheduler jobs (gated by `enable_insitu`):
  `limen-iot-rollup` (every `iot.rollup_minutes`) and
  `limen-iot-partition-rollover` (monthly).
* `IotSettings` env block + a YAML `kinematic:` block (optional —
  older YAMLs without it still validate, with K stuck at 0).
* `docs/iot.md` — pipeline + storage + QC + configuration overview.

### Changed

* `SensorFetchExecutor` now reads `sensor_features_hourly` for real
  (V1 was a logging stub).
* The risk endpoint normalises `measured_overrides` back to a tuple
  when reading persisted assessments.

### Tests

* +33 unit tests covering schemas, QC, ingestor handler pipeline,
  kinematic monotonicity, hard-escalation, measured override, and the
  V1=V1.5(disabled) invariance.
* +2 integration tests (repos + rollup) against the testcontainers
  Postgres+PostGIS.

## [0.1.0] — 2026-06-04 — V1 prototype

The complete V1 prototype: data layer + integrations + scoring + MAF
workflow + FastAPI host + interactive map + multi-channel
notifications, plus Phase 8 polish (CI/CD, observability dashboards,
documentation, demo).

### Added

* **Phase 0–1** — uv project scaffold, asyncpg + PostGIS data layer
  with the idempotent migration runner, `ObjectStore` Protocol
  (filesystem + S3-compatible), Postgres-backed cache, AOI + 1 km
  grid for Puglia + Basilicata. (`limen seed`, `limen migrate`.)
* **Phase 2** — Open-Meteo (forecast + ERA5), ISPRA IdroGEO (IFFI +
  PAI + susceptibility), INGV (FDSN events + ShakeMap raster), EFFIS
  (burnt-area perimeters) clients with shared tenacity retry + graceful
  degradation. Static-feature bootstrap CLI
  (`limen bootstrap-static`).
* **Phase 3** — V1 deterministic scoring engine: Caine I/D excess,
  API Kohler-Linsley, seismic exponential decay, post-fire window,
  weighted linear combination + 5-class classifier. YAML-driven via
  `regional_thresholds.yaml`. `limen calibrate` runs the
  §2.5 S↔ISPRA correlation gate; `limen backtest` produces the
  hit-rate / FAR / lead-time report.
* **Phase 4** — MAF-shaped workflow with 10 custom executors,
  RiskAnalyst (strict JSON output) and Briefing (150–250 Italian
  words) ChatAgents, LLM factory + resolver (Anthropic > OpenAI >
  Foundry > Ollama). `limen monitor-once`.
* **Phase 5** — FastAPI host with typed dependency injection,
  APScheduler hourly / weekly / cache-cleanup jobs, OpenTelemetry
  tracing instrumentors + five custom metric instruments, multi-stage
  uvicorn Docker image (`limen serve`).
* **Phase 6** — `mv_latest_risk` matview + `refresh_mv_latest_risk()`
  helper; pg_tileserv tile server; Vite + React + MapLibre public map
  with `RiskMap`, `LegendPanel`, `AlertList`, `CellPopup`,
  `TimelineSlider`.
* **Phase 7** — `NotificationDispatcher` with three channels
  (Telegram via httpx, MQTT via aiomqtt, Email via aiosmtplib),
  dedup window, exposure-weighted priority, real
  `AlertDispatchExecutor` replacing the V1 logging stub.
* **Phase 8** — CI/CD (backend + frontend + Docker image build +
  GHCR push), deploy stubs for Aruba SSH and Azure Container Apps,
  Grafana LGTM observability stack with provisioned dashboards
  ("risk metrics" + "system health"), bilingual quickstart README,
  docs split across `architecture.md`, `data-model.md`,
  `scoring-model.md`, `api.md`, `runbook.md`, `deployment.md`,
  `CONTRIBUTING.md`, `SECURITY.md`.

### Engineering

* `mypy --strict` clean across the full backend.
* `ruff check` + `ruff format --check` clean.
* Backend coverage ≥ 80% (gate enforced in pyproject + CI).
* Frontend strict TypeScript + ESLint + Vitest + Vite build green.
* Conventional Commits throughout.

### Engine-agnostic guarantees

* Same code on local Docker Postgres+PostGIS, Neon dev/test branches,
  Aruba VPS production — only `DB__CONNECTION_STRING`,
  `OBJECT_STORE__*` and LLM keys change.
* APScheduler in-process so periodic jobs work even when `pg_cron` is
  unavailable (Neon).
* The deterministic scoring engine remains a pure function; the LLM
  agents only reformulate the numeric breakdown.

### Documented future work

* **V1.5** — IoT in-situ sensor ingestion + component K (the
  `SensorFetchExecutor` is already a wired no-op stub).
* **V2** — ML scoring engine drop-in replacement consuming the same
  `CellFeatureBundle`.
* **V2.x** — Knowledge-graph grounding of the Italian briefing.
* **Authentication** — Clerk via `@clerk/clerk-react` on the same Vite
  SPA + JWT validation in FastAPI (deferred per project doc §1.6).
* DEM / CORINE / ISPRA Carta Geologica ingest pipeline to fill the
  currently-NULL columns on `cell_static_factors`.

[Unreleased]: https://github.com/agent-engineering-studio/limen/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/agent-engineering-studio/limen/releases/tag/v0.1.0
