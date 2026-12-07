# Audit dell'autonomia meteo (#852, parte di #850)

Data: 7 dicembre 2026. Codice: `main` a `c1a78d4` (in produzione `sha-c1a78d4`).
Istanza meteo: `ghcr.io/open-meteo/open-meteo:1.6.0` (l'ultima release è la 1.8.0
del 3/11/2026), profilo compose `meteo`. Decisione: [ADR 0001](../adr/0001-autonomia-meteo.md).

L'obiettivo della #850 è che Limen non dipenda da un'API meteo che non controlla.
Questo audit dice **da dove arriva oggi ogni dato meteo e idrologico**, che cosa
risponde davvero l'istanza propria, sotto quale licenza, e che cosa manca per
ogni consumatore. Non cambia codice: i buchi trovati hanno ciascuno l'issue che li
chiude.

## Come è stato misurato

- **Censimento del codice:** `src/limen` (client, executor, job, CLI, endpoint, MCP), le librerie bloccate nel `uv.lock`, `frontend/src`, `infra/docker`, `scripts/`, `Makefile` e `docs/`. Ogni voce sotto ha il suo `file:riga` nel commento della PR.
- **Prove dal vivo:** sull'istanza di produzione (`127.0.0.1:8085`), il 7/12 dalle 21:00 UTC, con `make meteo-check` e con richieste dirette che contano i valori non nulli, non solo il codice HTTP (un 200 con una serie di `null` è il caso tipico di questo audit).
- **In sola lettura:** `salute_fonti`, `app_cache` e i log del worker.
- **Licenze:** lette sulle pagine ufficiali il 7/12. Gli URL sono nella tabella delle licenze.

### Limiti

- **Volume di richieste:** i log del worker coprono solo le ore dopo l'ultimo deploy (alle 19:00 UTC), quindi è stimato dal codice e dalle cadenze.
- **Metrica di latenza:** `openmeteo.api.duration` è definita (`observability/metrics.py`) e disegnata in Grafana, ma **nessun codice la registra**. Le latenze sotto vengono dalle prove dirette.

## L'istanza propria: che cosa serve davvero

L'istanza `limen-openmeteo` ha `REMOTE_DATA_DIRECTORY=https://openmeteo.s3.amazonaws.com/data/`.

- **Modelli sincronizzati in locale:** solo `ecmwf_ifs025` e `dwd_icon_eu`, con 7 giorni passati e un aggiornamento ogni ora. Sono 1,4 GB ciascuno.
- **Tutto il resto** l'istanza lo legge **dal bucket pubblico AWS Open Data**, quando arriva la richiesta, con una cache locale (`cache.bin`, 8 GB, piena).

Disco del volume: 10,9 GB. Memoria: server 544 MiB, sincronizzatori 43 e 11 MiB.

Misurato il 7/12. Un 200 con la serie vuota è segnato come vuoto.

| Richiesta all'istanza propria | Esito | Latenza |
|---|---|---|
| `/v1/forecast` `ecmwf_ifs025`, pioggia 3 giorni | 200, completa | 4 ms |
| `/v1/forecast` `dwd_icon_eu` | 200, completa | 0,49 s |
| `make meteo-check` (8 variabili orarie del client, senza `models`) | 24/24 ore per tutte | 15 s |
| `/v1/archive` `era5`, Genova 23–24/11/2019 | 200, 48/48 ore, 92 mm | 0,77 s |
| `/v1/archive` `cerra`, stesso punto | **200, 0/48 valori** | 0,03 s |
| `/v1/archive` `era5_land`: pioggia, UR, vento | **pioggia 0/48, vento 0/48**, UR 48/48 | 1,96 s |
| `/v1/flood` (GloFAS), 31 + 7 giorni | 200, 38/38 | 0,34 s |
| `/v1/marine`, onde 7 giorni | 200, 168/168 | 6,45 s |

Tre fatti cambiano il quadro della #850.

