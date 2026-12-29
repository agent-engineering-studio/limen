# Integrazioni: API, MCP & A2A

**Limen si lascia leggere da altri sistemi in cinque modi: un'API REST
pubblica, le tile vettoriali della mappa, un server MCP per i gateway
agentici, il protocollo A2A per l'interoperabilità tra agent e le notifiche
push verso canali esterni.** Tutti sono di sola lettura sul punteggio:
nessuna integrazione può alterare un valore di rischio, e le poche azioni
che scrivono (lanciare un monitoraggio, rigenerare un report, guidare il
laboratorio) stanno dietro un token amministrativo che, se non è impostato,
le spegne.

## Panoramica: cinque modi di leggere Limen

| Superficie | Per chi | Dove | Autenticazione |
|---|---|---|---|
| API REST | applicazioni, script, dashboard | `/api/...` sulla porta 8080 (default) | nessuna |
| Tile vettoriali | mappe web (MapLibre, OpenLayers, QGIS) | pg_tileserv, oppure il proxy `/api/tiles/...` | nessuna |
| MCP `limen-ops` | gateway agentici (OpenClaw, Claude Desktop, …) | `:8766/mcp` | lettura aperta; scrittura con `MCP_ADMIN_TOKEN` |
| MCP `limen-lab` | chi supervisiona il laboratorio | `:8770/mcp` | lettura aperta; scrittura con `LAB__ADMIN_TOKEN` |
| A2A | agent di terze parti | `/.well-known/agent-card.json` + `POST /a2a` | nessuna (solo lettura) |
| Notifiche push | Telegram, MQTT, email, webhook | configurate lato server | il canale stesso |

Tutte leggono gli stessi numeri: quelli che il motore deterministico ha
scritto nell'ultimo giro orario. Nessuna superficie ricalcola un punteggio
al momento della richiesta, quindi due client che chiedono la stessa cella
nello stesso momento ricevono lo stesso valore.

## API REST

**Un'API HTTP/JSON pubblica, senza login, documentata anche in formato
OpenAPI su `/docs`, `/redoc` e `/openapi.json`.** È la stessa che usa la
mappa: non esiste un'API «interna» più ricca di quella pubblica.

Regole comuni a tutte le rotte:

- **Il pericolo** si sceglie con `hazard`, che accetta `landslide`, `flood`
  o `wildfire`; se manca vale `landslide`. Un valore diverso è un `422`.
  Quali pericoli sono attivi in una data installazione lo dice
  `GET /api/hazards`.
- **Le classi** sono cinque: `None`, `Low`, `Moderate`, `High`, `VeryHigh`
  (nessuno, basso, moderato, alto, molto alto); i punteggi vanno da 0 a 1.
- **«Non misurato» non è «calmo».** Quando il segnale dinamico di un
  pericolo non è arrivato (la fonte meteo era giù, per esempio) il
  punteggio vale 0 come quello di una cella tranquilla; per distinguerli le
  risposte portano `measured: false`. Un client che mostra il punteggio
  senza guardare `measured` può dire «nessun pericolo» dove Limen dice «non
  lo so».
- **Degrado.** Quando una fonte esterna manca, le rotte di lettura
  rispondono comunque `200` con un campo vuoto (`null` o `[]`), mai con un
  errore; un `404` vuol dire che la cella, il comune o la regione non
  esistono.
- **Cache.** Molte rotte dichiarano `Cache-Control` (da 30 secondi a un
  giorno): il dato cambia al più una volta l'ora, quindi interrogarle più
  spesso non porta niente di nuovo.
- **Lingua.** Le rotte non hanno un parametro di lingua: i testi arrivano
  con il suffisso della lingua (`briefing_it`, `briefing_en`).

Esempio:

```
curl -s 'http://127.0.0.1:8080/api/aoi/it-puglia/risk/latest?hazard=flood'
```

### Territorio e pericoli

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/aoi` | Le aree monitorate (`id`, `name`, `kind`): una per regione. |
| `GET /api/hazards` | I pericoli calcolabili in questa installazione (`hazard`, `label_it`) e quello di default. |
| `GET /api/legend?hazard=` | Le cinque classi con i loro estremi di punteggio (`lo`, `hi`), il livello di allerta corrispondente e la scheda del modello. Le soglie vengono dallo YAML del pericolo, non sono scritte nel client. |

### Rischio per area e per cella

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/aoi/{aoi_id}/risk/latest?hazard=` | L'ultima valutazione di una regione: ogni cella con punteggio, classe e scomposizione, i conteggi per classe e il racconto (`briefing_it`/`briefing_en`). `briefing_is_fallback: true` vuol dire che il testo è quello deterministico, non quello scritto dall'AI. `404` se la regione non ha ancora valutazioni per quel pericolo. |
| `GET /api/cell/{cell_id}/breakdown?hazard=` | Lo stato attuale di una cella: punteggio, classe, fattori che lo compongono, spiegazione e `measured`. |
| `GET /api/cell/{cell_id}/multi-hazard` | I tre pericoli insieme per una cella: il peggiore, quanti sono almeno moderati e quanti almeno alti, e il dettaglio di ognuno. |
| `GET /api/cell/{cell_id}/history?hazard=&hours=72` | Serie osservata (ultime `hours` ore) e serie prevista (+24/48/72 h) della cella. Una cella sconosciuta dà due liste vuote, non un `404`. |
| `GET /api/cell/{cell_id}/rain-outlook` | Pioggia prevista nelle prossime 48 ore: totale in mm e picco orario. `outlook: null` se la fonte meteo non risponde. |
| `GET /api/cell/{cell_id}/rain-models` | La pioggia delle prossime 72 ore secondo cinque modelli meteo diversi (ICON, Météo-France, ECMWF IFS, GFS, ECMWF AIFS), dal più asciutto al più bagnato: quanto i modelli sono d'accordo. |
| `GET /api/cell/{cell_id}/fwi-normale?fwi=&month=` | Quanto è insolito un valore dell'indice di pericolo incendi (FWI) per quel mese in quel punto: percentile, mediana e 90° percentile della climatologia locale. `normale: null` dove la climatologia non c'è. |
| `GET /api/cell/{cell_id}/forecast-runs?hazard=` | Le ultime corse previsionali archiviate per la cella: per ogni corsa la fascia, quando ha scritto e, per ogni scadenza, il momento di validità e la classe. Lo storico tiene solo le celle da Moderato in su: `stored: false` vuol dire «sotto Moderato o non archiviata», non «Basso». |
| `GET /api/cell/{cell_id}/forecast-horizons?hazard=` | La previsione corrente della cella a +24, +48 e +72 ore, per la scheda: per ogni scadenza uno `state` — `forecast` (valore e classe), `unmeasured` (non misurata: grigia, senza numero), `below` (corsa riuscita, sotto Moderato: lo stato corrente tiene solo da Moderato in su) o `unknown` (nessuna corsa la copre) — con l'ora della corsa e il momento di validità. |
| `GET /api/cell/{cell_id}/susceptibility-experimental` | La suscettibilità alle frane calcolata senza l'inventario IFFI, accanto alla S di produzione. È sperimentale e non entra nel punteggio. |

