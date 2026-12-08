# Limen come piattaforma: `limen-core` raccoglie, `limen-lab` misura e decide, `limen` mostra

Data: 2026-12-08. Stato: bozza da approvare. Epica di riferimento: #884 (orchestrazione), #866 (laboratorio).

## Intento e perché

Limen è diventata una piattaforma di geo intelligence. La percentuale di eventi previsti
sale solo se qualcosa misura di continuo, sceglie le correzioni e le applica. Quel
qualcosa è il laboratorio. Oggi però è un ospite del backend: misura, ma quello che
decide non arriva alle allerte. In più, le misure sono sparse fra il worker, la CLI e
il lab.

L'utente vuole tre ruoli netti, nello stesso repository (scelta B, poi 2):

- **`limen-core`** è la parte di calcolo e ML, **senza AI**. Fa la raccolta dati da
  tutte le sorgenti e librerie, tiene i motori deterministici, le previsioni, le
  allerte, e il machine learning (feature store, addestramento, sfidante in ombra,
  drift). Il database è suo.
- **`limen-lab`** è **tutta l'intelligenza** (correzione dell'utente, 8/12). L'AI legge
  i dati e le previsioni, le **verifica** sui fatti (gli eventi accaduti) e sulle
  valutazioni (le misure), e le **corregge**. Ci stanno le spiegazioni, l'analista, il
  knowledge graph, la raccolta degli eventi dalla cronaca, la fedeltà dei racconti, la
  qualità dei dati, il planner, il revisore, il libro della ricerca, il fact-checking,
  i benchmark, i backtest e le campagne. Sceglie da solo cosa misurare e applica le
  correzioni, con un uomo che supervisiona e può intervenire.
- **`limen`** è la UI: la SPA e un'API pubblica che legge, senza raccogliere né
  calcolare.

## Obiettivi

1. Il container `limen-worker` diventa `limen-core`, con gli stessi job di produzione.
2. I job che **misurano** passano dal worker al lab, che li programma da solo.
3. Una versione di parametri attivata dal lab **arriva al motore di `limen-core`**,
   con un ADR approvato, dentro le guardie già esistenti della #880. Questo è il punto
   che fa salire le percentuali.
4. La supervisione umana passa dal terminale (`limen lab …`) e dall'MCP del lab, con
   strumenti di scrittura protetti da token.
5. Il compose è diviso in backend e frontend. Dei test in CI fanno fallire la build se
   un servizio esce dal proprio perimetro.
6. Il libro, i README, i documenti tecnici, la guida della SPA e il sito
   dell'organizzazione raccontano la nuova architettura (§8).

## Non obiettivi

- Nessun login nella UI. Le azioni di supervisione dalla pagina `#/laboratorio`
  restano da decidere più avanti (parcheggiato, epica #848).
- Nessuno spostamento di codice fra repository. La libreria `limen-core` su PyPI resta
  quella dei motori puri. «`limen-core`» qui è il **nome del servizio**.
- Nessuna immagine separata per servizio: le tre immagini sono un passo successivo,
  per via del limite di 8 GB di Docker.
- Le letture dal vivo dell'API pubblica verso fonti esterne (radar, stato meteo, radar
  per cella, comuni) non si spostano ora. Restano come eccezioni elencate nel test dei
  confini, e la lista può solo accorciarsi.
- La promozione dei **modelli ML** (MLflow stage) resta manuale, come oggi.

## Anti-obiettivi (sarebbe un fallimento anche se funziona)

- Un parametro del lab che peggiora le allerte e resta attivo senza che nessuno lo
  veda. Il rollback e il ripiego su V1 devono restare a un comando di distanza, e ogni
  attivazione deve avere il suo registro.
- Il lab che si dà ragione da solo: ogni GO passa dall'holdout sigillato (#873) e dal
  gate del benchmark.