1. **L'istanza propria serve anche GloFAS e le onde** (dal bucket). Il commento del compose dice che GloFAS non è sul bucket: oggi non è vero. Eppure `flood.py:45-46` scrive a mano `flood-api.open-meteo.com` e `marine-api.open-meteo.com`, e `salute_fonti` registra un **429 da GloFAS** il 1/12: la quota pubblica la paghiamo senza bisogno.
2. **«Autonomo» non vuol dire «senza rete».** Archivio, GloFAS e onde arrivano dal bucket AWS a ogni richiesta che manca dalla cache.
   - Non servono account né chiavi, e non è un SDK cloud: si legge per HTTPS da un registro open data.
   - Resta però una dipendenza esterna: se il bucket non risponde, l'archivio degrada come l'API pubblica.
   - Per essere davvero autonomi sull'archivio bisogna sincronizzare (`openmeteo_sync.sh --archive`), e lo script oggi sincronizza le variabili sbagliate (punto 3).
3. **Due richieste che il codice fa danno serie vuote, senza errore.**
   - `limen train` chiede `cerra` per le feature di pioggia (`ml/rain_features.py:108-113`). Con l'archivio sull'istanza propria riceve zero valori.
   - `openmeteo_sync.sh --archive` sincronizza `copernicus_era5_land` senza pioggia, umidità relativa e vento, che sono le variabili che i consumatori d'archivio chiedono. E nessuno sincronizza `era5` o `cerra`.

## Matrice dei consumatori

Legenda:
- **Necessità:** **I** = indispensabile al punteggio di quel pericolo (senza, la cella è «non misurata»); **O** = opzionale (correzione, spiegazione, misura).
- **Sorgente oggi:** *locale* = istanza propria con dati sincronizzati; *bucket* = istanza propria che legge AWS Open Data; *pubblica* = API pubblica Open-Meteo, URL scritto nel codice.

### Operativo (sweep orario, previsioni 02/08/14/20, notturno)