### Comuni e regioni

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/comuni?hazard=&aoi=&q=&order=now&limit=50` | I comuni da tenere d'occhio, dal più urgente: per ogni comune la classe peggiore, i dettagli per pericolo, la previsione a +24/48/72 h, l'allerta ufficiale del giorno se importata, e l'indice di attenzione (`attention`). Compaiono solo i comuni almeno moderati, salvo una ricerca per nome con `q`. Con `hazard` soglia e ordine guardano solo quel pericolo; con `order=forecast` l'ordine segue la previsione. |
| `GET /api/comune/{istat_code}` | Un comune con le sue celle. `404` se il codice ISTAT non esiste. |
| `GET /api/comune/{istat_code}/geometry` | Il confine del comune in GeoJSON. |
| `GET /api/comune/{istat_code}/history?hours=168` | Serie osservate e previste per pericolo, per i grafici di tendenza. |
| `GET /api/comune/{istat_code}/forecast-runs?hazard=` | Le ultime corse previsionali archiviate per il comune, con la cella peggiore a ogni scadenza; stessa forma e stessa avvertenza della rotta per cella. |
| `GET /api/situation/{istat_code}` | La situazione di un comune nel contratto `limen.situation` (lo usa OpenDecision): classi per pericolo, picco previsto a 72 ore, fonti con data e un'avvertenza. `GET /api/situation/schema` ne dà lo schema JSON. |
| `GET /api/situation/cell/{cell_id}`, `GET /api/situation/aoi/{aoi_id}` | La stessa situazione per una cella da 1 km o per una regione; un pericolo senza il dato esce «non misurato», mai calmo. |
| `GET /api/situation/cap/{kind}/{id}` | La situazione come messaggio CAP 1.2 (esercitazione), restituito e mai inviato. |
| `GET /api/regioni` | Il quadro per regione, dalla più da guardare: pericoli, previsione, comuni, allerta ufficiale di oggi e domani, e il racconto per pericolo con le traduzioni. |
| `GET /api/regioni/rapporto.pdf?aoi=` | Il rapporto PDF di una regione, o di tutte senza `aoi`. Ogni pagina porta l'attribuzione Copernicus. |

L'indice di attenzione di un comune è il più alto tra i pericoli
*misurati*, con un incremento quando più pericoli sono insieme sopra soglia:
non è una somma, e un pericolo non misurato non lo abbassa. Se nessun
pericolo è misurato, `attention` è `null`, non zero.

### Allerte e previsione

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/alerts?hazard=&threshold=High&since_hours=72&limit=200` | Le celle a quella classe o sopra, ordinate per priorità (punteggio pesato per l'esposizione: case, strade, servizi), con il nome del comune. Una soglia non riconosciuta viene letta come `High`. |
| `GET /api/alerts/forecast?hazard=&since_hours=72&limit=50` | Gli avvisi di previsione inviati: regione, pericolo, orizzonte, classe massima, celle coinvolte e testo. Senza `hazard`, tutti i pericoli. |
| `GET /api/alerts/forecast/schedule` | Quando gira la prossima previsione per cella e quando è girata l'ultima per ogni pericolo. |
| `GET /api/comuni/alerts?hazard=&horizon=0&aoi=&only_alerting=false` | Lo stato d'allerta per comune: per ogni comune il valore del giorno sulle celle misurate, la soglia, `alert`, `measured_now` e la classe. `horizon` è 0 (oggi) oppure 24, 48 o 72 ore. `alert: null` vuol dire «non misurato» (anche «non misurato adesso», con `measured_now: false`), mai «nessuna allerta»; un comune assente va letto allo stesso modo. |
| `GET /api/radar/temporali` | I temporali dell'ultimo fotogramma radar DPC (SRI) e dove vanno. Lista vuota se non piove forte, o se il radar non viene letto da più di due giri: vuoto non vuol dire sereno. `GET /api/radar/temporali.geojson` dà gli stessi temporali per la mappa, con la linea fino a dove saranno fra un'ora. |
| `GET /api/ems/attivazioni` | Le attivazioni alluvionali Copernicus EMS in catalogo: acqua osservata dai satelliti, non allerte. |
| `GET /api/ems/attivazioni/{codice}/comuni?formato=json` | I comuni toccati dall'acqua osservata di un'attivazione, con i km² per comune; `formato=csv` per un foglio di calcolo. |
| `GET /api/events-atlas?days=365` | L'atlante degli eventi verificati e delle allerte rimaste senza evento, per la pagina delle verifiche (al massimo 3.650 giorni; in cache per un'ora). |

