# Archivio delle corse emesse (#855, parte di #850)

Data: 7 dicembre 2026, 21:00–21:40 UTC. Istanza propria `ghcr.io/open-meteo/open-meteo:1.6.0`
su `http://127.0.0.1:8085`. Decisione di riferimento: [ADR 0001](../adr/0001-autonomia-meteo.md),
punto 1 (nessun URL pubblico scritto nel codice) e punto 2 (i dati indispensabili
si tengono in proprio).

La domanda: **per la pioggia come fu prevista, che i backtest usano, Limen deve
tenere un archivio suo delle corse, o l'istanza propria basta?**

## Cosa serve l'istanza propria (sonde in sola lettura)

Bari (41,1 N, 16,8 E), `models=ecmwf_ifs025` salvo dove detto.

| Richiesta | Risposta |
|---|---|
| `/v1/forecast` `precipitation,precipitation_previous_day1,_day2`, `past_days=3` | 200; `precipitation` 96/96 valori, **`_previous_day1` e `_day2` 0/96** (tutto `null`) |
| idem con `models=dwd_icon_eu` | `precipitation` 37/96 (il sync ICON è fermo dal 30/11), `_previous_day1` 0/96 |
| `/v1/forecast` `precipitation` dal 1/11 al 2/11 | 48/48: la serie continua (corsa più recente per ogni ora) arriva dal bucket anche oltre i 7 giorni sincronizzati |
| `/v1/previous-runs` | 404 `Not Found`: la rotta non esiste |
| `/v1/forecast` **`run=2026-12-05T12:00`**, `forecast_days=3` | 200, 71/72 valori (l'ora 0 è `null`, come nel GRIB): **la corsa precisa si legge** |
| `run=` 5/9, 15/9, 1/10, 1/11, 7/12 12 UTC | tutte servite, 1,5–2,2 s ciascuna a nodo singolo |
| `run=2026-09-04T00:00`, `2026-08-01T00:00`, `2026-12-07T18:00` | 400 `The requested model run is not available` |
| `run=` ICON-EU 15/9, 29/11 | servite; 1/12 e 7/12 no (il modello è fermo sul bucket) |
| `run=2026-12-07T18:00` **con 100 coordinate** | **200** con corpo non JSON: `Unexpected error while streaming data: modelRunUnavailable(…)` |

Il bucket (`openmeteo.s3.amazonaws.com`) ha due alberi:

- `data/<modello>/<variabile>/chunk_N.om`: la serie continua che `/v1/forecast`
  legge di default. Nessuna variabile `*_previous_day*` per `ecmwf_ifs025`:
  ecco perché quelle colonne tornano `null`.
- `data_run/<modello>/AAAA/MM/GG/HHMMZ/<variabile>.om`: **una cartella per
  corsa**, che `run=` legge. Per `ecmwf_ifs025` la più vecchia è del 4/9/2026
  (incompleta), la prima servita del 5/9. Il file `precipitation.om` di una
  corsa globale pesa 37 MB. `latest.json` dà `reference_time` e `created_at`
  (corsa delle 12 del 7/12 pubblicata alle 20:06:58 UTC, come nel PoC #853).

### Conclusione

1. **`precipitation_previous_dayN` (correttore della pioggia) e l'archivio
   `historical-forecast` (backtest di frane e alluvioni) l'istanza non li
   serve.** Restano sull'API pubblica, ma ora da impostazioni:
   `OPENMETEO__PREVIOUS_RUNS_URL` e `OPENMETEO__HISTORICAL_FORECAST_URL`
   (vuote ⇒ API pubblica, com'era). Le tre costanti nel codice
   (`previous_runs.py`, `pioggia_emessa.py`, `backtest_flood.py`) sono tolte.
2. **La corsa precisa l'istanza la serve, con `run=`, ma solo per quanto il
   bucket la tiene: circa tre mesi** (dal 5/9 al 7/12/2026). Non sappiamo se
   `data_run` ruota o se è cominciato lì; in tutti e due i casi è una finestra
   che non controlliamo.
3. Quindi **sì, Limen tiene un archivio suo**: legge ogni corsa dall'istanza
   finché il bucket ce l'ha, e la conserva. Oltre la finestra del bucket la
   storia è solo nostra o dell'API pubblica, che è non commerciale.

## Che cosa si archivia

`limen weather-archive` (`src/limen/integrations/openmeteo/run_archive.py`):

- **Variabile:** `precipitation`, mm orari, le prime `OPENMETEO__RUN_ARCHIVE_HOURS`
  ore (72: gli anticipi +24/+48/+72 h dei backtest).
- **Modelli:** `OPENMETEO__RUN_ARCHIVE_MODELS` (`ecmwf_ifs025`).
- **Corse:** ogni 6 ore (00/06/12/18 UTC), dalla più vecchia, fino a
  `OPENMETEO__RUN_ARCHIVE_LOOKBACK_HOURS` (48) indietro.
- **Nodi:** il reticolo nativo IFS 0,25° nel riquadro Italia del PoC #853
  (lon 6–19, lat 35–47,5): 2.703 nodi, mare compreso. Ci cadono sopra i nodi
  FWI (reticolo globale a 0,25°) e quelli che `pioggia_emessa` aggancia a IFS.
  Richieste con `cell_selection=nearest`, cento nodi alla volta (il limite che
  `fetch_grid` ha già imparato).
- **Dove:** `OPENMETEO__RUN_ARCHIVE_DIR`, vuota ⇒ `$DATA_ROOT/archivio/meteo-corse`;
  un file per corsa, `<modello>/AAAA/MM/GG/HHMMZ.json.gz`.
- **Contenuto del file:** `schema`, `model`, `run`, `variable`, `unit`,
  `step_hours`, `start` (la prima ora della serie), `nodes` (`"lon,lat"` →
  72 valori, `null` dove manca) e `retrievals`: una riga per scrittura con
  `retrieved_at`, numero di nodi e URL della sorgente. Il primo
  `retrieved_at` è quando Limen ha visto la corsa: niente retrodatazione.

Regole:

- **Solo aggiunte e idempotente su (modello, corsa, nodo).** Si chiedono solo
  i nodi che il file non ha; un nodo già scritto non si riscrive. Rilanciato
  sullo stesso intervallo: 0,2 s, nessuna richiesta per le corse complete.
- **Atomico.** File temporaneo nella stessa cartella, `fsync`, `rename`; un
  `flock` per modello serializza due scrittori (lo stesso processo o un cron
  concorrente).
- **Mancante non è zero.** Un nodo con la serie tutta `null` non entra, e
  resta da chiedere al giro dopo.
- **Corrotto non sparisce.** Un file illeggibile si sposta in
  `….corrupt` e la corsa si riscrive dai nodi che l'istanza ha ancora.
- **Letture degradano, scritture sollevano.** Una richiesta fallita è
  `integration.degraded` e la corsa resta da fare; il comando esce con 1 così
  un cron lo vede. Una corsa non ancora pubblicata o già uscita dal bucket è
  `unavailable`, non un errore. Un disco pieno solleva.
- **Nessun ripiego pubblico** (ADR 0001, punto 4): senza
  `OPENMETEO__FORECAST_URL` né `--base-url` il comando esce con 2.

## Misure

Una corsa vera, `--lookback-hours 30` alle 21:36 UTC del 7/12, su questa macchina:

| Voce | Valore |
|---|---|
| Corse archiviate | 4 (7/12 00, 06, 12 e 6/12 18 UTC); la 7/12 18 `unavailable` |
| Nodi per corsa | 2.703 (10.812 in tutto) |
| Tempo, istanza a cache fredda | 73 s (≈ 18 s per corsa, 28 richieste da 100 nodi) |
| Tempo, cache calda | 5,6 s |
| Tempo, rilancio (tutto già archiviato) | 0,2 s, zero richieste |
| File per corsa (gzip) | 22–27 KB |
| Byte per nodo-corsa, campione piovoso (100 nodi, 15 e 25/11) | ~23 B |

### Footprint

- Giornate secche come il 7/12: 4 corse × 25 KB × 365 ≈ **36 MB l'anno** per modello.
- Limite alto, ogni corsa come quella più piovosa misurata (23 B × 2.703 nodi
  ≈ 62 KB): ≈ **91 MB l'anno**.
- 1.460 file l'anno per modello: niente pressione sugli inode.
- Il recupero una tantum di quanto il bucket ha ancora (dal 5/9, ≈ 370 corse)
  pesa ≈ 10–25 MB e, a cache fredda, ≈ 2 ore:

  ```bash
  uv run limen weather-archive --base-url http://127.0.0.1:8085 --lookback-hours 2250
  ```

### Retention

`OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS`, **0 per default: si tiene tutto**. A
meno di 0,1 GB l'anno la storia lunga, che è quella che i backtest vogliono,
costa meno di una decisione su cosa buttare. Con un valore > 0,
`limen weather-archive --prune` toglie le corse più vecchie (`--dry-run`
le elenca soltanto) e le cartelle rimaste vuote.

## Latenza del sync (`--repeat-interval`)

Il compose `meteo` prende l'intervallo da `OPENMETEO_SYNC_INTERVAL_MINUTES`
(il vecchio `OPENMETEO_SYNC_MINUTI` vale ancora; default 60). Dal PoC #853:
corsa delle 12 UTC sul bucket alle 20:06, nell'istanza alle 21:16 (+9 h 16),
perché il giro delle 20:13 era partito prima della pubblicazione e quello
dopo è arrivato un'ora più tardi. L'attesa massima è l'intervallo:

| Intervallo | Attesa massima dopo il bucket | Corsa delle 12 disponibile, caso peggiore |
|---|---|---|
| 60 min (default) | 60 min + download (~3 min) | ≈ +9 h 10 |
| 15 min | 15 min + download | ≈ +8 h 25 |

Il costo di un intervallo più corto è un `meta.json` letto in più per giro e
modello: il volume scaricato non cambia. Il default non è cambiato in questa
PR: si abbassa in `.env` sull'host, ed è una scelta di esercizio.

L'archivio delle corse non dipende dal sync: legge `data_run` dal bucket.

## Cosa resta della #855

- **Pianificazione.** Il comando è manuale (o un cron dell'host). Il passo
  naturale è un giro quotidiano nel worker; non l'ho aggiunto perché le tre
  cadenze sono un invariante (`.claude/rules/scheduler.md`) e il notturno
  «misura, non persiste»: va deciso dove sta.
- **I consumatori non leggono ancora l'archivio.** `pioggia_emessa` e
  `backtest-flood` usano `precipitation_previous_dayN` dell'API pubblica; per
  leggere dall'archivio serve ricostruire «la pioggia di un'ora vista N ore
  prima» dalle corse (scegliere la corsa giusta per ogni anticipo). Lo stesso
  per il correttore (`previous_runs.py`).
- **ICON-EU.** Il bucket ha le corse `dwd_icon_eu` fino al 29/11: un recupero
  con `OPENMETEO__RUN_ARCHIVE_MODELS=ecmwf_ifs025,dwd_icon_eu` le salva prima
  che spariscano, ma su un reticolo a 0,25° (ICON è a 7 km) e solo per le
  corse delle 00/06/12/18.
- **API_30** vuole 30 giorni di `ecmwf_ifs025`, il sync ne tiene 7: non toccato
  qui (#856).
- **Dal piano della issue, non fatto:** catalogo con stati staging / hot /
  archivio / pinned, GRIB originali con checksum, circuit breaker e metriche
  dedicate (oggi c'è `openmeteo.api.duration` con `call=run_archive`), test
  di concorrenza fra processi e di disco pieno, ripristino.

## Test

- Unitari: `tests/unit/test_weather_run_archive.py` (reticolo, corse candidate,
  solo aggiunte, nulli esclusi, inizio incoerente, nessun temporaneo,
  quarantena, retention con e senza `--dry-run`, corsa assente nelle due
  forme dell'istanza 1.6.0, errore ⇒ `None`, rilancio senza richieste, URL da
  impostazioni, cartella sotto `DATA_ROOT`, nessun ripiego pubblico).
- Dal vivo (opt-in, sull'host con l'istanza accesa):

  ```bash
  OPENMETEO__RUN_ARCHIVE_DIR=/tmp/meteo-corse \
    uv run limen weather-archive --base-url http://127.0.0.1:8085 --lookback-hours 30
  ```

  Nessun test d'integrazione nuovo: l'archivio non tocca il database.

## Rollback

Il codice nuovo è un comando che nessuno chiama da solo: toglierlo non cambia
niente in esercizio. Le due impostazioni degli URL, vuote, danno gli stessi
URL di prima. La variabile del compose ha il vecchio nome come ripiego.