| Consumatore | Dato | Necessità | Sorgente oggi | Unità | Degrado | Piano | Issue |
|---|---|---|---|---|---|---|---|
| MeteoFetch, griglia di pioggia | pioggia oraria ±48 h | **I** frana | locale (`ecmwf_ifs025`) | nodi 0,25° | serie vuota → centroide → «non misurato» | già autonomo; adapter batch | #857 |
| MeteoFetch, istantanea del centroide | suolo 0–7, neve, pioggia | O (suolo mancante → 0,5) | locale | AOI | `None` | già autonomo | #857 |
| Pluviale per nodo (alluvione) | pioggia 72 h | **I** alluvione | locale | nodi 0,1° | `None` | già autonomo | #857 |
| Fluviale per AOI `_fluvial` | GloFAS 31 + 7 giorni | O frana (H), O alluvione | **pubblica**, senza cache, a ogni ora per AOI e pericolo | AOI | `None`, pausa fino a mezzanotte dopo un 429 | URL configurabile verso l'istanza (bucket), poi EWDS | #858 |
| Fluviale per nodo | GloFAS 7 giorni | O alluvione | pubblica (cache 24 h) o EWDS con chiave | nodi 0,1° | `None` | come sopra | #858 |
| Notturno `glofas_riferimenti` | GloFAS 730 giorni | O alluvione (denominatore q90) | pubblica, budget 8000 per notte | nodi | i nodi senza riferimento hanno `None` | istanza (bucket) o EWDS storico | #858 |
| Costiero `_coastal` | onde 3 giorni | O frana (H) | **pubblica**, senza cache, a ogni ora | AOI | `None` | URL configurabile verso l'istanza (bucket) | #858 |
| FwiUpdate | T, UR, vento, pioggia alle 11 UTC | **I** incendio | locale | nodi 0,25° | il nodo tiene la catena; senza catena «non misurato» | già autonomo | #857 |
| Notturno `fwi_pioggia_osservata` | pioggia 3 giorni + DPC CUM24 | O | locale + DPC | nodi | resta la catena | già autonomo | — |
| API_30 (pioggia antecedente) | `precipitation_sum` 30 giorni | O frana | **bucket**: `/v1/archive` con `models=ecmwf_ifs025` (in produzione `OPENMETEO__MODELS`), 30/30 giorni non nulli al 7/12, ma solo 7 sono sincronizzati in locale | AOI | `{}`, affidabilità più bassa | sincronizzare 30 giorni o ricavarli dall'archivio delle corse | #855 |
| EWDS `glofas_previsione` | GloFAS controllo 24–168 h | O alluvione | EWDS con `COPERNICUS__EWDS_KEY` | nodi | passo saltato | resta (fonte primaria, non commerciale) | #858 |
| Soglie GloFAS dei periodi di ritorno | NetCDF da confluence.ecmwf.int | O (etichette) | pubblica, senza credenziali | nodi | `None` | resta | — |
| DPC radar | Merging, SRI, CUM24 | O | DPC (Protezione Civile) | celle | «non misurato» sui pixel anomali | fuori da Open-Meteo, resta | — |
| ICON-2I (evidenze dell'analista) | TOT_PREC | O, mai nello scoring | MeteoHub | punti | lettura vuota | resta; spento di default | — |

### Interfaccia e API

| Consumatore | Dato | Sorgente oggi | Buco |
|---|---|---|---|
| `GET /api/cell/{id}/rain-outlook` (scheda cella) | pioggia 48 h | locale | nessuno |
| `GET /api/cell/{id}/rain-models` (Come nasce) | 5 modelli: ICON, Météo-France, IFS, GFS, AIFS | locale, che ne ha 2 | **tre modelli spariscono senza avviso** sull'istanza propria → #859 / #861 |
| `/api/provenienza` | nome del modello | impostazioni | nessuno |
| SPA | nessuna chiamata meteo dal browser (tolta con la #159); solo link e attribuzioni | — | nessuno |

### Misure, backtest, ML (laboratorio e CLI)

| Consumatore | Dato | Sorgente oggi | Buco |
|---|---|---|---|
| `limen backtest` (frana), `misura-innesco`, `misura-swi`, `backtest-wildfire`, `fwi-backfill` | archivio orario `era5` (il laboratorio usa `LIMEN_BACKTEST_RAIN_MODEL=era5`) | bucket | dipende dal bucket; non sincronizzato |
| `limen clima-pioggia`, `rain-climatology`, `fwi-climatology` | 10–13 anni `era5` | bucket | come sopra; `rain-climatology` non ha test |
| `limen train`: arricchitori di pioggia | archivio `cerra` | bucket | **serie vuote** (misurato): le feature di pioggia del ML risultano vuote con l'archivio sull'istanza propria → #856 |
| `pioggia_emessa`, `backtest-flood` (previsioni emesse) | `historical-forecast-api` | **pubblica**, URL scritto nel codice | → #855 (archivio delle corse) |
| `rain-ensemble-fetch` | `previous-runs-api`, 5 modelli | **pubblica**, URL scritto nel codice | → #855 / #859 |
| `backtest-flood` (portate) | GloFAS pubblica (cache su disco) o EWDS storico | pubblica / EWDS | il laboratorio usa EWDS |
| `fwi-confronto` | EWDS `cems-fire-historical-v1` | EWDS | nessuno (solo misura) |

### Volume, stimato dal codice

20 AOI e i pericoli attivi.

**Ogni ora** lo sweep fa, per AOI e pericolo:
- una istantanea del centroide (cache 30 minuti);
- la griglia di pioggia, a lotti di 100 nodi;
- per frana e alluvione, una chiamata GloFAS e una onde sul centroide, verso l'API pubblica e **senza cache**.

Il conto per le due API pubbliche:

| Chiamate al giorno verso l'API pubblica | Quante |
|---|---|
| GloFAS e onde a ogni ora (20 AOI × 2 pericoli × 2 API × 24) | ≈ 1.920 |
| Fluviale per nodo (cache 24 h) | non fissato: non stimato |
| Budget notturno `glofas_riferimenti` | 8.000 |

L'API pubblica gratuita ha un tetto di 10.000 chiamate al giorno, 5.000 all'ora e 600 al minuto. È il motivo del 429 GloFAS del 1/12. Le chiamate di previsione verso l'istanza propria non hanno tetto.

## Licenze

Due licenze da non confondere: quella **del software** (il server Open-Meteo) e quella **dei dati** (ogni modello).

| Fonte | Licenza dei dati | Attribuzione | Uso commerciale | Account o quota | URL |
|---|---|---|---|---|---|
| API pubblica Open-Meteo | CC BY 4.0 | «Weather data by Open-Meteo.com» con link, accanto al dato | **No** sul piano gratuito: commerciale solo a pagamento | < 10.000 al giorno, 5.000 all'ora, 600 al minuto | open-meteo.com/en/terms; README del server |
| Server Open-Meteo (software) | **AGPL-3.0** (`gh api …/license`) | — | sì | — | github.com/open-meteo/open-meteo |
| Bucket AWS Open Data `openmeteo` | CC BY 4.0 | citazione del registro e DOI 10.5281/zenodo.7970649 | sì, secondo CC BY | **nessun account**, nessun limite dichiarato | registry.opendata.aws/open-meteo |
| ECMWF IFS/AIFS open data | CC BY 4.0 più le condizioni d'uso ECMWF | «© [anno] ECMWF», fonte www.ecmwf.int, licenza, esclusione di responsabilità, modifiche; per un servizio: «This service is based on data and products of the European Centre for Medium-Range Weather Forecasts (ECMWF)» | sì | portale da 500 a 2.000 connessioni contemporanee; dal 20/10/2026 c'è anche la griglia a 0,1° | ecmwf.int/en/forecasts/datasets/open-data; apps.ecmwf.int/datasets/licences/general |
| DWD (ICON-EU) | CC BY 4.0, «providing the source is acknowledged» | modelli DWD, pagina dei modelli non letta | non escluso | nessuna registrazione, nessun livello di servizio garantito | dwd.de/EN/service/legal_notice; opendata.dwd.de/README.txt |
| ERA5 (CDS) | CC BY (scheda del dataset al 7/12) | DOI 10.24381/cds.adbb2d47 | sì | chiave CDS solo per il CDS diretto | cds.climate.copernicus.eu, scheda di reanalysis-era5-single-levels |
| GloFAS / EFAS (CEMS-Floods) | licenza CEMS-FLOODS | «Generated using / Contains modified Copernicus Emergency Management Service information [anno]»; **non è un avviso di piena** | non nominato | i dati riservati solo previa registrazione | cds.climate.copernicus.eu/licences/cems-floods |
| DPC radar | — (fuori dall'ambito Open-Meteo) | già in `lib/attribuzioni.ts` | — | — | — |

### Conseguenze

- **Uso istituzionale o commerciale:** l'API pubblica gratuita **non è usabile**. Quanto chiamiamo oggi a mano (GloFAS, onde, previous runs, historical forecast) è quindi la parte da togliere prima di un uso istituzionale o commerciale, come già scrive `analisi-offerta-pa.md`.
- **Istanza propria:** con i dati del bucket o sincronizzati dai modelli aperti (ECMWF e DWD, entrambi CC BY 4.0), l'uso commerciale è permesso con l'attribuzione.
- **AGPL-3.0:** il server gira **non modificato**, in un container separato, e Limen ci parla in HTTP: nessun codice AGPL è incorporato in Limen (EUPL-1.2). Se un giorno si modificasse il server e lo si esponesse a utenti, l'AGPL chiederebbe di pubblicarne i sorgenti modificati. Oggi la porta resta su loopback.
- **Attribuzione:** «Weather data by Open-Meteo.com» ed ECMWF ci sono già (README, `lib/attribuzioni.ts`, `lib/fonti.ts`). Il DWD **non c'è**, mentre `dwd_icon_eu` è sincronizzato e servito da `rain-models`. Va aggiunto insieme alla #861.
- **GloFAS:** l'attribuzione Copernicus è già un invariante (CLAUDE.md), e anche il bot Telegram della #838 la porta.

## Buchi e responsabile

| # | Buco | Effetto | Chiude |
|---|---|---|---|
| 1 | `flood-api` e `marine-api` scritti nel codice (`flood.py:45-46`) | quota pubblica, 429, uso non commerciale | #858: un'impostazione verso l'istanza propria, che li serve già |
| 2 | Chiamate GloFAS e onde sul centroide a ogni ora, senza cache | ≈ 1.920 chiamate al giorno per un dato giornaliero | #858 |
| 3 | Archivio non sincronizzato; lo script `--archive` sincronizza le variabili sbagliate | backtest, climatologie e API_30 dipendono dal bucket | #855 / #856 |
| 4 | `cerra` vuoto sull'istanza propria | feature di pioggia del ML vuote | #856 (CERRA dal CDS) e, subito, un controllo «non nullo» in `limen train` |
| 5 | `previous-runs-api` e `historical-forecast-api` scritti nel codice | ensemble e previsioni emesse solo dall'API pubblica | #855 (archivio delle corse) |
| 6 | `rain-models` chiede 5 modelli, l'istanza ne ha 2 | tre modelli spariscono dalla UI senza avviso | #859: la risposta dice ogni modello mancante e perché, la UI scrive «modello non disponibile» (vedi sotto) |
| 7 | `meteo-check` prova solo `/v1/forecast` senza `models` | un archivio, GloFAS o un modello vuoti passano il controllo | #862 (canary) |
| 8 | `openmeteo.api.duration` mai registrata | nessuna latenza in Grafana | #855 |
| 9 | Immagine bloccata alla 1.6.0 (ultima 1.8.0); lo script di sync usa `:latest` | due versioni diverse fra server e sincronizzatori | #862 |
| 10 | Attribuzione DWD mancante | licenza CC BY | #859: aggiunta (`meteoDwd` in `lib/attribuzioni.ts`, forbice e pagina Fonti, README) |

## GO / NO-GO

**GO** per il piano. Ogni consumatore ha una sorgente di arrivo verificabile e l'issue che la porta. I tre consumatori indispensabili al punteggio sono **già autonomi** sull'istanza propria con i modelli sincronizzati e lo erano già prima di questo audit:
- la pioggia per le frane;
- la pioggia pluviale per le alluvioni;
- il meteo FWI per gli incendi.

**NO-GO** su una dichiarazione di «autonomia completa» oggi, per tre motivi:
- **API pubblica scritta nel codice:** GloFAS, onde, previous runs e historical forecast la chiamano ancora (buchi 1, 2, 5);
- **archivio dal bucket:** l'archivio arriva da AWS Open Data e non è sincronizzato (buco 3);
- **serie vuote silenziose:** CERRA e due variabili di ERA5-Land tornano vuote senza errore (buchi 3, 4).

**Bloccato:** niente in questo audit. #807 (contratto dei reforecast GloFAS sull'EWDS) resta bloccata sull'accettazione della licenza `cems-glofas-reforecast` sull'account della chiave, che è una scelta dell'utente, e sulla CI di GitHub, ferma il 7/12.

## Rollback

Solo documentazione: nessun codice, nessuna configurazione e nessun dato cambiato.

## Aggiornamento del 7/12 sera: ICON sull'istanza propria (#859)

Prove in sola lettura dalle 20:55 UTC, punto Potenza (40,64 N, 15,80 E) e poi
Trieste e Bari, `hourly=precipitation&forecast_hours=72`, contando i valori non
nulli.

| Modello, istanza propria | Ore non nulle su 72 |
|---|---|
| `icon_seamless` | 5 (fino al 8/12 00:00) |
| `dwd_icon_eu` (sincronizzato) | **0** |
| `meteofrance_seamless`, `ecmwf_ifs025`, `gfs_seamless`, `ecmwf_aifs025_single` | 72 |

Sull'API pubblica `dwd_icon_eu` e `icon_seamless` danno 72/72 sugli stessi punti.

**Perché.** Non è il sincronizzatore: `limen-openmeteo-sync-icon` gira e ricontrolla
ogni ora. È il bucket. Il `static/meta.json` di
`openmeteo.s3.amazonaws.com/data/<dominio>/` dice l'ultima corsa pubblicata:

| Dominio nel bucket | Ultima corsa | Dati fino a |
|---|---|---|
| `dwd_icon_eu` | 30/11 12 UTC | 5/12 13 UTC |
| `dwd_icon` | 30/11 12 UTC | 8/12 01 UTC |
| `dwd_icon_d2` | 30/11 15 UTC | 2/12 16 UTC |
| `ecmwf_ifs025`, `ecmwf_aifs025_single`, `ncep_gfs025`, `meteofrance_arpege_europe`, `italia_meteo_arpae_icon_2i` | 7/12 12 UTC | — |

**Open-Meteo non pubblica più i domini DWD sul bucket dal 30/11/2026**, mentre li
serve ancora dalla sua API. Le 5 ore di `icon_seamless` sono la coda di `dwd_icon`
globale; il volume locale ha `dwd_icon_eu` fermo al 30/11 (`meta.json` del 1/12).
La misura delle 0,49 s «completa» della tabella sopra precede la fine dei dati.

**Che cosa cambia nel codice (#859).**
- La forbice chiede `dwd_icon_eu` invece di `icon_seamless` (`SPREAD_MODELS` in
  `previous_runs.py`): è il modello che l'istanza sincronizza, e l'API pubblica lo
  serve con lo stesso nome (72/72). Il correttore resta su `MODELLI`, con cui è
  addestrato.
- `/api/cell/{id}/rain-models` aggiunge `requested`: per ogni modello chiesto
  `available`, `reason` (`empty`, `gappy`, `no_response`) e `valid_hours`.
  `modelli` resta com'era. La SPA scrive «modello non disponibile» con il motivo.
- Oggi sull'istanza propria ICON-EU risulta quindi «non disponibile, nessun dato»:
  è vero, ed è meglio di un modello che sparisce.

**Lo sweep non è toccato.** In produzione `OPENMETEO__MODELS=ecmwf_ifs025`, corrente
(corsa del 7/12 12 UTC).

### Ridondanza per lo sweep: proposta misurata, non implementata

> **Aggiornamento dell'8/12 (#859):** il meccanismo c'è, spento di default:
> `OPENMETEO__SWEEP_FALLBACK_MODELS` (un modello per tick, non per nodo; il
> modello usato in `ctx.notes["meteo"]`; catena esaurita ⇒ «non misurato»).
> Restano valide le riserve qui sotto: serve un modello sincronizzato e
> corrente, e un backtest prima di accenderlo.

Domanda: se la serie di `OPENMETEO__MODELS` è vuota per un nodo, il client può
ripiegare su un secondo modello sincronizzato?

- **Oggi non c'è un secondo modello da usare.** L'unico altro sincronizzato è
  `dwd_icon_eu`, e il bucket non lo aggiorna dal 30/11: il ripiego leggerebbe zero
  ore (o, peggio, una corsa vecchia di giorni se un giorno tornasse a metà).
- **ICON-EU non porta le variabili del punteggio frane.** `.env.example` lo dice già:
  solo `ecmwf_ifs025` ha le due bande di umidità del suolo che il componente M legge.
  Un ripiego per variabile cambierebbe la formula a metà sweep.
- **Candidati veri, dal bucket e correnti il 7/12:** `ncep_gfs025` (globale, 0,25°) e
  `italia_meteo_arpae_icon_2i` (ItaliaMeteo ICON-2I, 2,2 km sull'Italia, 65/72 ore
  sulla pubblica: orizzonte corto). Entrambi da sincronizzare e da misurare.

Prossimo passo, se lo si vuole: un sidecar di sync per `ncep_gfs025` (solo
`precipitation`), un ripiego **per nodo e solo per la pioggia** nel client quando la
serie primaria è vuota, il modello effettivo scritto in `MeteoSnapshot.source` e
riportato da `/api/provenienza` (oggi dice solo `OPENMETEO__MODELS`), mai verso
l'API pubblica. Prima di accenderlo, un backtest: GFS e IFS divergono (Trieste, 6/10:
29 contro 93 mm in 72 h), e un ripiego silenzioso sposterebbe il campione V1.

**Da fare sul server (non in questa PR):** fermare `openmeteo-sync-icon` o puntarlo
(`OPENMETEO_ICON_MODEL`) su un dominio che il bucket aggiorna; finché resta così
sincronizza un dato fermo.