### Pioggia misurata per zona franosa

I pluviometri delle reti regionali, archiviati ogni notte (oggi ARPA
Lombardia e Meteotrentino, dal 2009). Si chiedono sempre per una zona
franosa, mai per una coordinata: per una cella, o per le celle di un comune
in un'area PAI o a meno di 500 m da una frana IFFI. Indicare `cell_id`
oppure `istat_code`.

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/pluviometri/zona?cell_id=&istat_code=&ore=72&fino_a=` | I tre pluviometri attivi più vicini alla zona (entro `PLUVIOMETRI__RAGGIO_KM`, 5 km), con licenza e attribuzione; per ognuno le cumulate a 1, 3, 6, 24 e 72 ore e l'evento di pioggia con la soglia d'innesco di Caine della macroregione alla sua durata. |
| `GET /api/pluviometri/frane?dal=&al=&cell_id=&istat_code=&ore_prima=72` | Le frane datate della zona, le più recenti per prime (al massimo 20), ciascuna con il pluviometro più vicino e la pioggia delle ore prima. Una frana datata al giorno prende tutto quel giorno. |

Un'ora non misurata resta non misurata: una cumulata con un buco è `null`
con il numero di ore che mancano, e un evento con ore non misurate ha
`almeno: true`, perché il totale è quello misurato. Senza pluviometri
entro il raggio la risposta è `"copertura": "non coperto"`, che non vuol
dire che non piova. L'archivio si aggiorna di notte: per le ultime ore c'è
il radar. Meteotrentino è CC BY 4.0: chi ripubblica i valori cita
«Provincia Autonoma di Trento - Meteotrentino».

### Formati standard: CAP 1.2 e OGC API Features

Per chi ha già un sistema che legge gli standard e non vuole scrivere un
client per Limen.

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/cap` | Feed Atom dei comuni in classe Alta o Molto alta, un messaggio per comune e pericolo, ciascuno con il link al suo CAP. |
| `GET /api/cap/{identificativo}` | Il messaggio **CAP 1.2** (`application/cap+xml`), valido contro lo schema OASIS: area = il comune con il codice ISTAT, urgenza, gravità e certezza dalla classe (`config/cap.yaml`). Dopo il calcolo successivo l'identificativo vecchio risponde 404, come un avviso scaduto. |
| `GET /api/ogc` | **OGC API Features** (classi Core e GeoJSON): pagina iniziale, `/conformance`, `/collections`. |
| `GET /api/ogc/collections/comuni-{pericolo}/items?bbox=&datetime=&limit=&offset=` | I comuni con classe peggiore, punteggio massimo e celle sopra soglia, in GeoJSON con i confini semplificati a ~100 m; `/items/{istat}` un comune solo. In QGIS: *Layer → Aggiungi layer → WFS / OGC API Features* con l'indirizzo `…/api/ogc`. |

Ogni messaggio CAP ha `status` **Exercise** e una nota che dice che Limen non
è un sistema di allertamento ufficiale: un sistema reale non lo diffonde come
un avviso. I messaggi e la collezione dell'alluvione portano l'attribuzione
Copernicus.