- L'LLM che entra nei punteggi. Il planner propone, ma non decide.
- Un'allerta oraria che rallenta o si ferma perché il lab è giù. Se il lab non
  risponde, `limen-core` lavora con i parametri attivi che ha, o con lo YAML.

## Vincoli

- Gli invarianti di `CLAUDE.md` restano validi. Cambiano solo le righe elencate più
  sotto, e cambiano nello stesso PR che cambia il comportamento.
- Un database solo (PostgreSQL + PostGIS), nel compose del backend. Il lab ci entra con
  il ruolo `limen_lab` (migrazione 110): legge tutto e scrive solo le sue tabelle.
- `limen-core` e `limen-lab` girano a **una replica** ciascuno.
- Nomi nuovi in inglese (variabili, container, comandi, tabelle); testi e commenti in
  italiano.
- Deploy dal worktree `limen-stack`, migrazioni prima dei container nuovi.

## Approcci considerati

1. **Nuovi confini di responsabilità (scelto).** Rinomina, spostamento dei job di
   misura, parametri del lab collegati al motore, supervisione via MCP, compose diviso,
   test dei confini. Qualche giorno di lavoro. È l'unica strada che rende vera
   l'architettura.
2. **Solo nomi e compose.** Poche ore. Scartato: il lab continuerebbe a non decidere e
   le misure resterebbero nel worker.
3. **Tre immagini separate.** Più isolamento, ma tre build in CI e il limite di
   Docker. Rimandato.

## Il disegno

### 1. Servizi e compose

`infra/docker/docker-compose.demo.yml` resta il punto d'ingresso (`make up-stack` non
cambia) e include due file nuovi:

- **`docker-compose.backend.yml`:** `postgres`, `core` (ex `worker`, container
  `limen-core`), `lab`, `lab-api`, `lab-updater`, `mcp` (`limen-ops`), `mosquitto`,
  più il profilo `meteo`.
- **`docker-compose.frontend.yml`:** `api` (sola lettura), `pg_tileserv`, `frontend` /
  `frontend-static`, `proxy`, `caddyfile`.

Il comando del processo resta `limen worker`, per non toccare script e documenti oltre
il necessario. Cambiano il nome del servizio e del container (`core`, `limen-core`),
più tutti i riferimenti (deploy, backup, `nuovo_host.sh`, `HANDOFF.md`, runbook,
healthcheck). *(Scelta mia: si rinomina il container, non il comando.)*

### 2. Chi fa cosa: i job

**Restano in `limen-core` (producono dati, punteggi, previsioni, modelli, testi):**

- **Monitoraggio, previsioni e report:** `hourly-monitoring`, `forecast-monitoring`,
  `forecast-history`, `nowcast-monitoring`, `firms-monitoring`, `alert-digest`,
  `daily-report`, `html-report`.
- **Sincronizzazioni e raccolta:** `dpc-bollettini`, `ingv-sync`, `verifica-eea`
  (sonda di una sorgente).
- **Manutenzione e testi:** `partitions`, `cache-cleanup`, `iot-rollup`,
  `iot-partition-rollover`, il battito del worker.
- **Notturno, passi di raccolta e ML:** `fwi_pioggia_osservata`, `shadow_ml` (calcola
  i punteggi dello sfidante: è produzione ML), `retrain`, `partitions_maintain`,
  `retention`, `storage`, `backup`, `egms_release`, `radar_archivio`,
  `weather_batch`, `piogge_rare`, `effis_perimetri`, `ems_alluvioni`,
  `esposizione_ispra`, `pluviometri`, `glofas_riferimenti`, `glofas_soglie`.

**Resta in `limen-core`:** `drift_monitor`. Non è una questione di LLM: nella notte
decide se partire con `retrain` (shadow → drift → retrain), e il riaddestramento è ML di
produzione. Il lab legge il drift registrato e lo riporta.

**Passa a `limen-lab` tutto ciò che usa l'AI** (§2-bis). Oggi sta nel worker, nell'API
e nel flusso principale:

