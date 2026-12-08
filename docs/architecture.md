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

* `make up` — avvia lo stack.
* `make init` — pipeline completa: migrate → seed 20 regioni →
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
- **Socket di Docker:** `lab-updater` ha il socket, quindi i poteri di chi lancia lo stack. Tocca solo `lab` e `lab-api` (test in `tests/unit/test_lab_follows_main.py`).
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
   `limen lab params approve ID --note …` dell'operatore. Anche l'operatore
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
- **Allerte pubbliche.** Una versione attiva **non** le cambia: oggi non la
  legge nessun percorso di produzione.

**Cosa resta fuori.**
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