### Spiegazioni e provenienza

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/aoi/{aoi_id}/spiegazione?hazard=` | Il racconto dell'AI per una regione: testo, modello, ora in cui è stato scritto, analisi. `spiegazione: null` quando non c'è, oppure quando il modello non ha risposto: il testo di ripiego deterministico non viene mai attribuito all'AI. |
| `GET /api/report/national?hazard=` | Il quadro nazionale aggregato: totali, celle più a rischio, sezione per ogni pericolo e cascate tra pericoli. `hazard` sceglie il pericolo che guida i totali. |
| `GET /api/provenienza` | Da dove vengono i numeri *in questa installazione*: quale motore calcola, se lo sfidante ML gira in ombra, quale modello meteo e quale modello linguistico scrive i racconti. È configurazione letta dal vivo, non una descrizione. |

### Diagnostica e salute

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/status/jobs` | L'ultimo giro orario nazionale (inizio, fine, esito, durata) e lo stato per regione. |
| `GET /api/status/llm` | I token consumati dall'AI nel mese, per giorno e per modello, e se l'AI è in pausa (`in_pausa`, con la data di `ripresa`) perché il tetto mensile di spesa è stato raggiunto. I dollari non sono pubblici. |
| `GET /api/shadow/summary?aoi=&since=` | Quanto il modello ML sfidante diverge dal motore campione, per regione, e il confronto sugli eventi reali. `since` in ISO 8601. Lo sfidante non guida mai gli avvisi. |
| `GET /api/shadow/reliability?aoi=&since=` | La curva di affidabilità dello sfidante. `sufficient: false` quando gli eventi reali sono troppo pochi per tracciarla. |
| `GET /health` | Sempre `200`; `status: degraded` se il database o la cache non rispondono. |
| `GET /ready` | `503` finché l'API non è pronta: è pensata per l'orchestratore dei container. |
| `GET /api/sources/health` | La salute delle fonti esterne: ogni fonte, cosa alimenta, e quante celle e quanti comuni sono oggi «non misurati» per pericolo. |
| `GET /api/notifications/telegram` | Il bot Telegram delle iscrizioni per comune: se è attivo, il nome, i comandi e i messaggi che spedisce. Mai il token. |
| `GET /api/layers/coverage` | Il catalogo dei livelli della mappa: copertura e freschezza di ognuno (in cache per un quarto d'ora). |
| `GET /api/observatory` | L'Osservatorio scientifico: il tabellone delle misure per pericolo, con il motore in uso (in cache per dieci minuti). |
| `GET /api/installazione/stato`, `/api/installazione/salute` | Cosa serve a Limen, a cosa, quanto c'è e cosa manca a ogni pericolo; a installazione finita fonti, quote, celle non misurate, disco e backup. Niente chiavi né importi. |
| `GET /api/lab/stato`, `/api/lab/esperimenti`, `/api/lab/esperimenti/{id}` (con `/report` in Markdown e `/tentativi`), `/api/lab/programma`, `/api/lab/benchmark?limite=`, `/api/lab/calibrazioni`, `/api/lab/applicazioni`, `/api/lab/storia?issue=` | Il laboratorio in sola lettura: coda, pausa, salute, misure con i loro numeri e le loro corse, il programma delle issue di misura, i benchmark campione-sfidante, i numeri regolabili in vigore, il registro dei parametri applicati, le decisioni. Le stesse rotte le serve anche `lab-api`. |

### Inviare un contributo

`POST /api/contributi` accetta
segnalazione su una cella (una frana non censita, un parere sulla
valutazione, sui pesi o sulle soglie, una mitigazione). Il corpo è JSON con
`cell_id`, `tipo`, `testo` (da 20 a 4.000 caratteri), un'email e un nome o
un profilo LinkedIn, e il consenso esplicito; un campo sconosciuto è un
`422`. Il contributo **non viene salvato**: parte per email ai curatori del
progetto, con lo stato attuale della cella, e la risposta `201` arriva solo
dopo l'invio. Gli invii sono limitati per indirizzo e in totale ogni ora
(oltre il limite, `429`); senza un server di posta configurato la rotta
risponde `503`. Un contributo non cambia mai un punteggio.

### Installazione guidata

Le tre azioni della pagina di installazione chiedono il token di
installazione nell'intestazione `X-Limen-Token` (`INSTALLAZIONE__TOKEN`;
non impostato ⇒ disabilitate). Non è un accesso utente: è un segreto solo,
e la lettura dello stato resta pubblica.

| Rotta | Cosa fa |
|---|---|
| `POST /api/installazione/download` | Mette in coda i download scelti; li esegue il worker, uno alla volta. |
| `POST /api/installazione/elabora` | Rimette in coda il caricamento nelle celle dei file già scaricati, senza scaricare niente. |
| `POST /api/installazione/regioni` | Mette in coda la semina di regioni nuove; poi il worker porta i dati nelle loro celle. |

### Sensori dei cittadini

