# Residui dell'epica master #884

L'epica master [#884](https://github.com/agent-engineering-studio/limen/issues/884)
è l'ultima issue aperta del repository: le epiche figlie (#345, #712, #713,
#714, #850 il 10/12/2026; #848, #866 e #618 l'11/12/2026) sono chiuse, e i
loro residui sono stati raccolti in commenti sulla master. Questo documento
prende ogni residuo ancora aperto e dice, per ciascuno, lo stato verificato
(PR e commit), cosa resta, chi o che cosa lo sblocca, i passi per riprenderlo
e il criterio di go/no-go. Redatto l'11 dicembre 2026, sullo stato di `main`
a `44b31ff` (PR #1025). Aggiornato lo stesso giorno a `b361f4b` (PR #1032),
la versione in produzione alla chiusura della master. Dove un numero manca si scrive «da misurare» o «da
chiedere», mai una stima spacciata per misura.

Le voci di piattaforma (#618) hanno già i loro documenti:
[pubblicazione-vps.md](./pubblicazione-vps.md),
[esercizio-e-comunita.md](./esercizio-e-comunita.md),
[opendecision.md](./opendecision.md) e
[ADR 0002](./adr/0002-account-e-contributi.md). Qui non si ripetono.

## Quadro

| Voce | Dove si traccia | Stato | Sblocca | Sezione |
|---|---|---|---|---|
| Archivio EGMS: token CLMS rifiutato | [egms-client#55](https://github.com/agent-engineering-studio/egms-client/issues/55), [#62](https://github.com/agent-engineering-studio/egms-client/issues/62) | bloccata (sonda dell'11/12 alle 15 UTC: 503, token 403) | il servizio CLMS (`land.copernicus.eu` risponde 503) | [§1.1](#11-egms-token-clms-rifiutato-egms-client55-e-limen-core42) |
| Misura del moto as-of sulle frane | [limen-core#42](https://github.com/agent-engineering-studio/limen-core/issues/42) | bloccata su egms-client#55 | lo stesso | [§1.1](#11-egms-token-clms-rifiutato-egms-client55-e-limen-core42) |
| Catalogo dei layer EEA | [imageserver-export#3](https://github.com/agent-engineering-studio/imageserver-export/issues/3) | parte 1 rilasciata (0.5.0), resto bloccato | il server ImageServer dell'EEA (503) | [§1.2](#12-imageserver-eea-503-imageserver-export3-e-5) |
| Due pixel diversi fra due esportazioni | [imageserver-export#5](https://github.com/agent-engineering-studio/imageserver-export/issues/5) | bloccata | lo stesso | [§1.2](#12-imageserver-eea-503-imageserver-export3-e-5) |
| Agenti di ricerca: ground truth, failure, reviewer, knowledge | limen-agents [#16](https://github.com/agent-engineering-studio/limen-agents/issues/16)–[#19](https://github.com/agent-engineering-studio/limen-agents/issues/19) (chiuse) | rilasciati in **0.8.0** e fissati in Limen (PR #1027); adottato solo l'estrattore, spento di default; braccio `live` non misurato | la misura `live` su un host con il gateway | [§2.1](#21-limen-agents-1619-rilascio-pin-adozione-braccio-live) |
| Falso positivo del reviewer su «sotto 0,5» | [limen-agents#18](https://github.com/agent-engineering-studio/limen-agents/issues/18) | da risolvere prima dell'adozione | una scelta in Limen o nella libreria | [§2.2](#22-il-falso-positivo-sotto-05-del-reviewer) |
| Analoghi storici; meta-apprendimento | [limen-ml#16](https://github.com/agent-engineering-studio/limen-ml/issues/16), [limen-ml#17](https://github.com/agent-engineering-studio/limen-ml/issues/17) (chiusa) | #17 unita (limen-ml PR #24, NO-GO per Limen oggi); #16 in revisione | la PR di #16 | [§2.3](#23-limen-ml16-e-17-in-corso) |
| TerraMind congelato su CPU | [copernicus-ems#32](https://github.com/agent-engineering-studio/copernicus-ems/issues/32) (chiusa) | stima consegnata, misura non fatta | approvazione dello scarico (~0,35 GB); **prima del ~2/2/2027** | [§3.1](#31-terramind-congelato-su-cpu-prima-che-scada-ems-data) |
| Ombra ML da riaddestrare dopo il TWI | #1006 (unita) | da fare | `limen train` su un host con i dati, dopo il bootstrap `twi` | [§3.2](#32-ombra-ml-riaddestrata-dopo-il-twi-1006) |
| Latenza della situazione regionale alla prima chiamata | PR #1019, #1021, #1031 | misurata: 4,8–5,1 s a freddo, 0,02–0,4 s in cache | una decisione (calcolo a fine sweep) | [§3.3](#33-situazione-di-una-regione-la-prima-chiamata) |
| Cancelli UI G0, G1, G5, G6 | #848 (chiusa) | prima passata fatta (#1028), difetti corretti (#1029–#1032); route rimanenti e G6 da fare | una sessione con un browser | [§4](#4-cancelli-di-verifica-dellinterfaccia-848) |
| EFFIS nel backtest incendio con le correzioni | #866 (chiusa), PR #1025 | aperto, dichiarato | un abbinamento fra gli strati `nrt.ba.poly` e `modis.ba.poly` | [§5.1](#51-effis-due-strati-due-identificativi) |
| `training_samples` con le correzioni | PR #1009 | da riestrarre | `limen train` (e una decisione sulle righe vecchie) | [§5.2](#52-training_samples-e-le-correzioni) |
| Letture grezze rimaste (non misure) | PR #1009, #1011, #1017 | aperto | una PR piccola | [§5.3](#53-letture-grezze-rimaste) |
| `ALERT__LEVEL=comune`, HAND vero, rarità della pioggia prevista | commenti su #884 | decisione / limite dichiarato | il curatore | [§6](#6-altre-voci-dei-commenti-della-master) |

Voci dei commenti della master **già chiuse** dopo il commento che le
elencava, quindi escluse: overlay delle correzioni nel backtest V1 e nelle
etichette ML (PR #1009), diagnostiche attraverso l'overlay (PR #1011, #1017),
correzioni per alluvione e incendio, doppioni fra registri,
`geographic_accuracy` dell'evento spostato (PR #1025), attore MCP senza
prefisso `ai:` (commit `1e65882`, nella PR #1025), nomi `limen-worker`
nell'export Azure (commit `aebaaab`: `infra/cloud/azure` usa `limen-core`).

---

## 1. Bloccate da servizi esterni

Nessuna di queste voci ha un difetto nel codice di Limen o delle librerie: un
servizio europeo non risponde. Si riprendono quando le sonde qui sotto danno la
risposta attesa.

### 1.1 EGMS: token CLMS rifiutato (egms-client#55 e limen-core#42)

**Stato.** Il controllo settimanale `live.yml` di egms-client fallisce dal
30/11/2026. Diagnosi del 3/12: l'endpoint del token
`https://land.copernicus.eu/@@oauth2-token` risponde con la pagina nginx
`403 Forbidden` anche a un'asserzione **inventata**, da CI e da una rete di
casa, con qualunque `User-Agent`; un endpoint funzionante risponderebbe con un
errore JSON. Il notebook ufficiale `copernicus-land/egms-api` usa lo stesso
flusso, quindi il client non è la causa. Dal 5/12 `land.copernicus.eu` stesso
risponde 503; ancora così l'11/12. egms-client 0.13.1 (PR #61) dice nel
messaggio d'errore che l'endpoint rifiuta tutti, e `live.yml` chiede prima al
token, così un'interruzione non si legge come «l'archivio è cambiato».

limen-core#42 (il moto as-of distingue le celle franose?) è pronta e non
eseguita: il benchmark è in limen-core#58 (`limen_core.motion_benchmark`,
`benchmarks/egms_motion.py`), i poligoni IFFI si trovano (limen-core#60: 1982
nel riquadro dell'Appennino bolognese, 1434 lenti), e si ferma allo scarico
EGMS, che vuole le serie L3 U complete (il CSV di ~250 MB per tile).

**Chi sblocca.** Il CLMS. Il passo indicato nel commento del 3/12 è chiedere
all'helpdesk CLMS se l'endpoint è stato spostato o filtrato: **da chiedere**,
non risulta fatto. Rigenerare la chiave non serve finché una richiesta non
valida è rifiutata nello stesso modo.

**Sonde per sapere se è tornato.**

```bash
# il sito: oggi 503
curl -s -o /dev/null -w '%{http_code}\n' https://land.copernicus.eu/

# il token, con un'asserzione inventata: oggi 403 con una pagina HTML;
# tornato = un errore JSON (invalid_grant o simile), non una pagina web
curl -s -X POST https://land.copernicus.eu/@@oauth2-token \
  -d 'grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer' \
  -d 'assertion=invalid' | head -c 300; echo

# il controllo vero, con la chiave di servizio nei segreti del repository
gh workflow run live.yml -R agent-engineering-studio/egms-client
gh run list -R agent-engineering-studio/egms-client --workflow live.yml -L 1
```

**Come riprendere.**

1. Un `live.yml` verde chiude egms-client#55 (la issue resta aperta fino ad
   allora, per scelta).
2. Per limen-core#42, con una chiave CLMS funzionante in `EGMS_SERVICE_KEY`,
   dal checkout di limen-core:

   ```bash
   uv run --group measure python benchmarks/egms_motion.py \
     --box 11.0 44.2 11.15 44.3 --area bologna \
     --data "$DATA_ROOT/egms-client" --fetch --out egms-motion.json
   ```

   Le tile vanno scaricate con `egms_client.offline.init` e `keep` che include
   `csv` in `$DATA_ROOT/egms-client` (skill di egms-client, egms-client#60).

**Go/no-go.** Il benchmark dà un'AUC con intervallo bootstrap al 95 % per
regione. **Nessun lettore `insar_*` nuovo in Limen finché un intervallo non
sta tutto sopra 0,5** (commento su limen-core#42). Un intervallo che tocca 0,5
è un NO-GO, non un «quasi».

### 1.2 ImageServer EEA: 503 (imageserver-export#3 e #5)

**Stato.** La parte 1 del catalogo è in imageserver-export 0.5.0 (PR #28):
`imageserver_export.catalog` con il solo `HRL_ImperviousnessDensity_2018`,
usato come `valid_range` di default. Le altre voci aspettano di poter
registrare i layer dal server
`image.discomap.eea.europa.eu/arcgis/rest/services/GioLandPublic`, che risponde
503 dal 5/12 e ancora l'11/12. La #5 (due esportazioni identiche dell'Italia
del 4/11 diverse in 2 pixel, riga 13012, colonne 7918–7919, 240 contro un
valore valido) ha lo script pronto e non eseguito.

**Chi sblocca.** L'EEA. Nessuna azione nostra oltre la sonda.

**Sonda.**

```bash
# oggi 503; tornato = 200 con un JSON che elenca i servizi
curl -s -o /dev/null -w '%{http_code}\n' \
  'https://image.discomap.eea.europa.eu/arcgis/rest/services/GioLandPublic?f=json'
```

**Come riprendere**, dal checkout di imageserver-export:

```bash
# #3: registra descrizioni e tabelle degli attributi, scrive catalog_draft.json
uv run python tests/live/record_layers.py
# una persona rilegge la bozza contro la documentazione dei prodotti,
# corregge, aggiunge le voci al catalogo e committa le registrazioni

# #5: la finestra 64×64 e la tile 2048 px, dieci volte ciascuna
uv run python tests/live/repeat_window.py --runs 10 --json report.json
```

**Go/no-go.**
- #3: una voce entra nel catalogo solo dopo la revisione di una persona; la
  bozza di `record_layers.py` è un'ipotesi.
- #5: stessi valori a ogni corsa in entrambi i modi ⇒ il server è
  deterministico e la differenza di novembre era transitoria. Cambi solo nel
  modo `tile` ⇒ effetto dell'estensione della richiesta. Cambi in entrambi ⇒
  il server non è deterministico in quel punto e il test live tiene le
  tolleranze. In tutti i casi va scritto nella issue prima di chiuderla.

---

## 2. Contratti delle librerie: rilascio, adozione, misure

### 2.1 limen-agents #16–#19: rilascio, pin, adozione, braccio `live`

**Stato.** L'11/12 sono stati uniti su `main` di limen-agents quattro
contratti, e chiuse le issue con l'epica #13:

| Issue | PR (commit) | Modulo | Valutazione offline |
|---|---|---|---|
| #16 Ground truth | #25 (`b25777e`) | `limen_agents.ground_truth`: `extract_candidates`, `extract_by_rules`, `ChatEventExtractor` | `docs/ground-truth-eval.md`: regole 8/9 eventi, 1 falso positivo; 77 trappole su 77 rifiutate |
| #17 Failure intelligence | #27 (`cf3a943`) | ipotesi falsificabili su un `FailureDossier` deterministico | `docs/failure-eval.md` |
| #18 Scientific reviewer | #26 (`f44cac3`) | `check_report` (10 regole, le sole che decidono), `review_report` con critica consultiva | `docs/reviewer-eval.md` |
| #19 Knowledge agent | #28 (`eed7bf8`) | `limen_agents.knowledge`: bozze con citazioni verificate | `docs/knowledge-eval.md` |

**Aggiornamento dell'11/12, sera.**
- **Passi 1 e 3 fatti.** limen-agents **0.8.0** è su PyPI (PR #29, tag
  `v0.8.0`). Limen la fissa con `~=0.8.0` (PR #1027), in produzione da
  `sha-28ab46e`.
- **Passo 4 fatto solo per la ground truth.** `LLM__EVENTS_EXTRACTOR=batch|chat`,
  con default `batch`. Failure, reviewer e knowledge non sono adottati.
- **Passo 2 ancora bloccato.** Il gateway non risponde. Lo stato per gate è nel
  registro su limen-agents#24.

Il testo che segue è lo stato del mattino, lasciato per i passi.

L'ultimo rilascio era **0.7.1** (tag `v0.7.1`, `version = "0.7.1"` nel
`pyproject.toml` di `main`), e Limen la fissava con `~=0.7.1` in tre punti del
suo `pyproject.toml`. Nessuno dei moduli nuovi era importato da Limen. In tutte e
quattro le valutazioni il braccio `live`, cioè un modello vero, **non è stato
eseguito**: sull'host dove giravano il gateway `:8091` non rispondeva.
L'epica operativa [limen-agents#24](https://github.com/agent-engineering-studio/limen-agents/issues/24)
resta aperta e segue questa voce.

**Chi sblocca.**
- Il rilascio: un'autorizzazione del curatore, come per 0.7.0 e 0.7.1.
- La misura `live`: una sessione su un host dove il gateway LiteLLM risponde
  (`curl -s http://127.0.0.1:8091/v1/models`), con modelli locali del
  catalogo `ModelCandidate`. Quali modelli: **da decidere**, nessuno è stato
  sondato finora (`docs/misure/ai-locale-878.md`).

**Passi, nell'ordine.**

1. **Rilascio di limen-agents**, dal suo checkout: bump di `version` nel
   `pyproject.toml` e voce in `docs/changelog.md` in una PR «chore: release»,
   poi il tag; `release.yml` pubblica su PyPI al push di un tag `v*`. Il numero
   della versione è **da decidere** (quattro moduli nuovi: una minore).

   ```bash
   make check
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```

2. **Misura `live`**, sullo stesso checkout e sull'host con il gateway, un
   modello alla volta, prima di ogni adozione che usi un modello. Comandi
   presi dai `docs/*-eval.md` della libreria:

   ```bash
   uv sync --locked
   uv run python -m evals.ground_truth.run --base-url http://127.0.0.1:8091 --model <modello locale>
   make eval-failure   ARGS="--base-url http://127.0.0.1:8091 --model <modello locale>"
   make eval-reviewer  ARGS="--base-url http://127.0.0.1:8091 --model <modello locale>"
   uv run python -m evals.knowledge.run   --base-url http://127.0.0.1:8091 --model <modello locale>
   ```

   Con un nome del gateway instradato a Claude la misura costa e passa dal
   tetto mensile: per una misura di modelli locali va usato un nome locale, o
   `LLM__LOCAL_ONLY=true` dal lato di Limen. Il report di ogni corsa va
   archiviato accanto al `docs/*-eval.md` corrispondente, con il confronto
   contro la riga `rules`.

3. **Pin in Limen**: `~=0.7.1` → la versione nuova nei tre punti del
   `pyproject.toml`, `uv lock`, `make check`. Una PR solo per il pin.

4. **Adozione per ruolo**, una PR per ruolo, ognuna dietro un'impostazione in
   `Settings` spenta di default (nome inglese, **da creare**: oggi non esiste),
   e con un modello **solo in `lab-agents`**: i confini di
   `tests/unit/test_service_boundaries.py` valgono anche per i moduli nuovi.

   | Ruolo | Dove entra in Limen | Cosa si accende | Prima di accenderlo |
   |---|---|---|---|
   | Ground truth | `src/limen/api/jobs/raccolta_eventi.py` (`limen collect-events`) | `ChatEventExtractor` al posto dell'estrattore batch Anthropic | una settimana di titoli veri affiancata al percorso batch, con la conferma a due testate di Limen |
   | Failure | `src/limen/core/failure_intelligence.py`, `limen failure-report` | ipotesi della libreria sui dossier, solo proposte | il braccio `live` contro la riga `rules` su dossier veri del **solo periodo di calibrazione** |
   | Reviewer | `src/limen/core/lab_review.py`, `limen lab review` | prima `check_report` senza modello, con le liste di chiavi di `config/lab_review.yaml`; la critica di un modello dopo | il falso positivo di [§2.2](#22-il-falso-positivo-sotto-05-del-reviewer) |
   | Knowledge | `src/limen/core/lab_book.py`, `limen lab book` | bozze di pagine del libro dai report di `docs/misure` | nessuna pubblicazione senza una persona: la libreria non ha un percorso di pubblicazione e Limen non deve aggiungerlo |

**Go/no-go** (dalle sezioni «GO / NO-GO» dei quattro report della libreria):
- **GO** per i contratti, per le regole senza modello (`extract_by_rules`,
  `check_report`, `draft_by_rules`) e per bozze o consigli con le regole come
  fallback.
- **NO-GO** a sostituire l'estrattore batch, a mandare ipotesi di un modello
  nella coda del laboratorio senza un controllo, a fidarsi della critica o
  delle bozze di un modello, finché il braccio `live` non è stato eseguito e
  confrontato con la riga `rules`. Un modello che non batte le regole sulla
  stessa suite resta spento.

### 2.2 Il falso positivo «sotto 0,5» del reviewer

**Stato.** Nella valutazione del reviewer (`docs/reviewer-eval.md` di
limen-agents) il report vero `docs/misure/misura_coltivi_2023_2024-2026.md`
scrive «AUC 0.389 … (sotto 0,5: più coltivo, meno incendi)». 0,5 è l'AUC del
caso, non una metrica del report, e la regola `unsupported_number` lo segnala;
la regola è bloccante, quindi il verdetto è `blocking_failures` dove
l'annotazione dice `warnings`.

**Chi sblocca.** Una scelta, da fare nella PR di adozione del reviewer. Le due
strade indicate dalla libreria:
- Limen manda la costante nelle metriche del report (`"chance_auc": 0.5`), così
  il numero è sostenuto;
- oppure `unsupported_number` diventa non bloccante in `ReviewConfig.blocking`.

La prima tiene la regola severa sugli altri numeri; la seconda la indebolisce
per tutti. **Da decidere.**

**Go/no-go.** Il reviewer non entra in `lab_review` finché il report dei
coltivi non dà `warnings` con la configurazione scelta.

### 2.3 limen-ml#16 e #17: in corso

- [limen-ml#16](https://github.com/agent-engineering-studio/limen-ml/issues/16),
  analoghi storici e spiegazioni riutilizzabili (P1): **in revisione**. Il
  commit `f703426` sul ramo `feat/analogues` attende la PR e i controlli. Dipende da limen#829, #828 e #875 (chiuse). Consegna:
  kNN con tempo di disponibilità stretto, stesso episodio e dati tenuti fuori
  esclusi, guadagno misurato a pari carico; nessuna promozione.
- [limen-ml#17](https://github.com/agent-engineering-studio/limen-ml/issues/17),
  meta-apprendimento degli esperimenti (P2): **chiusa** con la PR #24 di
  limen-ml (`limen_ml.warmstart`, report in `docs/api/warmstart.md`). Su storie
  sintetiche, con campagne collegate la partenza calda dimezza il rimpianto
  mediano a pari budget (da 0,90 a 0,26). Con campagne scorrelate non porta
  nulla, con storie etichettate male peggiora. **NO-GO per Limen oggi**:
  c'è una sola configurazione di campagna e nessuna campagna finita, contro le
  3 comparabili richieste. In più la campagna frane vaglia tutta la griglia,
  quindi l'ordine di partenza non cambia il vincitore (1600 mondi su 1600).
  Limen non cambia nulla e non c'è un rilascio.

Quando una delle due chiude, la riga qui va aggiornata con la PR, la versione
rilasciata di limen-ml (oggi Limen fissa `~=0.4.0`) e il GO/NO-GO del report.

---

## 3. Misure da eseguire

### 3.1 TerraMind congelato su CPU, prima che scada `ems-data`

**Stato.** copernicus-ems#32 chiusa l'11/12 con la stima (PR #55:
`docs/eo-finetuning-estimate.md` e l'harness `benchmarks/frozen_probe.py`).
Verdetto: **GO solo come misura** con TerraMind base congelato su CPU, 0 PU e
0 €; **NO-GO** per il fine-tuning e per le griglie a 20 m e 10 m finché la
misura a 40 m non passa il cancello. I dati sono l'artifact `ems-data` del run
`41853533004` di copernicus-ems (circa 175 MB): GitHub lo tiene 90 giorni,
fino al **~2 febbraio 2027**; dopo, ricostruirlo costa di nuovo ~187 PU.

**Chi sblocca.** L'approvazione del curatore allo scarico una tantum dei pesi
di TerraMind base: ~0,35 GB stimati da 86 M parametri × 4 byte (la dimensione
del file non è stata controllata). Senza approvazione la misura non parte.

**Passi.**

```bash
# 1. mettere i dati al sicuro prima della scadenza, in una cartella nuova
mkdir -p "$DATA_ROOT/copernicus-ems/ems-data"
gh run download 41853533004 -R agent-engineering-studio/copernicus-ems \
  -n ems-data -D "$DATA_ROOT/copernicus-ems/ems-data"

# 2. l'harness, senza modello e senza rete
uv run pytest tests/test_frozen_probe.py
```

3. Scaricato TerraMind base (dopo l'approvazione), un notebook avvolge
   l'encoder nel protocollo `Embedder` dell'harness, calcola gli embedding dei
   404 chip e dei loro passaggi pre-evento, e fa girare
   `leave_one_activation_out` con TerraMind e con lo stub `BandStatsEmbedder`
   sugli stessi fold. Il notebook è **da scrivere** (la stima dice circa un
   giorno). I tempi della stima (1,5–5 min per 808 chip) poggiano su un
   throughput CPU ipotizzato: il primo numero da riportare è quello vero.

**Go/no-go** (`gate()` dell'harness): **GO** solo se il CSI indipendente
complessivo supera 0,228 di almeno 0,05 **e** almeno metà dei fold con
alluvione indipendente supera 0,228; **non misurato** se nessun fold ha
alluvione indipendente, mai zero. Un probe sotto lo stub è un NO-GO per il
modello su questi dati. Anche un GO arriverebbe a Limen solo come verità
osservata migliore per verificare le previsioni, caricata come dato: Limen non
cambia nulla per adottarlo.

### 3.2 Ombra ML riaddestrata dopo il TWI (#1006)

**Stato.** La PR #1006 (unita il 10/12) aggiunge il passo `twi` al bootstrap
statico: prima `cell_static_factors.twi` restava sempre NULL. Lo sfidante ML in
ombra legge `static.twi` e oggi riceve 0 quando è NULL
(`src/limen/core/scoring/ml_engine.py`); dopo il bootstrap vedrà valori veri,
cioè una distribuzione diversa da quella su cui è stato addestrato. Il passo
non è stato eseguito su nessun database nella PR. Se sul server sia già girato:
**da verificare**.

**Chi sblocca.** Una sessione sul server con i dati e il DTM, a un'ora senza
backtest in coda e mai durante un `load_static_data.sh` già in corso.

**Passi.**

```bash
docker exec limen-core limen data-status          # la riga twi: caricata o no
scripts/load_static_data.sh                       # se manca: l'unica strada per i dati statici
# poi, prima di riaddestrare, la §5.2 su training_samples
docker exec -e LIMEN_TRAIN_HAZARD=landslide limen-core limen train
```

`limen train` estrae i campioni e addestra (LightGBM e MLflow). Il riaddestramento
non promuove: il cancello di validazione mette solo il tag, la metà backtest
è `limen backtest` con `LIMEN_BACKTEST_CHALLENGER` (fuori dal laboratorio,
che la rifiuta), e la transizione di stage in MLflow resta manuale
(`docs/ml.md`).

**Go/no-go.** Il confronto con lo sfidante attuale si fa solo dopo il
riaddestramento: confrontare un modello addestrato senza TWI su celle che ora
lo hanno misura la deriva, non il modello. Il campione V1 non si tocca.

### 3.3 Situazione di una regione: la prima chiamata

**Stato.** `/api/situation/aoi/{id}` misurava 3,3–4,7 s su Puglia e Sicilia
(PR #1021). Con la PR #1021 il documento sta in `app_cache` per 300 s, con la
chiave legata all'ultimo sweep, e le query fanno una passata sola per tabella;
in cache la Puglia scende da 5 s a 0,03 s (commento di chiusura di #618). La
**prima chiamata dopo uno sweep**, cioè a cache vuota, è stata misurata
l'11/12 alle 15:19 UTC su `sha-b361f4b`, durante uno sweep:

| Regione | A freddo | In cache |
|---|---|---|
| Puglia | 5,1 s | 0,39 s |
| Sicilia | 4,8 s | 0,02 s |

Dalla PR #1031 la chiave arrotonda l'ultimo calcolo a 15 minuti. Prima, durante
uno sweep, ogni richiesta trovava una chiave nuova e ricalcolava. Con la stessa
correzione il report nazionale è sceso da 36–38 s a 7,5 s a freddo e a 0,03 s
in cache, e la lista dei comuni a 0,04 s in cache (PR #1029).

**Passi**, sul server, subito dopo uno sweep orario (la chiave cambia):

```bash
for aoi in it-puglia it-sicilia; do
  for i in 1 2; do
    curl -s -o /dev/null -w "$aoi $i %{http_code} %{time_total}s\n" \
      "http://127.0.0.1:8080/api/situation/aoi/$aoi"
  done
done
```

La prima riga per regione è il costo a freddo, la seconda quello in cache.

**Go/no-go.** Da fissare con il numero in mano: la PR non dichiara una soglia.
Se il costo a freddo resta nell'ordine dei secondi, la strada è calcolare il
documento alla fine dello sweep invece che alla prima richiesta; è una
decisione, non un difetto, perché la risposta resta corretta.

---

## 4. Cancelli di verifica dell'interfaccia (#848)

**Stato.** #848 è chiusa l'11/12 con tutte le sotto-issue chiuse (ultime PR
#1004–#1019, distribuite su `sha-f8919ff`). I suoi cancelli G2, G3 e G4
riguardano il contenuto e sono coperti dai test delle PR; G0, G1, G5 e G6
chiedono una verifica che i test non fanno.

**Prima passata (11/12).** [`verifica-ui-2026-12.md`](./verifica-ui-2026-12.md),
con lo script `frontend/e2e/verifica-ui.mjs` (Playwright nel container):
13 viste su desktop nei due temi, mappa, scheda cella, laboratorio e dossier
anche su tablet e mobile, IT/EN su due viste, tastiera, axe-core e i tempi che
fanno da base per G5. Non copre ancora tutte le route dell'elenco sotto.
I difetti trovati sono corretti e distribuiti:
- **#1029**: prestazioni del report nazionale, della lista dei comuni e delle
  tile dei layer nuovi;
- **#1030**: contrasto, controlli annidati, fuoco, dimensione dei bersagli,
  tabelle scorrevoli e sovrapposizioni;
- **#1032**: le cifre per classe di rischio nel tema chiaro, sopra 4,5:1.

Il «dopo» di axe è nella sezione «Correzioni» del rapporto.

**Chi sblocca.** Una sessione con un browser vero su un'istanza con dati
(produzione o una copia), da una persona o da Claude con un browser. Sull'host
non c'è Node: i gate della SPA girano in `node:22` (non alpine).

**Passi.**

1. **G0, baseline documentata.** Inventario di route, componenti e sorgenti,
   con screenshot reali. Le route della SPA oggi: `#/mappa`, `#/dashboard`,
   `#/regioni`, `#/italia`, `#/workspace`, `#/fonti`, `#/livelli`, `#/meteo`,
   `#/atlante`, `#/osservatorio`, `#/verifiche`, `#/lab`, `#/laboratorio`,
   `#/modello`, `#/diagnostica-ml`, `#/come-funziona`, `#/integrazioni`,
   `#/documentazione`, `#/notifiche`, `#/sensori`, `#/installazione`,
   `#/partecipare`, `#/privacy`. Gli screenshot esistenti in
   `docs/images/screenshots/` sono quattro viste (home, dashboard Italia e
   celle, regioni da guardare): il resto manca.
2. **G1, shell e tema.** Per ogni route: 1440×900, 768×1024, 390×844; tema
   chiaro e scuro; IT ed EN; navigazione da tastiera con il focus visibile;
   un deep link per route che si riapre uguale; classi e colori della scala di
   rischio invariati (la scala la controlla già `risk-colors.test.ts`).
3. **G5, test e prestazioni.** I gate della SPA (`npm test`, `npm run lint`,
   `npm run build` in `node:22`) e le misure prima/dopo **sullo stesso
   ambiente**: per esempio tempo al primo disegno della mappa e peso del
   bundle di `dist/`. Un «prima» oggi non c'è: la prima corsa fa da base e va
   scritta come tale, non come confronto.
4. **G6, documentazione.** Guida e libro per le funzioni nuove di #848. Una
   ricerca nel testo l'11/12 non trova in `docs/guida/` né il confronto
   affiancato di due mappe (PR #1016), né i livelli «Rarità della pioggia
   caduta» (PR #1015), «Quota sul fondo valle (≈ HAND)» e «Qualità della
   copertura dei dati» (PR #1018), né il dossier PDF dei comuni (PR #1012), né
   lo storico delle chiamate alle fonti (PR #1014). Il libro cita la rarità
   (appendice E) e il fondo valle (cap. 03) come concetti, non come livelli
   della mappa. La guida si aggiorna con la skill `limen-wiki` (IT ed EN).

**Dove scrivere l'esito.** Gli screenshot in `docs/images/screenshots/`
(stesso schema di nomi, `.it.webp` per l'italiano); le misure in un report di
`docs/misure/`.

**Go/no-go.** Ogni cancello passa o elenca i difetti trovati, ciascuno come
voce da correggere. Un cancello non verificato si scrive «non verificato»,
mai spuntato.

---

## 5. Residui della verità nel laboratorio (#866, PR #1025)

### 5.1 EFFIS: due strati, due identificativi

**Stato.** Con la PR #1025 le date corrette valgono in `backtest-wildfire` per
i catasti regionali (`catasti:<id>`, nel giorno civile italiano). I perimetri
EFFIS restano alla data della fonte: il catalogo della verità legge lo strato
`nrt.ba.poly`, mentre il backtest legge `v_fire_perimeters`
(`ms:modis.ba.poly`). Gli identificativi dei due strati non coincidono e la
data del perimetro modis è diversa, quindi una correzione su un evento EFFIS
del catalogo non ha una riga del backtest a cui applicarsi. Il testo della CLI
e dell'MCP lo dice (`src/limen/cli/backtest_wildfire.py`).

**Chi sblocca.** Una regola di abbinamento fra i due strati, da progettare e
misurare. Non esiste ancora.

**Passi.** Prima di scrivere codice, misurare quanti perimetri dei due strati
si sovrappongono nello stesso comune e in una finestra di giorni, su una
**copia** del database (nessuna geometria pesante sulla produzione): è la
misura che dice se un abbinamento spaziale e temporale è univoco abbastanza.
Il numero è **da misurare**.

**Go/no-go.** Se l'abbinamento non è univoco per la grande maggioranza dei
perimetri, l'EFFIS resta fuori dalle correzioni del backtest e si continua a
correggere attraverso i catasti; un abbinamento ambiguo sposterebbe la data di
un incendio diverso.

### 5.2 `training_samples` e le correzioni

**Stato.** Dalla PR #1009 il feature store legge le frane attraverso
`event_corrections` (`_load_positives`): un doppione esce, una data corretta
sposta l'ancora, un comune corretto porta l'etichetta nella cella del comune
nuovo. I `training_samples` **già estratti** non cambiano finché non si fa una
nuova estrazione. In più, l'estrazione fa un upsert su
`(cell_id, hazard_type, valuation_time, label_source)` e né
`training_samples_repo` né il feature store cancellano righe: una riga
positiva di un evento che una correzione toglie (doppione) o sposta (altra
cella, altra data) resta dalla vecchia estrazione anche dopo la nuova.

**Chi sblocca.** Una decisione su come togliere le righe vecchie, poi la
riestrazione (che `limen train` fa da sé, [§3.2](#32-ombra-ml-riaddestrata-dopo-il-twi-1006)).

**Passi.**
1. Contare le righe interessate, in sola lettura (`db-inspector`, con
   l'approvazione per il DB operativo): positivi `label_source = 'italica'` la
   cui cella e il cui tempo non corrispondono più a un positivo del catalogo
   corretto. Numero **da misurare**.
2. Se sono zero, basta la riestrazione. Se non lo sono, scegliere fra una
   cancellazione dei positivi delle frane prima dell'estrazione (attenzione:
   l'arricchimento della pioggia CERRA costa ore e l'upsert oggi lo preserva)
   e una marcatura delle righe orfane. Una PR con il suo test.
3. Riestrarre e riaddestrare insieme al TWI ([§3.2](#32-ombra-ml-riaddestrata-dopo-il-twi-1006)).

**Go/no-go.** Nessun confronto fra sfidante e V1 su etichette che mescolano
estrazioni prima e dopo le correzioni.

### 5.3 Letture grezze rimaste

**Stato.** Dopo le PR #1009, #1011 e #1017 le misure leggono la verità
attraverso le correzioni. Il commento dell'11/12 sulla master lascia sui dati
grezzi due letture che non sono misure:
- il resoconto radar del singolo evento: `src/limen/cli/resoconto_radar.py`
  legge `verifiche_eventi` per `slug`;
- il conteggio di testa della dashboard del laboratorio:
  `verifiche_eventi_repo.count_by_esito()`, usato da
  `src/limen/lab_api/dashboard.py` e da `src/limen/cli/registra_verifica.py`.

Rileggendo il codice per questo documento ne risulta una terza, non elencata
nel commento: `src/limen/data/repos/zone_franose_repo.py` elenca le frane di
una cella o di un comune da `landslide_events` senza l'overlay (la pioggia per
le zone franose esposta da API e MCP). Anche questa non è una misura.

**Chi sblocca.** Una PR piccola, con la scelta per ciascuna: passare dalla
sottoquery corretta (`overlaid_verifications`, `landslide_overlay`) o restare
grezza per scelta e dirlo nel docstring.

**Per ricontrollare l'elenco:**

```bash
grep -rn -i "from verifiche_eventi\|from landslide_events\|from candidati_eventi" \
  src/limen --include=*.py
```

e confrontare ogni riga con l'elenco «grezze per scelta» della PR #1009
(scritture, ingestione, la sorgente del catalogo, la validazione delle
correzioni).

**Go/no-go.** Un conteggio di testa che non vede i doppioni sovrastima il
totale: accettabile solo se la dashboard lo dichiara come conteggio delle
segnalazioni, non degli eventi.

---

## 6. Altre voci dei commenti della master

- **`ALERT__LEVEL=comune`.** L'allerta per comune è calcolata e pubblicata come
  informativa; il livello pubblico resta `cell`. Il controllo «#891
  Checkpoint produzione frane v1.1 · 5/12–11/12» del laboratorio non parte
  prima dell'11/12 alle 14:00 UTC; la prova del 9/12 sulla finestra 1–8/12 era
  **inconcludente** (3 comuni verificabili, ne servono 5). Il passaggio resta
  un consiglio nel report: lo decide il curatore, cambiando il `.env` e
  riavviando core a un'ora calma, dopo il confronto di carico e
  l'`EXPLAIN ANALYZE` su una copia (runbook, commento della master sulla
  riorganizzazione #963).
- **HAND vero e poligoni dei bacini** (#848): non calcolati; il livello usa la
  quota sul fondo valle (#469) come approssimazione. Limite dichiarato,
  nessuna azione decisa.
- **Rarità della pioggia prevista** (#848): la rarità c'è solo per la pioggia
  caduta, nessun tempo di ritorno sulla prevista. Limite dichiarato, nessuna
  azione decisa.

## Chiusura della master

La master si può chiudere quando ogni voce di questo documento ha un posto
dove proseguire: le voci delle librerie hanno la loro issue aperta
(egms-client#55 e #62, limen-core#42, imageserver-export#3 e #5, limen-ml#16,
limen-agents#24), e le altre sono qui con i passi. Questa condizione vale
dall'11/12/2026 sera, e la master si chiude con un rimando a questo documento. Un risultato nuovo
(una sonda che torna, una misura fatta, un rilascio) aggiorna la riga del
quadro con la PR o il commit, come per i documenti della #618.
