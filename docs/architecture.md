# Architettura

> §3.2 del documento di progetto. Questo file è l'unica fonte di verità
> per la *forma del sistema* — i singoli sottosistemi sono documentati
> accanto al loro codice (es. `src/limen/core/scoring/` per il motore di
> scoring).

## Obiettivi

1. **Deploy indipendente dal motore**: codice identico su Postgres+PostGIS
   in Docker locale, Neon serverless (solo dev/test) e VPS self-hosted.
   Cambiano solo `DB__CONNECTION_STRING`, `OBJECT_STORE__*` e le chiavi LLM
   per ambiente.
2. **Scoring puro**: il motore deterministico V1 è una *funzione* di un
   `CellFeatureBundle`. Niente DB, niente rete, niente LLM. Il motore ML
   V2 si inserisce nello stesso slot.
3. **Degradazione controllata**: qualsiasi sorgente esterna può fallire
   senza mandare in crash il workflow (Open-Meteo down ⇒ input neutri;
   ShakeMap INGV assente ⇒ lo score userà la GMPE in seguito; ISPRA 5xx ⇒
   log `integration.degraded` + il workflow prosegue).
4. **LLM non autoritativo**: i ChatAgent si limitano a riformulare il
   breakdown numerico. Lo score è fissato dal motore.

## Diagramma di alto livello

```mermaid
flowchart LR
    subgraph External["Dati esterni"]
        OM[Open-Meteo]
        IS[ISPRA — GeoServer PostGIS]
        ING[INGV FDSN + ShakeMap]
        EFF[EFFIS]
    end

    subgraph Ingest["Phase 2 — Integrations"]
        OMC[CachedOpenMeteoClient]
        GSC[geoserver_source → loader]
        INGC[IngvHttpClient → sync_job]
        EFFC[EffisHttpClient → sync_job]
    end

    subgraph DB["Postgres + PostGIS"]
        AOI[aoi]
        Grid[grid_cells]
        SF[cell_static_factors]
        Iffi[iffi_landslides]
        Pai[pai_hazard]
        Hyd[pai_hydraulic]
        Seism[seismic_events]
        Fire[fire_perimeters]
        Risk[risk_assessments]
        Disp[alert_dispatches]
        MV[mv_latest_risk]
    end

    subgraph Engine["Phase 3 — Scoring"]
        Bundle[CellFeatureBundle]
        Scorer["MultiFactorScoringEngine<br/>S + M + E + F + H"]
    end

    subgraph Workflow["Phase 4 — MAF"]
        Area[AreaResolver]
        Static[StaticFactors]
        Meteo[MeteoFetch]
        Seis[SeismicCheck]
        FireCk[FireCheck]
        Score[RiskScoring]
        RA[RiskAnalyst<br/>output JSON]
        Br[Briefing<br/>150–250 parole]
        Persist[PersistResult]
        Alert[AlertDispatch]
    end

    subgraph API["Phase 5 — FastAPI"]
        Routes["/api/* + /docs"]
        Jobs["APScheduler<br/>(oraria + settimanale + cleanup)"]
    end

    subgraph FE["Phase 6 — Map"]
        Tiles[pg_tileserv]
        SPA[Vite + MapLibre]
    end

    subgraph Notif["Phase 7"]
        Disp2[NotificationDispatcher]
        TG[Telegram]
        MQ[MQTT]
        EM[Email]
    end

    OM --> OMC --> Meteo
    IS --> GSC --> Iffi & Pai & Hyd
    ING --> INGC --> Seism
    EFF --> EFFC --> Fire

    AOI --> Area --> Static --> Meteo --> Seis --> FireCk --> Score
    Static -. reads .-> SF
    Seis -. reads .-> Seism
    FireCk -. reads .-> Fire
    Score --> Bundle --> Scorer --> Persist
    Persist --> Risk --> MV --> Tiles --> SPA
    Score --> RA --> Br --> Persist --> Alert --> Disp2
    Disp2 --> TG & MQ & EM --> Disp

    Routes --> Workflow
    Jobs --> Workflow
```

## Copertura

Copertura **nazionale**: tutte le 20 regioni ISTAT, griglia 1 km², ~312k
celle. La pipeline è stata validata sul pilota **Puglia + Basilicata** ed
è ora estesa all'intero territorio nazionale.

## Responsabilità dei layer