| Rotta | Cosa restituisce |
|---|---|
| `GET /api/sensori/stazioni?hazard=` | Le stazioni della rete in GeoJSON: tipo, stato, ultima lettura. La posizione delle stazioni di terzi è arrotondata, e non c'è nessun dato personale. In cache per 5 minuti. |
| `GET /api/sensori/registrazione` | `{"aperta": true}` se il modulo di registrazione accetta richieste. |
| `POST /api/sensori/registrazione` | La richiesta di registrare un sensore costruito da un cittadino: tipo, posizione, la CSR del dispositivo (o, per un sensore LoRaWAN, l'identificativo The Things Network), un'email, la licenza dei dati (CC-BY-4.0) e l'accettazione delle regole di sicurezza. Non crea un dispositivo: scrive la richiesta e avvisa chi cura il progetto, che la approva a mano. `201` dopo l'invio della mail; `503` se le registrazioni sono chiuse, `429` oltre il limite di invii. |

La chiave privata resta sul dispositivo: Limen firma il certificato e lo
manda per email. Come funziona la rete è nella pagina **Sensori**.

## Tile vettoriali

**La mappa è fatta di tile vettoriali (Mapbox Vector Tile) servite da
pg_tileserv direttamente dal database: chiunque può disegnare le stesse
celle in un'altra mappa.** Ogni sorgente è una vista o una funzione SQL;
il percorso è `/{sorgente}/{z}/{x}/{y}.pbf`, con i parametri nella query
string.

| Sorgente | Parametri | Proprietà di ogni elemento |
|---|---|---|
| `public.v_risk_tiles` | — (solo frane) | `cell_id`, `aoi_id`, `risk_score`, `risk_level`, `computed_at`, `measured` |
| `public.risk_at` | `p_hazard` (default `landslide`), `hours_ago` (default 0) | `cell_id`, `risk_score`, `risk_level`, `measured` |
| `public.multi_hazard_at` | nessuno | `cell_id`, `worst_hazard`, `worst_level`, `worst_score`, `measured`, `hazards_scored`, `hazards_at_high`, `unmeasured_hazards` |
| `public.forecast_at` | `p_horizon` (24, 48 o 72; default 24), `p_hazard` (vuoto = il peggiore) | `cell_id`, `risk_score`, `risk_level`, `worst_level`, `worst_hazard`, `measured`, `target_at` |
| `public.v_region_tiles` | — (solo frane) | `aoi_id`, `name`, `cells`, `moderate`, `high_or_above`, `max_score`, `risk_level`, `measured` |
| `public.v_comune_tiles` | — | `istat_code`, `name`, `worst_hazard`, `worst_class`, `max_score`, `attention`, `measured`, `unmeasured_hazards` |
| `public.v_dpc_allerte_oggi` | — | `zona`, `livello` (0 verde … 3 rosso), `emesso`: l'allerta ufficiale del giorno |

Quattro cose da sapere per usarle bene:

- `risk_at` con `hours_ago` maggiore di zero rilegge il passato: è così che
  la mappa scorre indietro nel tempo.
- `forecast_at` contiene **solo le celle almeno moderate** e quelle non
  misurate (`measured: false`): una cella assente non è «calma», è sotto soglia nella previsione.
- Le celle con `measured: false` vanno disegnate come quelle non valutate
  (la mappa usa lo stesso grigio), non con il colore della classe più bassa.
- `unmeasured_hazards` (comuni e `multi_hazard_at`) elenca i pericoli senza
  misura: se non è vuoto e la classe è sotto Moderato, l'area va in grigio.

L'API offre anche un proxy, `GET /api/tiles/{layer}/{z}/{x}/{y}.pbf`,
che inoltra `p_hazard`, `hours_ago` e `properties`. Il proxy non inoltra
`p_horizon`: per scegliere l'orizzonte della previsione si interroga
pg_tileserv direttamente. Se pg_tileserv non è configurato il proxy
risponde `503`, se non è raggiungibile `502`.

## MCP — chiedere dati e azioni a Limen

Il [Model Context Protocol](https://modelcontextprotocol.io) espone Limen
come «strumenti» che un gateway (OpenClaw, Claude Desktop, …) può chiamare.
Il server parla `stdio` per default e HTTP streamable con
`--transport http`.

### `limen-ops` · `http://127.0.0.1:8766/mcp`

Si avvia con `limen mcp-serve --transport http`; host e porta si cambiano
con `LIMEN_MCP_HTTP_HOST` e `LIMEN_MCP_HTTP_PORT`. Il parametro `hazard`,
dove c'è, accetta gli stessi valori dell'API e se manca vale `landslide`.

Strumenti di lettura (aperti):

| Strumento | Cosa fa |
|---|---|
| `tool_hazards()` | I pericoli calcolabili in questa installazione: da chiamare prima di passare `hazard`. |
| `tool_risk_summary(aoi_id?, hazard?)` | Ultimo assessment per regione: celle valutate, celle almeno moderate e almeno alte, punteggio max. |
| `tool_top_risk_cells(limit?, aoi_id?, hazard?)` | Classifica delle celle a rischio più alto (default 10, massimo 100). |
| `tool_cell_breakdown(cell_id, hazard?)` | Scomposizione dei fattori + spiegazione di una cella. |
| `tool_recent_alerts(threshold?, since_hours?, limit?, hazard?)` | Celle sopra soglia nella finestra recente (default `Moderate`, 24 ore, 50 celle). |
| `tool_multi_hazard_summary(cell_id?, aoi_id?)` | I tre pericoli insieme per una cella o per una regione: se ne dà uno solo dei due. |
| `tool_comune_risk(istat_code)` | Il quadro di un comune su tutti i pericoli, con l'indice di attenzione. |
| `tool_top_comuni(limit?, aoi_id?)` | I comuni da tenere d'occhio, ordinati per attenzione (default 10). |
| `tool_national_report()` | Quadro nazionale aggregato + testo pronto in `report_it` e `report_en`; accetta `hazard` per scegliere il pericolo che guida i totali. |
| `tool_landslide_zone_rain(cell_id?, istat_code?, hours?, until?)` | La pioggia dei pluviometri regionali vicini a una zona franosa (una cella, o le celle PAI/IFFI di un comune): cumulate a 1, 3, 6, 24 e 72 ore e l'evento di pioggia contro la soglia d'innesco della macroregione. Mai per una coordinata qualunque. Fuori dalle reti archiviate (oggi Lombardia e Trentino) risponde «non coperto», mai zero. |
| `tool_rain_before_landslides(cell_id?, istat_code?, since?, until?, hours_before?)` | Le frane datate della zona (e-ITALICA, FraneItalia, fact check) e la pioggia misurata nelle ore prima di ognuna, contro la stessa soglia. |
| `tool_radar_rain_at(lon, lat, hours?)` | Radar DPC: la pioggia delle ultime 1/3/6/12/24 ore in un punto (mm), con il fotogramma e quanto lì ci si può fidare del radar. `{}` vuol dire non misurato, non asciutto. |
| `tool_radar_area_summary(west, south, east, north, hours?)` | Radar DPC: la pioggia su un riquadro lon/lat — massimo, media, km² sopra le soglie. |
| `tool_radar_storm_now(west?, south?, east?, north?)` | Radar DPC: i temporali (≥ 10 mm/h) dell'ultimo fotogramma e dove vanno. |
| `tool_radar_rain_ahead(lon, lat, minutes?, mm?)` | Nowcast radar DPC (una previsione, da 5 a 120 minuti): la pioggia in arrivo in un punto e la probabilità di almeno `mm`. Buono su dove va la pioggia, debole sui picchi. |
| `tool_radar_official_alert(lon?, lat?, place?)` | Il livello del bollettino ufficiale di criticità DPC, oggi e domani. |
| `tool_radar_rarity(lon, lat, hours, mm)` | Quanto è rara una pioggia di `mm` in 1/3/6/24 ore in un posto (tempo di ritorno, anni). |
| `tool_radar_status(lon?, lat?)` | Quali radar DPC risultano accesi o spenti (un indizio, non una prova). |
| `tool_ems_attivazioni()` | Le attivazioni alluvionali Copernicus EMS in catalogo (acqua osservata, non allerte). |
| `tool_ems_registro_comuni(codice)` | I comuni toccati dall'acqua osservata di un'attivazione EMS, km² per comune. |
| `tool_situation(istat_code \| cell_id \| aoi_id)` | La situazione di un comune, una cella o una regione nel contratto `limen.situation`: classi, picco a 72 ore, fonti. |

Strumenti di scrittura (abilitati solo da `MCP_ADMIN_TOKEN`: variabile non
impostata ⇒ disabilitati, e lo strumento risponde con un errore invece di
agire):

| Strumento | Cosa fa |
|---|---|
| `tool_run_monitor(aoi_id, admin_token)` | Lancia il workflow di monitoraggio una volta (accetta anche `cell_limit` e `hazard`). |
| `tool_build_report(admin_token)` | Genera il report HTML statico on-demand (idempotente). |
| `tool_forecast_history(admin_token, aoi_ids?)` | Persiste il trend di previsione (+24/48/72h) per i grafici UI. |

Strumenti sui dati aperti (con `MCP__DATI_APERTI=true`, il default): accanto
ai `tool_*` il server porta i quattordici strumenti di sola lettura di
limen-agents, che leggono le fonti pubbliche senza passare dai punteggi di
Limen: `rain_at`, `storms_now`, `landslides_near`, `earthquakes_near`,
`fire_danger`, `fires_in_area`, `river_discharge`, `flood_activations`,
`flood_activation_summary`, `flood_water`, `ground_motion`,
`ground_motion_before`, `evidence` e `check_numbers`. Le istruzioni del
server aggiungono le regole di ogni fonte (null vuol dire non misurato,
nessuna lettura è un'allerta, si cita l'attribuzione). Le chiavi sono quelle
dell'ambiente (`FIRMS_MAP_KEY`, `EGMS_SERVICE_KEY`): senza, quella fonte
risponde con un errore. `MCP__DATI_APERTI=false` lascia solo i `tool_*`.

Strumenti OpenDecision (con `OPENDECISION__MCP_TOOLS`): `describe_application`,
`gather_evidence`, `on_decision` e `report_outcome`, con i nomi che
OpenDecision chiama. Sono tutti in sola lettura: Limen porta lo stato del
comune con fonti e date, non valuta né ordina le opzioni, e `on_decision`
restituisce solo un collegamento.

Registrazione in un gateway:

```
openclaw mcp set limen-ops \
  '{"url":"http://127.0.0.1:8766/mcp","transport":"streamable-http"}'
```

### `limen-lab` · `http://127.0.0.1:8770/mcp`

Il server del laboratorio (`limen-lab`), servito dal container `lab-api`
(`limen lab serve`). È il modo con cui una persona, o il suo assistente,
guida il laboratorio senza aprire un terminale sul server: la pagina
**Laboratorio** della mappa resta in sola lettura.

Strumenti di lettura (aperti): `lab_stato`, `lab_esperimenti`,
`lab_esperimento`, `lab_tentativi`, `lab_programma`, `lab_benchmark`,
`lab_calibrazioni`, `lab_applicazioni` e `lab_storia`.

Strumenti di scrittura (abilitati solo da `LAB__ADMIN_TOKEN`, che non ricade
mai su `MCP_ADMIN_TOKEN`: accendere gli strumenti di `limen-ops` non accende
quelli del laboratorio):

| Strumento | Cosa fa |
|---|---|
| `lab_add`, `lab_cancel`, `lab_retry` | Accoda, annulla o rifà una misura (come `limen lab add`, `annulla`, `riprova`). |
| `lab_decide` | Registra la decisione GO o NO-GO su una misura, con una nota. |
| `lab_params_approve` | Approva una versione della regola d'allerta: diventa attiva solo se passa i controlli nel database. |
| `lab_params_rollback` | Torna alla versione precedente della regola: l'interruttore d'emergenza. |
| `lab_pause`, `lab_resume` | Mette in pausa e riprende il laboratorio: nessuna misura nuova, nessuna proposta del pianificatore; le spiegazioni e la cronaca continuano. Accettano una `nota`, il perché, che resta nel registro con lo stato di prima. |
| `lab_correct_event` | Corregge un fatto del catalogo degli eventi (data, comune, doppione, fonte indipendente) aggiungendo una riga al registro delle correzioni, con un motivo. L'evento originale non cambia. |

Ogni azione, anche rifiutata, resta nel registro del laboratorio. Nessuno
di questi strumenti tocca un punteggio o manda un avviso.

## A2A — interoperabilità tra agent

Il protocollo [Agent2Agent](https://a2a-protocol.org) permette ad agent di
terze parti di scoprire e usare Limen in modo standard. La carta capacità
(Agent Card) è pubblicata su:

```
GET /.well-known/agent-card.json
```

(`/.well-known/agent.json` è un alias per i client più vecchi.) Dichiara
`streaming: true` e `pushNotifications: true`, e le skill disponibili (le
stesse query di lettura di `limen-ops`; le azioni di scrittura restano solo
su MCP):

| Skill | Cosa fa |
|---|---|
| `national_report` | Sintesi nazionale (default se nessuna skill è indicata). |
| `risk_summary` | Sintesi per regione (param `aoi_id`, `hazard`). |
| `top_risk_cells` | Celle a rischio più alto (param `limit`, `aoi_id`, `hazard`). |
| `cell_breakdown` | Scomposizione di una cella (param `cell_id`, `hazard`). |
| `recent_alerts` | Allerte recenti (param `threshold`, `since_hours`, `limit`, `hazard`). |
| `top_comuni` | Comuni da tenere d'occhio (param `limit`, `aoi_id`). |
| `comune_risk` | Il quadro di un comune (param `istat_code`). |

L'endpoint JSON-RPC 2.0 è `POST /a2a`. Una skill si seleziona con un
`DataPart` (o nei `metadata` del messaggio); senza nulla, o con una skill
sconosciuta, il server risponde con il quadro nazionale:

```
POST /a2a
{
  "jsonrpc": "2.0", "id": "1", "method": "message/send",
  "params": {
    "message": {
      "role": "user", "messageId": "m1",
      "parts": [{ "kind": "data",
        "data": { "skill": "risk_summary", "params": { "aoi_id": "it-puglia" } } }]
    }
  }
}
```

Per aggiornamenti incrementali usa `message/stream` (Server-Sent Events,
sequenza completa del task):

```
POST /a2a   method: "message/stream"   (stessi params)
→ text/event-stream:
  data: {"result":{"kind":"task","status":{"state":"submitted"}}}
  data: {"result":{"kind":"status-update","status":{"state":"working"}}}
  data: {"result":{"kind":"artifact-update","artifact":{...}}}
  data: {"result":{"kind":"status-update","status":{"state":"completed"},"final":true}}
```

Il risultato arriva come `DataPart`; quando c'è un testo pronto
(`report_it`) lo precede una `TextPart`. Altri metodi: `tasks/get` e
`tasks/cancel` (polling e annullamento), `tasks/pushNotificationConfig/set`
e `/get` per farsi notificare via webhook al termine del task: Limen manda
il task completo all'URL indicato, con il token come `Authorization:
Bearer`.

## Notifiche push

**Quando un giro orario trova celle sopra soglia, Limen può avvisare da
solo, senza che nessuno lo interroghi.** I canali sono quattro: Telegram,
MQTT, email e webhook; si accendono elencandoli in
`NOTIFICATIONS__ENABLED_CHANNELS` e configurando ciascuno con le sue
variabili `NOTIFICATIONS__TELEGRAM__*`, `__MQTT__*`, `__EMAIL__*`,
`__WEBHOOK__*`. Senza canali elencati non parte niente.

Cosa decide se un avviso parte:

- **la soglia**: almeno `Moderate` per default (`ALERT__MIN_LEVEL`); sotto
  `High` una cella deve anche avere una propensione del terreno di almeno
  0,5, perché un moderato su terreno stabile non è una notizia;
- **niente ripetizioni**: la stessa cella non viene riavvisata entro 180
  minuti (`ALERT__DEDUP_WINDOW_MINUTES`); gli avvisi di previsione non si
  ripetono per la stessa regione e lo stesso orizzonte entro 24 ore;
- **niente raffiche**: al massimo 6 messaggi l'ora per canale; quelli in
  più confluiscono in un riepilogo. Un `VeryHigh` passa sempre, subito;
- **per comune**: le celle sono raggruppate per comune, così il messaggio
  dice *dove*, non elenca codici di cella.

**Per cella oggi, per comune dopo.** Gli avvisi partono oggi per cella
(`ALERT__LEVEL=cell`, il default). Con `ALERT__LEVEL=comune` l'avviso
pubblico diventa quello del comune (lo stato di `GET /api/comuni/alerts`):
nessun avviso per cella per soglia, né osservato né previsto; un comune
riparte nello stesso giorno solo se sale di classe, e restano per cella solo
le celle in escalation cinematica. Il passaggio si fa dopo un confronto di
tre giorni, in sola lettura, del numero di avvisi.

Il testo degli avvisi è **deterministico**: costruito dai numeri del
motore, senza un modello linguistico nel percorso. Un avviso non inventa
cifre e non cambia formulazione da un giorno all'altro a parità di dati.

Il webhook manda `{"text", "message", "payload"}`: `text` e `message` sono
lo stesso riassunto in italiano (per gli hook `/hooks/wake` e
`/hooks/agent` di OpenClaw), `payload` è l'avviso completo — regione,
pericolo, classe e punteggio massimi, celle con priorità e comune,
riepilogo per comune, eventuali cascate tra pericoli e link alla mappa.

**Iscrizioni per comune.** Accanto al canale degli operatori, un bot
Telegram dedicato lascia a chiunque iscriversi ai propri comuni
(`/comune Bari`): riceve sempre le allerte di quei comuni, e a richiesta le
previsioni e il riepilogo giornaliero. La pagina [Stato dell'installazione](#/installazione)
spiega come iscriversi o, se il bot non è attivo, come crearlo e collegarlo.

## Il meteo: istanza propria o API pubblica

**Limen legge il meteo da una copia propria del servizio Open-Meteo, non
dall'API pubblica gratuita: quella ha un tetto di 10.000 chiamate al giorno
e vale solo per uso non commerciale.** Il 29 settembre 2026 il tetto si è
esaurito e alluvione e incendio sono andati a zero su tutta l'Italia
([#142](https://github.com/agent-engineering-studio/limen/issues/142)): da
allora l'istanza propria è la strada normale. La storia, le misure e la
teoria (corsa, anticipo, ora valida, rianalisi) sono nel
[capitolo 22 del libro](https://agentengineering.it/limen/libro/22-meteo-autonomo/).

| Che cosa | Dove arriva | Perché |
|---|---|---|
| Previsione, archivio `era5`, portata GloFAS, onde | istanza propria con `OPENMETEO__PROFILE=autonomous`, API pubblica con `public` | un interruttore solo per tutte e quattro: nessuno stato a metà |
| Corse passate e previsioni storiche | sempre API pubblica | l'istanza risponde 200 con le serie vuote; Limen conserva in proprio le corse con `limen weather-archive` (compito `archive` del passo notturno `weather_batch`) |
| Pioggia storica per addestrare | `LIMEN_TRAIN_RAIN_SOURCE`: `openmeteo` (default), `cds-era5`, `cds-cerra` | ERA5 dal CDS e da Open-Meteo è lo stesso dato, ma Open-Meteo arrotonda per difetto e perde il 2–7 % della pioggia: le due fonti non si scambiano a soglia fissa |

Tre regole valgono per chiunque integri:

- **un 200 non basta.** Un servizio che non ha un modello risponde 200 con
  i valori vuoti: `scripts/openmeteo_sync.sh --check` (`limen weather-check`) conta i valori
  di ogni serie, consumatore per consumatore;
- **un'ora mancante non è un'ora asciutta.** Un valore vuoto resta «non
  misurato» fino al motore, e una cella senza dato è grigia, non verde;
- **il profilo non cambia da solo.** `scripts/weather_profile.sh autonomous`
  passa all'istanza solo se cinque sonde rispondono con dati;
  `scripts/weather_profile.sh public` torna indietro senza condizioni. Un'istanza che non
  risponde fa degradare a «non misurato», non commuta in silenzio sull'API
  pubblica.

`GET /api/weather/status` e la pagina [Meteo](#/meteo) dicono il profilo,
dove punta ogni endpoint, se ogni consumatore riceve dati e se un modello è
**fermo**: dal 30 novembre 2026 il bucket di Open-Meteo non aggiorna più
ICON-EU, e la pagina lo scrive «fermo dal …» invece di farlo sparire. Come
si passa, si torna e si dismette l'istanza: `docs/runbook.md`, «Profilo
meteo».

## Le fonti esterne: le trappole già pagate

**Chi interroga le stesse fonti di Limen trova gli stessi inciampi, e nessuno
di questi produce un errore chiaro.** Sono qui perché il codice che li aggira
è legato a Limen e non è diventato una libreria.

| Fonte | Cosa succede | Cosa fare |
|-------|--------------|-----------|
| Open-Meteo, più punti | 677 punti in una sola query string non rispondono JSON | Blocchi da 100 punti |
| Open-Meteo, API pubblica | Il tetto è di 10.000 chiamate al giorno, e ogni località e variabile conta: una griglia nazionale lo esaurisce in un giro, e senza dati il punteggio di alluvione e incendio è zero | Un'istanza propria per previsione e archivio; un dato mancante si tratta come «non misurato» |
| GloFAS via Open-Meteo | Sull'API pubblica un 429, anche orario, vuol dire «riprova domani». L'istanza propria lo serve dal bucket (misurato il 7/12/2026) | Profilo `autonomous`; sull'API pubblica fermarsi fino alla mezzanotte UTC e non ritentare; due anni di archivio pesano ~52 chiamate per nodo |
| SINAnet ISPRA (CORINE) | Alla HEAD risponde 404, al GET no | Controllare un file con un GET in streaming, mai con una HEAD |

## Dati aperti e licenze

**Il codice di Limen è rilasciato sotto EUPL-1.2; i dati che usa restano
sotto le licenze delle loro fonti, e chi ripubblica quello che Limen
produce si porta dietro le stesse attribuzioni.** Ogni fonte, con cosa dà a
Limen, la licenza e la dicitura che chiede, è nella pagina
[Fonti](#/fonti).

**Per l'alluvione la dicitura Copernicus è obbligatoria.** Ogni superficie
che mostra punteggi di alluvione derivati da GloFAS deve riportare:
«Contiene informazioni modificate del Copernicus Emergency Management
Service, [anno]» («Contains modified Copernicus Emergency Management
Service information [Year]»), e non deve presentare il risultato come un
avviso di piena: l'allertamento spetta alle autorità nazionali e regionali.
Il rapporto PDF e la mappa la portano già; chi integra l'API o le tile in
un'altra applicazione la deve aggiungere.

**Per i mosaici ISPRA di pericolosità la licenza è CC BY-SA 4.0.** Lo dice il
PDF dentro ogni ZIP: i dati derivati si distribuiscono con la stessa licenza,
citando la fonte.

L'elenco completo, con le condizioni di ciascuna fonte, è nel
[manuale](https://github.com/agent-engineering-studio/limen/blob/main/docs/manuale.md#licenze-e-attribuzioni).

## Setup rapido

Lo script idempotente
[scripts/setup_openclaw.sh](https://github.com/agent-engineering-studio/limen/blob/main/scripts/setup_openclaw.sh)
registra entrambi gli MCP, abilita gli hook di notifica del gateway, prova
un invio di test e stampa le righe da aggiungere alla configurazione di
Limen per il canale webhook, insieme all'URL della Agent Card. Guida
completa e troubleshooting:
[docs/openclaw.md](https://github.com/agent-engineering-studio/limen/blob/main/docs/openclaw.md).

## Sicurezza e garanzie

- **Nessuna integrazione cambia un punteggio.** API, tile, strumenti di
  lettura e skill A2A leggono quello che il motore ha già scritto.
- **Le azioni di scrittura sono fail-closed.** Richiedono `MCP_ADMIN_TOKEN`
  (per `limen-ops`) o `LAB__ADMIN_TOKEN` (per `limen-lab`); se la variabile
  non è impostata, sono spente.
- **L'AI sta solo nel laboratorio.** API, tile e `limen-ops` girano senza
  modello linguistico; un monitoraggio lanciato da `tool_run_monitor`
  calcola e salva, ma non scrive racconti e non spedisce allerte.
- **Nessun modello linguistico negli avvisi.** I testi delle notifiche sono
  deterministici; l'AI scrive solo i racconti, che sono segnalati come tali.
- **Le porte pubblicate dai container si legano al loopback per default.**
  L'esposizione pubblica passa da un reverse proxy su HTTPS; i server MCP
  non vanno esposti senza.
- **Dati personali solo dove servono.** I contributi si inoltrano per email
  e non si salvano. La registrazione di un sensore conserva l'email di chi lo
  registra, perché serve a mandargli il certificato; si cancella su
  richiesta.