- `briefing-enrichment`, le spiegazioni per regione in `spiegazioni_regione`, con
  l'analista (`RiskAnalystAgent`), il briefing, la traduzione e il knowledge graph
  (`GroundingService`). Il profilo «full» del flusso principale, cioè i nodi LLM, gira
  solo nel lab; `limen-core` usa solo il profilo orario deterministico.
- `raccolta-eventi`: la cronaca letta con l'estrattore Claude, con scrittura in
  `verifiche_eventi` e `landslide_events`;
- `fedelta-racconti`;
- `qualita_dati` (il riepilogo usa l'LLM);
- planner, revisione scientifica, libro della ricerca, fact-checking.

`limen-core` e l'API pubblica non hanno più chiavi LLM. L'API mostra i testi già
scritti dal lab, e il briefing deterministico come ripiego (`deterministic_briefing`,
che non chiama modelli).

**Passano a `limen-lab` (misurano), come misure periodiche nuove che oggi si lanciano a
mano:**

- `verifiche-report`, il fact-checking come misura: eventi verificati contro le
  previsioni, con il tasso di base;
- `shadow-report`, campione contro sfidante;
- il benchmark del ciclo di #894;
- la **misura prospettica in ombra** della #876 (`ProspectiveEvidence`, `Health`). Senza,
  `decide()` resta sempre su «hold» e niente si attiva: è dentro questo lavoro.

### 2-bis. Il lab ha i modelli: LLM e modelli preaddestrati

Correzione dell'utente (8/12): il lab usa l'AI. Claude, OpenAI, i modelli locali e i
modelli preaddestrati come IRENE, più quelli che serviranno, compresa la parte che
decide. Oggi non è così:

- il container `lab` ha le chiavi LLM vuote (#873);
- il ruolo `limen_lab` non scrive `spesa_llm`;
- il planner si rifiuta di girare lì (`LAB__PLANNER_ALLOWED=false`) e gira dal worker.

Il disegno lo cambia così:

- **Il processo del lab** (`limen lab esegui`, `lab-api`) riceve l'accesso agli LLM
  **attraverso il gateway LiteLLM** (`:8091`), come tutto il resto di Limen: una sola
  porta d'inferenza. Fa eccezione il revisore batch della fedeltà, che usa la chiave
  Claude dedicata, come oggi. I modelli preaddestrati (IRENE e i successivi) li
  raggiunge dai loro endpoint del compose.
- **Il planner e la parte decisionale** (proposte, revisione scientifica con
  `LAB__REVIEW_LLM`, libro della ricerca) girano nel lab. `LAB__PLANNER_ALLOWED`
  diventa vero lì e falso nel worker.
- **Il budget:** ogni chiamata del lab scrive `spesa_llm` e passa dal tetto mensile
  (`LLM__ANTHROPIC_BUDGET_MENSILE_USD`). Una migrazione dà a `limen_lab` le scritture che il
  lavoro dell'AI richiede: `spesa_llm`, `spiegazioni_regione`, `verifiche_eventi`,
  `landslide_events` (gli eventi dalla cronaca), le tabelle della qualità dei dati, e il
  registro delle correzioni al catalogo (§2-ter).
- **Resta senza modelli** (scelta mia, da controllare): il **sottoprocesso** di ogni
  misura (backtest, benchmark, ricerca della regola). Una misura deve dare lo stesso
  numero a ogni ripetizione, e la sua impronta (#873) lo garantisce solo se dentro non
  c'è un LLM. L'AI sceglie cosa misurare e giudica i risultati, ma non fa parte del
  numero.

Il lab programma le misure periodiche con un campo di cadenza in
`config/lab_programma.yaml` (per esempio `every: daily`, `at: "06:30"`). Lo scheduler
del processo `limen lab esegui` le **accoda come esperimenti normali**: niente esegue
fuori dalla coda, una corsa alla volta, con registro, impronta e storia nella pagina.
*(Scelta mia: un solo meccanismo di esecuzione nel lab, la coda.)*

Le righe sui nomi in `CLAUDE.md` vanno aggiornate:

- «Three cadences»: la notte di `limen-core` produce e basta, le misure stanno nel lab;
- «APScheduler … in the worker process»: diventa «nel processo `limen-core`»;
- quella sulla promozione dei parametri del lab (vedi §3).

### 2-ter. Cosa vuol dire «l'AI corregge»

Le regole di oggi («LLM non autorevole», «gli alert non inventano cifre») restano.
L'AI non scrive mai un punteggio, una classe o un'allerta. Corregge in tre modi, e
ognuno lascia una traccia:

1. **I parametri** (§3): propone una versione, il lab la misura sul periodo
   sigillato e in ombra, e solo un GO la attiva, con il rollback automatico.
2. **I fatti**: corregge il catalogo degli eventi (doppioni, luogo, data, fonte non
   indipendente) con un registro delle modifiche. La verità su cui si misura migliora,
   e le misure si rifanno.
3. **I testi**: blocca o rifà una spiegazione che la fedeltà giudica non fedele ai
   numeri.

### 3. I parametri del lab arrivano alle allerte: il livello per comune (l'ADR)

Scelta dell'utente (8/12, strada A). Oggi il lab ottimizza la **regola d'allerta per
comune**:
- un'aggregazione dei punteggi del comune negli ultimi `window_days` (max, media o
  ewma con `decay`, in `core/alert_rule_search.apply_rule`);
- una soglia calibrata sul tetto di carico (10 % di comuni-giorno).

In produzione questa regola non esiste: le allerte sono per cella, ogni ora, con le
soglie di classe dello YAML. Il disegno la porta in produzione, con un ADR in
`docs/architecture.md` approvato insieme a questo documento.

- **Il livello nuovo.** Dopo lo sweep orario (e dopo ogni corsa di previsione
  02/08/14/20 per gli orizzonti +24/+48/+72 h), `limen-core` calcola per ogni
  `(comune, pericolo)` lo stato d'allerta con la regola e la soglia attive. Per la
  regola usa gli stessi passi della funzione del lab, una sola implementazione per lab
  e produzione.
- **Dove si salva.** Una tabella nuova, una riga per comune, pericolo, istante e
  orizzonte. Ogni riga porta la versione dei parametri che l'ha prodotta.
- **Cosa diventa pubblico.** Questa è l'allerta che vedono le persone: la mappa dei
  comuni, Telegram, le notifiche, le previsioni a 72 h, il riepilogo. Le allerte per
  cella restano come dato e come livello della mappa, ma non sono più l'allerta
  pubblica.
- **Cosa non cambia.** I punteggi per cella, V1 come motore, il motore puro: la regola
  si applica dopo, sui punteggi salvati. La deduplica (`alert_dispatches`) vale per
  comune. «Non misurato» resta grigio: un comune senza celle misurate non è «nessuna
  allerta».
- **La versione dei parametri.** Una versione promuovibile porta regola **e soglia**:
  la soglia entra fra i parametri di `config/parameter_promotion.yaml`, con i suoi
  limiti.
  - Senza versione attiva, o se la lettura fallisce, `limen-core` usa la versione di
    base dello YAML del pericolo e scrive `lab_params.fallback`, senza mai fermarsi.
  - La versione di base va scelta in modo che il carico iniziale sia vicino a quello
    di oggi (un compito del primo passo).
- **Guardie che restano:**
  - gate GO sul periodo sigillato;
  - un cambio per pericolo a settimana;
  - evidenza prospettica in ombra (§2);
  - compare-and-swap;
  - `limen lab params rollback` come interruttore d'emergenza;
  - `LAB__APPLY` come interruttore generale: spento, le decisioni sono solo
    registrate; acceso, un `activate` diventa attivo da solo (la scelta del 7/12).
- **Dopo ogni attivazione** il lab accoda da solo una misura di conferma sui giorni
  successivi, confrontata con la versione precedente sulle righe della tabella del
  livello per comune. Se il carico supera il tetto o il richiamo cala oltre
  `rollback.lead_recall_drop`, fa rollback da solo e lo registra.

### 4. Supervisione: terminale e MCP

La CLI `limen lab …` resta com'è (`aggiungi`, `annulla`, `riprova`, `decidi`, `params
approve|rollback`, `storia`, `rivedi`). Si aggiungono:

- **`limen lab pause` / `limen lab resume`:** fermano e riprendono la coda. Lo stato
  sta in una riga del database, non in una variabile d'ambiente, così vale senza
  riavvii.
- **Strumenti MCP di scrittura in `lab-api`** (nomi in inglese): `lab_add`,
  `lab_cancel`, `lab_retry`, `lab_decide`, `lab_params_approve`,
  `lab_params_rollback`, `lab_pause`, `lab_resume` (e, con la correzione dei
  fatti, `lab_correct_event`).
  - Sono attivi solo con `LAB__ADMIN_TOKEN` impostato: senza token restano spenti.
  - Ogni azione scrive chi (quale strumento), cosa e quando nel registro del lab.
  - *(Aggiornamento in costruzione, R24: un token proprio, letto da `Settings`,
    che non ricade mai su `MCP_ADMIN_TOKEN`. Accendere gli strumenti di
    `limen-ops` non deve accendere le scritture sui parametri d'allerta.)*

La pagina `#/laboratorio` resta in sola lettura e mostra lo stato di pausa, le
attivazioni e i rollback.

### 5. API pubblica in sola lettura

`limen` (container `limen-api`) legge e non scrive. Fanno eccezione gli ingressi che
sono già dell'utente esterno e già protetti:

- `POST /api/contributi` e `POST /api/sensori/registrazione`, moduli pubblici con i
  loro limiti;
- `POST /api/installazione/*`, protetto da `INSTALLAZIONE__TOKEN`;
- `POST /a2a`, un'interrogazione.

### 6. I confini, provati in CI

Un test unitario (`tests/unit/test_service_boundaries.py`) percorre gli import dei
moduli e fallisce in tre casi:

- se `limen.api.endpoints` importa raccolta o workflow fuori dalla lista di eccezioni
  del §5 e dei non obiettivi (le letture dal vivo di oggi);
- se `limen.cli.lab*` / `limen.core.lab*` importano gli esecutori di persistenza o di
  allerta;
- se un job registrato in `limen-core` appartiene alla lista «misura» del lab;
- se il processo `limen-core` o l'API pubblica importano `limen.agents.chat_agents`,
  `limen.agents.llm_factory` o `limen.agents.grounding` (fa eccezione il briefing
  deterministico, che non chiama modelli).

I permessi del ruolo `limen_lab` sono già il confine sul database. Il test integrativo
esistente lo verifica.

### 7. Rilascio

Un PR per passo, ognuno distribuibile da solo:

1. Rinomina `worker` → `core` e divisione del compose. Le migrazioni e le password dei
   ruoli (`limen_lab`, `limen_tiles`) passano dall'API a `limen-core`, che possiede il
   database. `lab`, `lab-api` e `api` aspettano `core` sano (`depends_on`), e cambiano
   di conseguenza l'ordine del deploy e `nuovo_host.sh`. È l'unico cambiamento di
   comportamento di questo passo.
2. Il lab prende l'AI: chiavi tramite il gateway, permessi, planner, spiegazioni,
   raccolta eventi, fedeltà, qualità dei dati; job di misura e cadenze nel lab.
3. Pausa della coda e strumenti MCP di scrittura.
4. ADR, livello d'allerta per comune in `limen-core` (tabella, calcolo dopo sweep e
   previsioni, notifiche per comune), soglia fra i parametri promuovibili, misura
   prospettica e misura di conferma con rollback automatico.
5. Test dei confini e righe di `CLAUDE.md` / `.claude/rules/`.
6. Documentazione riallineata (§8).

Ogni passo chiude le sue voci sotto #884 e #866. Nessuna issue nuova.

### 8. Documentazione

Richiesta dell'utente: aggiornare il libro, i README e le pagine GitHub. Ogni passo del
§7 aggiorna i documenti che tocca. Il passo 6 rilegge tutto e riallinea i tre ruoli,
con gli stessi nomi ovunque: `limen-core` raccoglie, `limen-lab` misura e decide,
`limen` mostra.

- **Il libro** (`docs/book`, pubblicato su GitHub Pages, limen-docs.agentengineering.it,
  dal workflow `docs.yml`):
  - `07-come-gira` (i servizi e le cadenze);
  - `11-architettura-evolutiva` (la nuova architettura, con la figura dei tre
    servizi);
  - `23-laboratorio-ricerca-ai` (il lab che decide e applica, la supervisione, il
    rollback);
  - `06-ml-e-ai` (dove sta l'ML);
  - `02-le-librerie` (la libreria `limen-core` e il servizio `limen-core` sono due
    cose diverse);
  - `index`;
  - `appendice-d-gap` (cosa resta);
  - i passaggi su worker e lab in `03`, `13`, `17`, `21`, `22`.
- **README** del repository: il diagramma dell'architettura, i container, i comandi.
- **Documenti tecnici:**
  - `docs/architecture.md`, con l'ADR del §3;
  - `docs/deployment.md`, `docs/runbook.md` e `docs/HANDOFF.md`, dove il worker
    diventa `limen-core`, con i compose nuovi;
  - `docs/ml.md`.
- **La guida nella SPA** (`docs/guida/*.md`, IT e EN), con la skill `limen-wiki`.
- **Il sito dell'organizzazione** (`agent-engineering-studio.github.io`): la scheda
  del progetto in `src/components/ProjectsSection.astro`. Gli articoli del blog già
  pubblicati restano com'erano: sono datati.

## Lasciato al costruttore

- La forma esatta del campo di cadenza in `lab_programma.yaml` e il fuso
  dell'orario (UTC, come il resto dello scheduler).
- Il nome della tabella del livello per comune e la sua migrazione.
- La definizione esatta della misura prospettica (serie, eventi, versione di confronto),
  dentro i limiti di `config/parameter_promotion.yaml` (il margine di rollback c'è già:
  `rollback.lead_recall_drop`).
- Come il test dei confini legge gli import (AST o `importlib`), purché giri in meno
  di qualche secondo.

## Scelte fatte da me, da controllare

- Si rinomina il container (`limen-core`), non il comando (`limen worker`).
- `shadow_ml` e `drift_monitor` restano in `limen-core`: producono punteggi dello
  sfidante e decidono il riaddestramento. Il confronto e il rapporto sono nel lab.
- La correzione dei fatti tocca il catalogo degli eventi con un registro delle
  modifiche, mai le righe originali senza traccia.
- Il sottoprocesso di ogni misura resta senza LLM, perché il numero sia ripetibile.
  L'AI del lab sceglie e giudica, ma non entra nel numero.
- Le misure periodiche passano dalla coda del lab, non da uno scheduler parallelo.
- Gli strumenti MCP di scrittura del lab usano `LAB__ADMIN_TOKEN` (in costruzione,
  al posto di `MCP_ADMIN_TOKEN`).
- Migrazioni e password dei ruoli passano a `limen-core`.
- Le allerte per cella restano come dato e livello della mappa; l'allerta pubblica è
  quella per comune.
- Le letture dal vivo dell'API pubblica restano come eccezioni elencate.