| Layer | Responsabilità | Dove |
|---|---|---|
| **Data** | asyncpg + codec PostGIS, migrazioni idempotenti, ObjectStore (filesystem / S3-compatibile) | `src/limen/data/` |
| **Integrations** | client HTTP Open-Meteo / INGV / EFFIS + loader ISPRA da GeoServer PostGIS, tutti con retry tenacity + degradazione controllata | `src/limen/integrations/` |
| **Scoring** | motore deterministico puro §2.4; guidato da YAML, nessun magic number | `src/limen/core/scoring/` |
| **Agents** | executor MAF-shaped + ChatAgent + resolver della LLM factory | `src/limen/agents/` |
| **Notifications** | Protocol NotificationChannel + Telegram/MQTT/Email + dispatcher | `src/limen/notifications/` |
| **API** | app FastAPI, DI tipizzata via Depends(), job periodici APScheduler | `src/limen/api/` |
| **Observability** | instrumentor di tracing OpenTelemetry + strumenti di metrica custom | `src/limen/observability/` |
| **Frontend** | mappa pubblica Vite + React + MapLibre, **senza login** | `frontend/` |
| **Worker** | processo separato dei batch: scheduler APScheduler + ingestor IoT, zero HTTP. Una sola replica — `_sweep_lock` è un lock di processo (#77) | `limen worker` |

## Sorgente dati ISPRA

I dati statici ISPRA sono letti dal **PostGIS di GeoServer**
(`mcp-geoserver`) tramite il loader `integrations/geoserver_source`:

* **IFFI** — frane, aree in frana, DGPV → `iffi_landslides`.
* **Mosaico PAI frana** (pericolosità da frana) → `pai_hazard`.
* **Mosaico idraulica** (pericolosità idraulica) → `pai_hydraulic`.

Il componente **H** (idraulico) del motore di scoring è ora **attivo**,
alimentato dal mosaico idraulica ISPRA.

## Backtest (§2.5)

* **Truth set**: catalogo di eventi datati **e-ITALICA**.
* **Pioggia antecedente**: **CERRA** (~5.5 km) via Open-Meteo (non ERA5).
* **Soglia Caine**: ri-tarata su e-ITALICA.

## LLM

Il resolver salta i provider cloud in assenza di SDK e ripiega su
**Ollama** (host Ollama + modello **qwen**). L'ordine di precedenza resta
`LLM__PROVIDER` > `ANTHROPIC_API_KEY` > `OPENAI_API_KEY` > Foundry >
Ollama.

## Invarianti trasversali

Sono intenzionalmente ripetute in CLAUDE.md affinché i futuri contributori
non possano ignorarle.

* **Niente ORM.** SQL puro via asyncpg + codec PostGIS.
* **Le migrazioni sono immutabili una volta applicate** (tracciate con
  checksum).
* **Niente `print`** — `structlog.get_logger(__name__)` ovunque.
* **Tutte le costanti di scoring** vivono in `hazards/landslide.yaml`.
* **Un pericolo, uno schema di configurazione**: `HazardThresholds` tiene ciò
  che ogni pericolo ha (versione, cinque classi, colori PC, esposizione);
  `RegionalThresholds` aggiunge i blocchi frana, `WildfireThresholds` quelli
  FWI. Non condividono blocchi di scoring perché non condividono fisica: una
  soglia pluviale di Caine non dice nulla a un incendio. La scheda del
  modello la costruisce la configurazione (`model_card()`), così la legenda
  non ha un ramo per pericolo.
* **Incendio: il tempo fa da cancello** (#61, #62):
  `score = fwi_norm × (base + fuel·combustibile + slope·pendenza)`. Il terreno
  modula il meteo, non si somma: una somma darebbe a un bosco di conifere un
  fondo indipendente dal tempo, e sotto un acquazzone di gennaio leggerebbe
  "Moderata". La catena di Van Wagner (1987) nel pacchetto `fwi-chain` (PyPI)
  è pura e verificata sul giorno di riferimento pubblicato a 1e-9. I tre
  codici di umidità sono ricorsivi, quindi lo stato vive in `fwi_state` —
  **per nodo meteo**, non per cella: dipende solo dal tempo, che Open-Meteo dà
  a ~9 km, e per cella sarebbero ~500 copie identiche degli stessi sei numeri
  ogni giorno. Lo step `FwiUpdate` lo avanza a ogni sweep incendio.
* **Alluvione: suscettibilità × max(pluviale, fluviale)** (#63). Un massimo e
  non una somma — sono due modi diversi perché la stessa cella finisca
  sott'acqua, e sommarli lascerebbe che due segnali moderati ne inventino uno
  grave. La suscettibilità **moltiplica** invece di sommarsi, al contrario del
  termine `base` dell'incendio: l'acqua va in basso, quindi un crinale non si
  allaga per quanto piova accanto. Il mosaico idraulico ISPRA, che alimentava
  il componente H delle frane da tempo, diventa qui la base di un pericolo suo.
* **I consumatori leggono il breakdown per proiezioni** (#62):
  `CellRiskRecord` porta il breakdown tipizzato del pericolo, e chi deve
  funzionare per qualunque pericolo chiede `components()`, `factors_payload()`
  o `predisposition()`. Prima i componenti delle frane erano appiattiti sul
  record, quindi ogni consumatore era per costruzione un consumatore di frane:
  è la ragione per cui un secondo pericolo non poteva girare nel workflow.
* **Registry dei motori bidimensionale**: `core/scoring/registry.py` indicizza
  per *(pericolo, implementazione)*, perché i due assi sono ortogonali;
  `resolver.py` resta lo strato operativo che sceglie l'implementazione e
  degrada al baseline V1. Il workflow è parametrico sul pericolo
  (`build_hazard_workflow`), con gli step che leggono lo stato del territorio
  distinti da quelli che lo interpretano.
* **`hazard_type` è una dimensione di prima classe** (migrazione 028):
  `mv_latest_risk` ha una riga per *(cella, hazard abilitato)*, le viste a
  valle sono fissate su `landslide`, i tile multi-hazard passano da
  `risk_at(z,x,y,hours_ago,hazard)`. I pannelli della SPA che leggono quelle
  viste (mappa, rollup comunale, quadro nazionale) mostrano il marchio
  `LandslideOnlyBadge` quando il pericolo scelto è un altro, invece di
  restare fermi facendo credere di aver cambiato.
* **Tabelle calde partizionate per giorno** su `computed_at`
  (`risk_assessments`, `model_runs`): la retention elimina partizioni, non
  righe.
* **Gli endpoint non contengono business logic** — chiamano workflow /
  repo.
* **APScheduler** in-process, così lo stesso code path funziona su Neon.
* **Il frontend è Vite, non Next.js** — mappa pubblica in sola lettura, e
  pubblica per davvero: nessuna autenticazione utente (epic #69). Il login che
  c'era proteggeva la pagina e non i dati, perché le API che la alimentano
  erano già aperte.
* **I canali non possono mai far crashare il workflow** — ogni invio è
  avvolto in `_send_safe` nel dispatcher.

## Deploy

Target: **VPS self-hosted + Docker**, nessun cloud provider. Neon resta
valido solo per branch di dev/test. Comandi:

* `make up` — avvia lo stack; `make deploy` aggiorna la produzione con le
  immagini GHCR del commit.
* `scripts/init_data.sh` — pipeline completa: migrate → seed 20 regioni →
  ingest-events → bootstrap → calibrate.

## Architettura evolutiva e validazione scientifica (Limen 90)

Il [capitolo 11 del libro](book/11-architettura-evolutiva.md) documenta
l'architettura obiettivo del processo di ricerca della #345. Non sostituisce
il diagramma operativo di questo documento e non implica che tutti i nuovi
componenti siano già in produzione.

- Percorso operativo: fonti → integrazioni → bundle → V1 → persistenza e UI.
- Percorso di ricerca isolato: snapshot point-in-time e ground truth
  indipendente → benchmark → challenger/shadow → osservatorio → decisione
  umana GO/NO-GO. Le osservazioni successive all'evento non sono ingressi
  retroattivi delle previsioni.
- Contratti versionati per dati, feature, split, configurazioni e metriche;
  i nuovi moduli riusano librerie, feature store e backtest esistenti.
- Cinque fasi: fondamenta scientifiche, qualità delle fonti, ricerca
  avanzata, calibrazione per pericolo, consolidamento della piattaforma.
  Backup e ripristino sono attività trasversali anticipabili.
- Nessuna promozione senza verifica indipendente a carico comparabile,
  test di regressione e revisione. Nessun LLM nello scoring.

Le decisioni esecutive restano nelle issue; i dettagli di implementazione
sono documentati accanto al codice dopo l'audit.

## Documenti correlati

* [`data-model.md`](./data-model.md) — schema PostGIS.
* [`scoring-model.md`](./scoring-model.md) — equazioni §2.4 + chiavi YAML.
* [`api.md`](./api.md) — endpoint + payload.
* [`runbook.md`](./runbook.md) — operations + incidenti.
* [`deployment.md`](./deployment.md) — Neon dev/test, VPS self-hosted + Docker.

## Limen Lab: integrazione delle librerie scientifiche e agentiche

Vedi il [capitolo 23 del libro](book/23-laboratorio-ricerca-ai.md). La coda e il runner esistenti restano nell'applicazione; le funzioni pure di ottimizzazione e validazione si estendono in limen-ml, quelle di ricerca assistita in limen-agents. Entrambe riusano limen-core, senza dipendenze reciproche. DB, MLflow, manifest, broker, scheduler, isolamento del test e autorizzazioni restano responsabilità di Limen.

Vincolo di progetto: nessun addestramento, fine-tuning, LoRA/QLoRA o distillazione di LLM. Usare modelli già disponibili, probe delle capacità, strumenti in sola lettura, output strutturati validati e fallback deterministico. Profilo local-only esplicito, cloud solo opt-in. ML numerico CPU-first entro budget, nessun training DL obbligatorio. Le nuove funzioni sono architettura obiettivo delle epiche limen#866, limen-ml#11 e limen-agents#13, non dichiarazioni di funzionalità già operative. Nessuna promozione automatica in questa campagna.

**Precisazione del curatore (6 dicembre 2026):** LLM disponibili significa preaddestrati, non necessariamente installati. Sono ammessi modelli Hugging Face o equivalenti in container vLLM/llama.cpp/Ollama, previa verifica licenza e risorse, e Claude via API come opzione esplicita. Nessun training o fine-tuning; local-only senza fallback commerciale e fallback deterministico sempre disponibile.

## ADR · Il laboratorio autonomo: `lab-api` e `lab-updater` (#866, 7/12/2026)

**Contesto.** Il laboratorio (`limen-lab`, #834) diventa il motore di miglioramento di Limen. Misura in background, guidato dagli eventi e dai dati che arrivano; con #880 applicherà da solo i parametri che battono quelli in vigore sull'holdout sigillato (#873). È una decisione dell'utente, registrata su #866. Le misure lunghe non devono più aspettare un deploy, e il laboratorio deve essere leggibile da strumenti e agenti, non solo dalla pagina `#/laboratorio`.

**Decisione.** Due servizi nel compose, con la stessa immagine dell'API:

- **`lab-api`** (`limen lab serve`, `127.0.0.1:8770`, 384 MB). Serve in sola lettura:
  - la REST `/api/lab/*`: esperimenti, tentativi, programma, benchmark, calibrazioni in vigore, registro delle applicazioni; dal #879 anche `stato` (coda, salute con allarmi, planner di oggi contro i tetti) e `storia` (per issue o impronta);
  - il server MCP `limen-lab` su `/mcp`, con nove strumenti `lab_*`.

  Le letture stanno in un modulo solo (`limen.lab_api.letture`). L'API principale monta lo stesso router per la pagina della mappa, così non c'è un secondo codice.
- **`lab-updater`** (`docker:27-cli`, 64 MB, profilo `lab-follows-main`). Porta `lab` e `lab-api` all'ultimo main verde (`LIMEN_LAB_IMAGE_TAG=latest`) quando il laboratorio non ha una corsa in corso. Un codice che chiede migrazioni non ancora applicate aspetta il deploy (`lab.attende_migrazioni`).

**Alternative scartate.**
- Le sole route nell'API principale: un agente MCP non avrebbe un server del laboratorio, e la REST sarebbe legata al ciclo di vita della mappa pubblica.
- Un aggiornamento dell'intero stack: la produzione resta a deploy manuale.
- Un servizio esterno (Watchtower e simili): aggiornerebbe ogni container, non solo il laboratorio.

**Conseguenze.**
- **Memoria:** circa 450 MB in più sulla VM Docker da 8 GB, accanto ai 3 GB del laboratorio.
- **Socket di Docker:** `lab-updater` ha il socket, quindi i poteri di chi lancia lo stack. Tocca solo `lab` e `lab-api` (test in `tests/unit/test_lab_follows_main.py`). `lab-agents` no: usa il tag di core e cambia col deploy (R39), perché scrive testo pubblico contro lo schema di core.
- **Provenienza:** ogni tentativo registra il commit con cui ha misurato.

## ADR · Promozione dei parametri del laboratorio (#880, 7/12/2026)

**Contesto.** La ricerca del laboratorio (#872, `limen tune-alert-rule`)
produce una regola d'allerta candidata. L'utente ha chiesto l'applicazione
automatica. CLAUDE.md vieta l'auto-promozione di un **modello** e tiene il V1
champion finché uno sfidante non supera il gate.

**Decisione.** Sono tre ruoli separati, e nessuno scavalca gli altri:

1. **Proposta.** Alla fine di una ricerca il runner registra la regola
   migliore in `lab_parameter_versions` (migrazione 111). La registra con il
   gate del benchmark calcolato sui giorni di prova, senza mai toccare il
   periodo sigillato.
2. **Validazione.** `core/parameter_promotion.decide` è pura e
   deterministica. Applica la policy di `config/parameter_promotion.yaml`:
   - limiti tipizzati;
   - un tipo ammesso per pericolo;
   - gate GO, dove INDETERMINATE aspetta e NO_GO rifiuta;
   - al più una modifica ogni 7 giorni per pericolo;
   - prova prospettica in ombra sul periodo sigillato, misurata dopo la
     proposta e con almeno 30 eventi da 10 episodi (contano gli episodi, non
     le notti).

   Un controllo non misurabile non è superato.
3. **Autorizzazione.** `LAB__APPLY`, spento di default, oppure
   `limen lab params approve ID --note …` dell'operatore (dall'8/12 lo
   chiama il decisore AI, con `LAB__APPLY` acceso: ADR in fondo). Anche l'operatore
   attiva solo ciò che la policy dice `activate`. Spento, ogni decisione
   finisce nell'audit come `dry_run`.

**Garanzie.**
- **Attivazione.** È un compare-and-swap sulla versione attiva attesa, in
  una transazione con lock consultivo per (pericolo, tipo). Un indice unico
  parziale impedisce due versioni attive.
- **Rollback.** `limen lab params rollback --hazard H --reason …` è il kill
  switch: rimette la versione precedente, oppure nessuna, cioè i valori di
  oggi.
- **Audit.** `lab_parameter_audit` registra ogni passo con attore e motivi,
  e il ruolo `limen_lab` può solo inserirvi.
- **Allerte pubbliche.** Una versione attiva **non** le cambiava: nessun
  percorso di produzione la leggeva. Dall'8/12 con `ALERT__LEVEL=comune` la
  legge l'allerta per comune (ADR qui sotto).

**Cosa resta fuori.** *(Aggiornamento dell'8/12: prova prospettica, allerte pubbliche, rollback automatico e attivazione in una funzione `SECURITY DEFINER` (migrazione 129) sono arrivati con l'ADR qui sotto, #884.)*
- **Prova prospettica:** l'ombra che misura una versione sul periodo
  sigillato arriva con #876. Finché manca, la policy tiene ogni proposta in
  `hold`, quindi niente diventa attivo, nemmeno con `LAB__APPLY=true`.
- **Allerte pubbliche:** collegare la versione attiva alle allerte pubbliche
  richiede un ADR separato e approvato, perché cambierebbe il champion senza
  backtest §2.5. Gli invarianti «V1 stays the baseline» e «Promotion gate is
  operator-driven» restano come sono.
- **Rollback automatico:** `rollback_reasons` esiste e decide su carico e
  recall. Lo chiamerà l'ombra di #876 quando misurerà la versione attiva.
- **Ruolo del laboratorio.** `limen_lab` non può inserire una versione già
  attiva, perché l'INSERT è concesso per colonne, senza `status`. Può però
  ancora passare una proposta ad `active` con un UPDATE: gli serve con
  `LAB__APPLY=true`. Finché nessun percorso di produzione legge le versioni
  attive, il rischio resta confinato al registro. L'ADR che le collegherà
  alle allerte deve spostare l'attivazione in una funzione `SECURITY DEFINER`
  di `limen`, con l'interruttore lato database.

## ADR · Il livello d'allerta per comune (#884, 8/12/2026)

**Contesto.** Il laboratorio ottimizza una **regola d'allerta per comune**
(aggregazione dei punteggi del comune negli ultimi `window_days`, poi una
soglia tarata sul tetto di carico del 10 % di comuni-giorno), ma in
produzione le allerte erano per cella, ogni ora, sulle soglie di classe
dello YAML. Una versione attiva dei parametri (#880) non arrivava a nessuno.
L'utente ha scelto (8/12, strada A) di portare la regola in produzione, con
questo ADR.

**Decisione.**
- **La tabella.** `comune_alerts` (migrazione 122, partizionata per giorno
  italiano): una riga per (comune, pericolo, giorno, orizzonte 0/24/48/72)
  con il valore del giorno (il massimo sulle **sole celle misurate** e sulle
  ore del giorno), la soglia usata, lo stato e la versione dei parametri che
  l'ha prodotta (`params_version_id`, NULL = regola di base).
- **Chi la scrive.** `limen-core`: lo sweep orario per l'orizzonte 0, dopo
  aver scritto le celle; `forecast_history` per +24/+48/+72 h, dopo ogni
  corsa (02/08/14/20). La regola usa `core/alert_rule_search.apply_rule`, la
  stessa funzione del laboratorio: una sola implementazione per lab e
  produzione.
- **La regola in vigore.** La versione attiva `alert_rule` del pericolo
  (`core/active_rule.py`), sovrapposta alla regola di base di
  `config/alert_rule.yaml` (un blocco per pericolo; la soglia di base è il
  limite inferiore della classe «Moderate», così il carico iniziale resta
  vicino a quello di prima). Se manca la versione, la lettura fallisce o i
  parametri sono fuori schema, vale la base e si scrive
  `lab_params.fallback`: lo sweep non si ferma mai per il laboratorio. La
  versione porta regola **e** soglia (`cutoff`), con i limiti di
  `config/parameter_promotion.yaml`.
- **«Non misurato».** Un comune senza celle misurate ha `value` e `alert`
  NULL (vincolo nella tabella): grigio, mai «nessuna allerta», e non parte
  mai una notifica. Il valore del giorno è il massimo delle ore misurate:
  durante un guasto in corso resterebbe quello calmo del mattino. Per questo
  la riga porta `measured_now` (orizzonte 0: l'ultima ora di sweep del giorno
  aveva almeno una cella misurata nel comune; previsione: la corsa appena
  finita ha misurato il comune, cioè `value` non nullo). Una riga con
  `alert = false` e `measured_now = false` esce dall'API come `alert: null`
  e la SPA la mostra grigia, «non misurato adesso»; non parte mai e non vale
  mai calma. `alert = true` resta vero: è stato misurato. `measured_now` è
  falso anche se l'ultima ora misurata del comune resta indietro, oltre
  un'ora, rispetto all'ultima ora di sweep del pericolo nel giorno: così una
  regione il cui sweep fallisce del tutto non resta calma (l'ora di scarto
  copre lo sweep a cavallo dell'ora; la regione ferma si vede al secondo
  sweep mancato). Per lo sweep nazionale fallito o il worker fermo, che non
  riscrivono niente, decide l'orologio in lettura: `last_measured_at` più
  vecchio di `max_staleness_hours` (`config/alert_rule.yaml`, 2 h) vale «non
  misurato adesso», per l'API e per la spedizione.
- **La storia è rada (approssimazione voluta).** `risk_assessments` scrive una
  cella solo quando cambia o quando batte il cuore, non ogni ora. Il valore
  del giorno legge le ore in cui le celle del comune hanno scritto, più lo
  stato corrente di `latest_risk`: una cella ferma su un valore alto conta
  nell'ora in cui l'ha scritto e in quella dello stato corrente. Per il
  massimo del giorno basta; una regola che sommasse o mediasse le ore no, e
  andrebbe prima ricostruita la serie oraria piena.
- **Previsione e soglia.** `latest_forecast` tiene da Moderato in su: una
  cella assente vale 0 solo perché la soglia non scende sotto Moderato. Il
  limite inferiore del `cutoff` di una versione è quindi, per pericolo, il
  limite inferiore di `classes.moderate` nel suo YAML
  (`parameter_promotion.cutoff_floor`), e se la soglia in vigore fosse
  comunque più bassa `_FORECAST_SQL` non conta più l'assenza come 0: il
  comune senza righe misurate resta «non misurato». I giorni della previsione
  sono quelli di ogni regione.
- **Cosa è pubblico.** `ALERT__LEVEL` (default **`cell`**). Con `comune`
  l'allerta pubblica è quella del comune: notifiche, Telegram per comune,
  riepilogo e previsioni a 72 h. Non esce nessuna allerta per cella per
  soglia, né osservata né prevista (la previsione per comune parte da
  `forecast_history`, subito dopo che ha scritto le sue righe, e rispetta
  `FORECAST__ENABLED`). Restano per cella solo le celle in escalation
  cinematica (`hard_escalation`), un precursore che non aspetta il valore
  del giorno. Le corse fuori orario (radar, FIRMS) ricalcolano i comuni e
  spediscono subito, come lo sweep orario. Il pannello pubblico degli avvisi
  previsionali mostra anche le righe per comune. Le celle restano come dato
  e come livello della mappa. La soglia d'allerta del comune è il `cutoff`
  della regola in vigore; `ALERT__MIN_LEVEL` e `FORECAST__MIN_LEVEL` valgono
  solo per le celle.
  Con `cell` (il default) le righe per comune sono informative: la SPA le
  chiama «sopra/sotto la soglia di riferimento», e «In allerta» compare solo
  con `comune`. Il livello lo serve `/api/comuni/alerts` in `alert_level`
  (R34). Il grigio «non misurato» non cambia.
- **Deduplica.** `alert_dispatches` e `forecast_dispatches` per
  `istat_code` (migrazioni 123/124): lo stesso giorno (per la previsione:
  stesso giorno di destinazione e orizzonte, dentro
  `FORECAST__DEDUP_WINDOW_HOURS`) un comune riparte solo se la sua **classe**
  (`level_of` sui tagli del pericolo) sale oltre quella già spedita. Un
  valore che sale dentro la stessa classe non riparte.
  Un comune uscito col digest conta col punteggio spedito; gli iscritti
  Telegram ricevono solo i comuni che passano questa dedup.
- **Aggregazione.** Una versione attiva porta solo `aggregation: day`
  (`PUBLIC_AGGREGATIONS` in `parameter_promotion`, R35): testo e numeri
  dell'allerta mostrano il valore del giorno, e con `max`/`mean`/`ewma`
  l'allerta scatterebbe su un numero che non dice. Vale finché il valore
  aggregato dalla regola non è salvato e servito.

**Cosa non cambia.** I punteggi per cella, il V1 come champion e la purezza
del motore: la regola si applica dopo, sui punteggi salvati. Gli alert non
inventano cifre: il testo è deterministico.

**Guardie.**
- **Prima dell'attivazione:** gate GO sul periodo sigillato; un cambio per
  pericolo a settimana; la prova prospettica in ombra (`prospective-shadow`,
  `lab_prospective_evidence`, migrazione 126), con almeno 30 eventi da 10
  episodi, che deve mostrare un **guadagno vero**: più recall con anticipo,
  oppure la stessa recall con meno allerte, a un carico entro
  `prospective.load_tolerance` (10 %) da quello del riferimento.
  Compare-and-swap all'attivazione; `LAB__APPLY` resta l'interruttore
  generale.
- **Dopo l'attivazione:** `active-health` (ogni giorno, nella coda del lab)
  misura la versione attiva sulle sue righe di `comune_alerts` e la regola
  precedente in ombra sugli stessi valori del giorno. Prima di
  `rollback.min_days` (7) giorni misurati non decide. Poi torna indietro da
  solo, anche con `LAB__APPLY=false` (il rollback è la direzione sicura), se
  la recall con anticipo cala oltre `rollback.lead_recall_drop` o se il
  carico supera il tetto **ed** è peggiore di quello della regola
  precedente oltre la tolleranza: un temporale che sovraccarica tutte e due
  le regole non basta. La versione ripristinata riparte con
  `activated_at = now()`, così non viene giudicata sulle righe vecchie e non
  rimbalza. Ogni passo finisce in `lab_parameter_audit` con attore
  `lab:active-health`.
- **A mano:** `limen lab params rollback` resta l'interruttore d'emergenza;
  `limen lab pause` ferma la coda e il planner.

**Alternative scartate.**
- Applicare la regola per cella: il laboratorio misura per comune, e una
  soglia tarata sui comuni-giorno non vale per le celle.
- Accendere subito `comune`: prima si confronta per qualche giorno, in sola
  lettura, il carico di `comune_alerts` con le allerte per cella dello
  stesso periodo.

**Attivazione nel database (migrazione 129).** Era la condizione dell'ADR
del #880 per collegare le versioni alle allerte. `limen_lab` non ha più
l'`UPDATE` su `lab_parameter_versions`: lo stato cambia solo attraverso tre
funzioni `SECURITY DEFINER` di `limen`, con `search_path` fissato ed
eseguibili solo dal laboratorio. `lab_params_activate` ricontrolla nel
database ciò su cui si appoggia `decide`: proposta ancora aperta, gate `GO`,
una prova prospettica misurata contro la versione attiva di adesso, e il
compare-and-swap sull'attiva attesa, con lo stesso lock consultivo.
`lab_params_rollback` rimette la precedente con `activated_at = now()`, e
`lab_params_reject` chiude una proposta. Dalla migrazione 130 l'attivazione
ricontrolla anche che una `alert_rule` aggreghi con `day` (l'unica servita,
`LP002` altrimenti), e il rifiuto prende attore, motivi e controlli:
attivazione, rollback e rifiuto scrivono ognuno la propria riga di audit
nella stessa transazione. Inoltre `core/active_rule.py`
applica anche i limiti tipizzati di `parameter_promotion.yaml`: una versione
attiva fuori limite non arriva all'allerta e si torna alla base
(`lab_params.fallback`).

## ADR · Il decisore AI del laboratorio (migrazione 131, 8/12/2026)

**Contesto.** La SPA non ha utenti (epica #69). Le decisioni che il
laboratorio lasciava a una persona (accettare una proposta del planner, GO o
NO-GO su un esperimento, attivare una versione di parametri) restavano ferme.
L'utente ha deciso l'8/12 che le prenda l'AI, che impari dalle conseguenze e
che le ricordi. I vincoli del 7/12 restano: periodo sigillato (#873), gate del
benchmark, registro, rollback automatico, interruttore `LAB__APPLY`, V1 come
ripiego, nessun LLM nel calcolo dei punteggi.

**Decisione.** Un job di `lab-agents`, `limen-lab-decider`, ogni
`LAB__DECIDER_INTERVAL_MINUTES` (60), solo dove gira il planner e non a
laboratorio in pausa. Per ogni soggetto in attesa:

1. **Prima il gate deterministico che esiste già**, senza duplicarlo:
   - proposta: `lab_proposte.recheck` (parametri validi, finestra fuori dal
     periodo sigillato) e `max_enqueued_per_day`, un tetto solo con la
     messa in coda automatica del planner. Il modello non vede chi ha
     proposto: il confronto #870 resta cieco, e i suoi rifiuti si contano a
     parte (`rejected_by_ai`);
   - esperimento, solo se le metriche dichiarano un gate: `lab_review.review`
     con la decisione GO. Una misura senza gate non chiede GO/NO-GO e resta
     senza decisione;
   - versione: `lab_params.evaluate` (`parameter_promotion.decide`) e
     `LAB__APPLY`.

   Un gate fallito è un `reject`/`no_go` automatico, con il gate come motivo,
   senza chiamare il modello. `hold` aspetta.
2. **Poi il modello**, solo dove il gate passa o non c'è: ruolo `Decider`
   (`LLM__MODELS__DECIDER`), dal gateway e dentro il tetto mensile
   (`BudgetSuperatoError` chiude il giro senza decisioni del modello). Il
   prompt è in `config/lab_decider.yaml`; la risposta è JSON (decisione,
   perché, confidenza), e sotto `min_confidence` una scelta positiva diventa
   `hold` (proposte, versioni: niente cambia, e il soggetto non torna al
   modello prima di `hold_cooldown_hours`) o `no_go` (esperimenti). Un
   `hold` non impedisce un `accept`/`activate` dopo.
3. **L'esecuzione** passa dalle funzioni dell'operatore (`lab proposals
   accept`, `lab decide`, `lab params approve`) con attore
   `ai-decider:<modello>`; l'attivazione la ricontrolla
   `lab_params_activate` nel database. Prima di ogni soggetto il decisore
   riguarda la pausa e rilegge il soggetto: una decisione di una persona non
   si sovrascrive mai (`AND decisione IS NULL`), una versione non più
   `proposed` si lascia stare, e in quei casi non si registra niente. La riga
   si scrive prima dell'azione (`executed` NULL) e si chiude dopo; un giro
   interrotto si riconcilia dallo stato del soggetto. Un soggetto che fallisce
   non ferma il giro.

**Memoria.** Ogni decisione è una riga di `lab_ai_decisions`, una per
(soggetto, decisione). Il giro chiude gli esiti: una versione tornata
indietro è `reverted`, una che regge `outcomes.parameter_window_days` (21)
è `confirmed`; una proposta accettata la cui corsa finisce GO è
`confirmed`, NO-GO `reverted` solo se lo dice il gate dichiarato (una
ragione scientifica): una corsa fallita o annullata, o un NO-GO per una voce
d'infrastruttura, resta in attesa. Su una misura senza gate la corsa finita è
`confirmed`. Un GO/NO-GO del decisore è `reverted` se una persona poi decide
diversamente (dal registro `lab_actions`), `confirmed` dopo
`outcomes.experiment_window_days` (14) senza smentite, con
`outcome_self_assessed`: un esito che il decisore dà a sé stesso pesa meno.
Il modello registrato è quello che ha risposto davvero, dalla riga di
`spesa_llm`. Anche le decisioni deterministiche del runner sui parametri
(attiva, rifiuta, aspetta) finiscono nel registro, con attore
`lab-runner:gate` e senza modello, solo attraverso la funzione SECURITY
DEFINER `lab_ai_decisions_runner`. Il prompt successivo porta le decisioni
più pertinenti (tipo, pericolo, regione) e le ultime con un esito noto, con
chi le ha prese, il gate e se l'esito è autovalutato.

**Garanzie.** Il modello non scrive punteggi, allerte né
`lab_parameter_versions`. `limen_lab_agents` riceve solo ciò che le
decisioni eseguono (GO/NO-GO e revisione su `esperimenti`, `lab_actions`
in scrittura e in lettura, per l'esito dei GO/NO-GO,
l'audit dei parametri, le due funzioni 129/130). Una persona può sempre
intervenire da terminale. Le decisioni si leggono, senza dollari, da
`GET /api/lab/ai-decisions`, dallo strumento MCP `lab_ai_decisions` e da
`limen lab decisions`. I modelli ML restano fuori: la transizione di stadio
in MLflow resta manuale.

**Alternative scartate.** Lasciare le decisioni a un'area operatore: non
c'è autenticazione, e non va reintrodotta. Far decidere il modello senza
gate: un GO su un gate fallito è proprio l'errore da evitare.

## ADR · Agenti dedicati su modelli propri (#1049, 26/12/2026)

**Stato.** Deciso il disegno; non c'è ancora codice. Il primo compito parte solo
se la misura della #1050 gli dà un GO.

**Contesto.** `core`, `api` e `mcp` calcolano e servono i punteggi senza modelli né
chiavi; l'unico servizio di Limen con un modello è `lab-agents`, che
nell'installazione sul Mac è spento. Claude si collega dall'esterno al server MCP `limen-ops`, con skill programmate. Alcuni
compiti ripetitivi (classificare un disaccordo, scartare una notizia che non è
un evento) potrebbero andare a modelli piccoli su una GPU nostra. Servono le
regole prima del codice, perché un secondo client non allarghi ciò che un
modello può fare.

**Decisione.**

1. **Un processo separato, in una cartella separata.** Il codice vivrà in
   `dedicati/`, con il suo `pyproject.toml` e il suo lock: non è un modulo di
   `limen`. Non importa `limen`, `limen_core` né un driver di database, e
   `limen` non importa lui né un framework di agenti. Così `core`, `api` e `mcp`
   restano senza modelli, e aggiornare il framework non tocca il motore.
2. **Framework: Pydantic AI**, bloccato a una versione, nel pacchetto
   `pydantic-ai-slim[openai,mcp]`: quello intero porta con sé gli SDK di Anthropic e
   Google e un esportatore di telemetria. È l'unico fra quelli
   letti che offre insieme un filtro sugli strumenti MCP e tetti su richieste,
   chiamate e token di una corsa, che per un modello locale sono la differenza
   fra un errore e una macchina occupata tutta la notte.

   | | Pydantic AI 2.84 | Microsoft Agent Framework 1.29 | OpenAI Agents SDK 0.30 | nessun framework |
   |---|---|---|---|---|
   | Licenza | MIT | MIT | MIT | MIT e Apache-2.0 |
   | Client MCP | stdio, HTTP | stdio, HTTP | stdio, HTTP | stdio, HTTP |
   | Elenco chiuso di strumenti | filtro `.filtered` | `allowed_tools` | `tool_filter` | da scrivere |
   | Tetto di chiamate a strumenti | sì | sì | non trovato | da scrivere |
   | Tetto di token per corsa | sì | non trovato | non trovato | da scrivere |
   | Tetto di tempo per corsa | sì | sì, controllato fra un lotto e l'altro | non trovato | da scrivere |
   | Modelli locali | sì, con un endpoint Chat Completions | sì, con un endpoint Chat Completions | sì, ma parte dall'API Responses | sì |
   | Peso delle dipendenze | contenuto con il pacchetto `slim` e i soli extra `openai` e `mcp` | non misurato | non misurato | il minore |
   | Dati inviati fuori di base | nessuno, salvo un controllo di versione | nessuno | **le tracce, con testi, a OpenAI** | non accertato |

   Letto sulla documentazione ufficiale il 26/12/2026; «non trovato» non
   vuol dire che non esista. La scelta si rivede se la #1050 mostra che il
   modello scelto non regge le chiamate a strumenti con questo client.
3. **Collegamento.** Solo il server MCP `limen-ops`, su `127.0.0.1` o rete
   privata, mai su una porta pubblica. Nessun accesso al database, nemmeno in
   lettura. Il modello si raggiunge su un endpoint compatibile con
   Chat Completions, anch'esso locale; nessuna chiave di un servizio cloud.
4. **Permessi: un elenco chiuso di strumenti per compito**, di sola lettura.
   Uno strumento nuovo del server non diventa disponibile da solo.
   `MCP_ADMIN_TOKEN` non si dà mai a questo processo. Il risultato di un
   compito è un file con modello, versione, tempi e fatti letti: chi lo usa lo
   ricontrolla. Gli elenchi di partenza, che ogni compito può solo restringere:

   | Compito candidato | Strumenti ammessi |
   |---|---|
   | causa di un disaccordo (#1055) | `tool_case_list`, `tool_case_check` (#1058) |
   | prefiltro delle notizie (#1057) | nessuno: i titoli arrivano in un file scritto dalla skill |

   I testi delle regioni non sono più un compito candidato (26/12/2026): li
   scrive l'AI esterna, che li invia a `limen-ops` con i controlli di sempre.

   L'analisi delle immagini satellitari (#1072) resta **fuori da questo ADR**: è un modello di
   immagini, non un agente con strumenti. Se una misura le dà un GO, la avvia
   l'AI esterna via MCP quando chiede il report, in un processo separato, con
   una specifica sua. Se un compito dovrà scrivere, avrà un token suo, valido solo per
   gli strumenti di quel compito e revocabile da solo: serve una modifica al
   server e un aggiornamento di questo ADR.
5. **Chi fa cosa.** Il ciclo di calcolo, i testi, la verifica degli eventi e la
   pubblicazione restano alle skill di Claude. Gli agenti dedicati non avviano
   mai un ciclo. Se un domani due client lo chiedessero insieme, il lucchetto di
   `scripts/refresh.sh` ne fa partire uno solo.
6. **Limiti obbligatori** per ogni compito: richieste al modello, chiamate a
   strumenti, token e tempo totale. Un compito senza tutti e quattro non parte.
   I testi letti da fuori (notizie, pagine) sono dati, mai istruzioni.
7. **Nodo spento.** Lo stabilisce **chi legge** il risultato, perché un processo
   fermo non scrive niente. Ogni file porta la data della corsa e un esito
   esplicito; se manca, è incompleto o è più vecchio della corsa attesa, chi legge
   registra `integration.degraded` e lo tratta come «non eseguito», mai come
   «nessun evento» o «nessun pericolo». Poi vale questa tabella.

   | Compito candidato | Senza il nodo |
   |---|---|
   | causa di un disaccordo (#1055) | la regola semplice, o «non classificato» |
   | prefiltro delle notizie (#1057) | nessuno scarto: la skill legge tutte le notizie |

8. **Telemetria spenta** (`PYDANTIC_AI_NO_VERSION_CHECK=1`, nessun esportatore)
   e nessun ritentativo nascosto: `max_retries=0` nel client del modello e
   `retries=0` nell'agente; i ritentativi li conta il compito.

**Garanzie provate nei test.** `tests/unit/test_service_boundaries.py` verifica
che niente sotto `src/limen` importi `dedicati` o uno dei framework più diffusi, e
che niente sotto `dedicati/` importi o dichiari fra le dipendenze Limen, un driver
di database o un SDK cloud, né nomini un token amministrativo, una chiave di un
servizio cloud o le variabili `DB__`. La seconda regola vale dal primo file che
verrà aggiunto. È un controllo sul testo e sugli import diretti: non prova che il
processo non apra altre connessioni, e per quello serve la rete del container.

**Conseguenze.** Con il nodo spento Limen e le skill di Claude funzionano come
prima. Il primo compito porta `dedicati/` dentro `make check` e la CI (ruff, mypy,
test): oggi quei controlli guardano solo `src` e `tests`. Il prezzo è un secondo ambiente Python da aggiornare. L'invariante
sull'AI non cambia: nessun client modifica un punteggio, una classe o
un'allerta.

**Alternative scartate.**

- **Il ciclo di strumenti di `limen-agents`** (`llm/tool_loop.py`): ha già
  tetti su giri, chiamate e tempo, ma non è un client MCP e non ha un tetto di
  token. Estenderlo vorrebbe dire mantenere un framework nostro.
- **Microsoft Agent Framework**: maturo, con l'elenco di strumenti più semplice
  da scrivere. Manca un tetto di token per corsa. È la seconda scelta.
- **OpenAI Agents SDK**: manda le tracce fuori se non si ricorda di spegnerle,
  e parte da un'API che i server locali non sempre hanno.
- **Gli agenti dentro `lab-agents`**: porterebbe un accesso al database e le
  chiavi cloud nello stesso processo dei modelli locali.
