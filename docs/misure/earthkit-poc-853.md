# PoC Earthkit + ECMWF Open Data (#853, parte di #850)

Data: 7 dicembre 2026, 20:58–21:20 UTC. Codice: `main` a `94dd5a4`.
Decisione di riferimento: [ADR 0001](../adr/0001-autonomia-meteo.md), punto 3:
un adapter sui GRIB si fa solo per ciò che Open-Meteo non dà, e solo dopo che
questo PoC ha misurato latenza e footprint.

La domanda è una: **leggere direttamente i GRIB di ECMWF, invece di passare
dall'istanza Open-Meteo propria, porta qualcosa a Limen, e quanto costa?**

## Metodo

- **Ambiente isolato.** Un venv `uv` nello scratchpad, fuori dal progetto:
  `earthkit-data 1.3.1`, `ecmwf-opendata 0.3.35`, `eccodes 2.50.1`
  (libreria nativa `eccodeslib 2.50.0`), `numpy 2.5.5`, Python 3.12. Nessuna
  dipendenza aggiunta al `pyproject.toml` di Limen.
- **Macchina.** L'host di sviluppo (Intel i9-9880H, macOS), nessun container
  avviato.
- **Script.** [`scripts/poc/earthkit_poc.py`](../../scripts/poc/earthkit_poc.py),
  in tre passi separati, perché `/usr/bin/time -l` misuri la RAM di ciascuno:

  ```bash
  uv venv /tmp/ek && uv pip install --python /tmp/ek earthkit-data ecmwf-opendata eccodes numpy
  /usr/bin/time -l /tmp/ek/bin/python -I scripts/poc/earthkit_poc.py download --out RUN \
      --run 2026-12-07T12:00:00+00:00
  /usr/bin/time -l /tmp/ek/bin/python -I scripts/poc/earthkit_poc.py extract --out RUN
  /tmp/ek/bin/python -I scripts/poc/earthkit_poc.py compare --out RUN --openmeteo http://127.0.0.1:8085
  ```

- **Una corsa, una richiesta.** IFS HRES 0,25°, corsa del 7/12 alle 12 UTC,
  `type=fc`, step 0–72 h ogni 3 h (25 step).
  - Parametri: `tp`, `2t`, `2d`, `10u`, `10v`, `sd`, `rsn`, `vsw` (4 strati).
  - Il client `ecmwf-opendata` legge l'indice di ogni step e scarica **solo
    quei campi**, per intervalli di byte: 25 richieste HTTP in una sola
    `retrieve`, dentro i limiti del portale (500 connessioni contemporanee).
  - I campi sono **globali**: il portale non ritaglia. Il ritaglio Italia
    (lat 35–47,6, lon 6–19) avviene dopo la decodifica.
- **Manifest.** `manifest.json` accanto al GRIB:
  - corsa e step;
  - URL e intervalli di byte;
  - SHA-256 `6e952d0f043eba2402679b81f03cb1882c1beaf0ac67d942d068f913f4f622f5`;
  - byte, tempo e ora di scaricamento.
- **Nodi.** I nodi veri dipendono dalle AOI; qui conta il loro numero, perché il
  costo cresce con quello:
  - 1.450 nodi su un reticolo globale a 0,25° (il passo `fwi.node_spacing_deg`):
    coincidono con i punti di griglia IFS, quindi si legge il punto esatto;
  - 8.500 nodi su un reticolo a 0,1°, il passo dei nodi alluvione: si legge
    con un'interpolazione bilineare.
  - Il campione è casuale con seme fisso (853) dentro il riquadro Italia.
- **Passo orario.**
  - `tp` è cumulata dall'inizio della corsa (`stepType=accum`, `startStep=0`,
    in metri): si de-accumula per intervallo di 3 h e si divide uniformemente
    sulle tre ore.
  - Le grandezze istantanee si interpolano linearmente.
- **Confronto.** Cinque punti di griglia (Appennino ligure, Roma, Basilicata,
  Sicilia, Dolomiti) contro l'istanza propria, `models=ecmwf_ifs025`,
  `elevation=nan` (niente correzione per la quota), `cell_selection=nearest`.
  - 5 richieste, sola lettura.
  - Solo le ore future della stessa corsa: dalle 22 UTC del 7/12 alle 12 UTC
    del 10/12, 63 ore.

## Misure

| Voce | Valore |
|---|---|
| Byte scaricati (11 campi × 25 step, globali) | **101.548.496** (96,8 MiB) |
| Stessi step scaricando i file GRIB interi | ≈ 2,3 GB (≈ 92 MB per step): il download selettivo è il 4,4 % |
| Tempo di scaricamento | **33,3 s** (34,7 s col processo) |
| RAM di picco, scaricamento | **147 MB** |
| Decodifica di 275 campi + ritaglio Italia | **5,35 s** |
| Griglia Italia | 51 × 53 punti a 0,25° |
| Passo orario (73 ore × 11 variabili) | 0,15 s |
| Serie orarie per i 1.450 nodi FWI (punto esatto, scarto 0,0°) | **0,010 s** |
| Serie orarie per gli 8.500 nodi alluvione (bilineare, nessun NaN) | **0,14 s** |
| Tempo totale dell'estrazione | 6,8 s |
| RAM di picco, estrazione | **200 MB** |
| Cubo orario Italia, 11 variabili, float32 compresso | 1,68 MB |

### Variabili

| Variabile che serve a Limen | Campo ECMWF open data | Unità | Note |
|---|---|---|---|
| Pioggia | `tp` | m, cumulata dall'inizio | de-accumulare; vedi sotto la quantizzazione |
| Temperatura a 2 m | `2t` | K | istantanea |
| Umidità relativa | **manca**: c'è `2d` | K | UR da `2t` e `2d` (Magnus) |
| Vento a 10 m | `10u`, `10v` | m/s | la velocità si calcola; c'è anche `10fg`, raffica |
| Umidità del suolo 0–7 cm | `vsw`, strato 1 (anche 2, 3, 4) | m³/m³ | pubblicata: confermata |
| Neve | `sd` | m d'acqua equivalente | lo spessore vuole anche `rsn` (densità, kg/m³) |
| Passo orario | **manca** | — | 3 h fino a 144 h, poi 6 h |

Nessun valore mancante (`numberOfMissing = 0`) nei 275 campi, e nessun NaN sui nodi.

### Tre fatti dai dati

- **Quantizzazione di `tp`.**
  - È impacchettata a 12 bit (`grid_ccsds`): il passo del campo cumulato è
    0,122 mm.
  - Nella de-accumulazione, 188.291 differenze su scala globale escono
    negative, fino a −0,12 mm. Vanno tagliate a zero.
  - Il totale di un punto su più step è comunque un multiplo di 0,122 mm.
- **Lo step 0 di `tp` vale zero ovunque**, come deve: non c'è pioggia
  «osservata» nella corsa.
- **Il resto del catalogo, al 7/12.**
  - Sotto `ifs/` c'è solo `0p25`: la griglia a 0,1° indicata nell'audit **non
    compare** nell'elenco del portale per la corsa delle 12.
  - AIFS (`aifs-single/0p25`) va a passo di **6 h**, senza `sd`.

## Latenza di pubblicazione

| Dove | Corsa delle 12 UTC del 7/12 disponibile alle | Ritardo sulla corsa |
|---|---|---|
| Portale ECMWF, AIFS single | 18:06 UTC | +6 h 06 |
| Portale ECMWF, IFS 0,25° (data dei file nell'elenco) | **19:34 UTC** | **+7 h 34** |
| Bucket Open-Meteo (`last_run_availability_time` in `meta.json`) | 20:06 UTC | +8 h 06 |
| Istanza propria (log di `limen-openmeteo-sync-ifs`) | **21:16 UTC** | **+9 h 16** |

- La corsa delle 00 UTC era sul portale alle 07:34: lo stesso ritardo.
- Il sync dell'istanza propria gira ogni 60 minuti. Il giro delle 20:13 è
  partito 7 minuti dopo la corsa sul bucket e non l'ha vista; quello delle
  21:13 l'ha presa: 539,6 MB globali, 19 file, 168 s.
- Leggere i GRIB direttamente farebbe guadagnare **1 h 42 min** sulla stessa
  corsa:
  - 32 minuti sono la conversione di Open-Meteo;
  - fino a 60 sono il passo del sync, ed è un'impostazione:
    `OPENMETEO_SYNC_MINUTI`.

## Equivalenza con l'istanza Open-Meteo propria

Stessa corsa (12 UTC), 5 punti × 63 ore, scarto assoluto.

| Variabile | Scarto massimo agli step (ogni 3 h) | Scarto medio orario | Scarto massimo orario |
|---|---|---|---|
| Temperatura a 2 m | 0,074 °C | 0,10–0,18 °C | 0,72 °C |
| Punto di rugiada a 2 m | 0,155 °C | 0,10–0,16 °C | 0,65 °C |
| Vento a 10 m | 0,063 m/s | 0,03–0,05 m/s | 0,29 m/s |
| Umidità del suolo 0–7 cm | 0,0005 m³/m³ | ≤ 0,0003 | 0,0008 |
| Pioggia oraria | 0,044 mm | ≤ 0,007 mm | 0,044 mm |
| Spessore della neve | 0,0045 m (Dolomiti; altrove 0) | 0,0037 m | 0,0048 m |

Pioggia cumulata sulle 63 ore, Open-Meteo / earthkit:

| Punto | Open-Meteo | earthkit |
|---|---|---|
| 9,0 E 44,5 N | 0,9 mm | 0,98 mm |
| 12,5 E 41,75 N | 1,5 mm | 1,46 mm |
| 16,5 E 40,75 N | 0 mm | 0 mm |
| 14,25 E 37,5 N | 0,3 mm | 0,24 mm |
| 11,25 E 46,5 N | 1,2 mm | 0,98 mm |

- **Lettura: equivalenti.**
  - Agli step gli scarti stanno dentro gli arrotondamenti: Open-Meteo dà una
    cifra decimale; il GRIB ha la quantizzazione a 12 bit.
  - Fra uno step e l'altro Open-Meteo non interpola linearmente: da qui gli
    scarti orari fino a 0,7 °C sulla temperatura.
  - Lo spessore della neve differisce di qualche millimetro: è la conversione
    da equivalente d'acqua.
- **Prima del sync l'istanza serviva la corsa delle 00.** Lo stesso confronto,
  fatto alle 21:00, dava scarti fino a 2,6 °C: era una corsa diversa, non un
  errore di decodifica. È la prova che il confronto distingue le corse.

## Licenza

- I dati ECMWF open data sono sotto **CC BY 4.0** con le condizioni d'uso
  ECMWF: commerciale permesso.
  - Il client lo ricorda a ogni scaricamento: «By downloading data from the
    ECMWF open data dataset, you agree to the terms: Attribution 4.0
    International (CC BY 4.0). Please attribute ECMWF».
- Attribuzione, come già nell'audit:
  - «© [anno] ECMWF», fonte www.ecmwf.int, licenza, esclusione di
    responsabilità e indicazione delle modifiche;
  - per un servizio: «This service is based on data and products of the
    European Centre for Medium-Range Weather Forecasts (ECMWF)».
  - È la stessa attribuzione che serve oggi passando da Open-Meteo, perché il
    modello è lo stesso.
- Librerie: earthkit-data, ecmwf-opendata ed ecCodes sono **Apache-2.0**,
  compatibili con EUPL-1.2.

## Impatto sull'immagine

Misurato installando i wheel `manylinux_2_28_x86_64` per Python 3.12 (la
piattaforma dell'immagine) e contando solo i pacchetti che **non** sono già
nel `uv.lock` di Limen. numpy, pandas, scipy, netCDF4 e cftime ci sono già.

| Pacchetto nuovo | Installato |
|---|---|
| `eckitlib` (di cui 245 MB in `eckitlib.libs`: OpenSSL, libssh, SQLite… vendorizzate) | **268,2 MB** |
| `eccodeslib` (la libreria ecCodes) | **50,1 MB** |
| `xarray` | 7,4 MB |
| `dask` | 5,9 MB |
| `earthkit-data`, `earthkit-utils`, `eccodes`, `ecmwf-opendata`, `cfgrib`, `pdbufr`, `pint` e 11 minori | ≈ 5,6 MB |
| **Totale** | **≈ 337 MB** |

- I wheel compressi pesano 45 MB, di cui `eckitlib` 36,2 MB ed `eccodeslib`
  9,0 MB.
- L'immagine `limen-api` pesa oggi **2,06 GB**: sarebbero **+16 %** per
  leggere un dato che l'istanza propria già serve.
- C'è anche un costo di manutenzione, visto in questa stessa prova:
  - con earthkit-data 1.3 `from_source` non restituisce più una lista di campi
    (serve `.to_fieldlist()`);
  - `metadata()` non accetta più `default=`.
  - Lo script ha dovuto adattarsi a entrambe le cose.

## GO / NO-GO

- **NO-GO per un adapter IFS/AIFS in Limen.**
  - L'istanza propria serve **la stessa corsa**, con valori equivalenti entro
    gli arrotondamenti e con tutte le variabili dei consumatori (pioggia, T,
    punto di rugiada / UR, vento, suolo 0–7 cm, neve) già a passo orario.
  - L'adapter costerebbe circa 337 MB di librerie native nell'immagine, più il
    codice per de-accumulare, interpolare, convertire le unità e archiviare.
  - Guadagnerebbe 1 h 42 min di latenza, di cui fino a 60 minuti si
    recuperano abbassando `OPENMETEO_SYNC_MINUTI` (per esempio a 15). È una
    riga di configurazione, da valutare nella #855 con la metrica di latenza.
- **GO tecnico per la catena GRIB, solo dove Open-Meteo manca.** Decodificare
  è economico: 7 s e 200 MB di RAM per 275 campi globali, campionamento dei
  nodi sotto il secondo. Lo strumento non è il collo di bottiglia.
  - Le fonti sono quelle dell'ADR: **CERRA** (#856), i **reforecast GloFAS**
    (#807), **ICON-2I**.
  - Nessuna è ECMWF open data, e questo PoC **non le ha scaricate**: ciascuna
    chiede la sua prova (formato effettivo, griglia, magari NetCDF invece di
    GRIB) prima di scrivere codice.
  - Se una di queste prove conferma il GRIB, la dipendenza va in un **gruppo
    opzionale** usato da un job o dal laboratorio, mai nell'immagine dell'API.
    È la stessa regola dei gruppi `ml` e `storage`.
- **Bloccato:** niente.

## Limiti

- **Una sola corsa e cinque punti:** è un confronto di equivalenza, non una
  verifica statistica.
- **Latenza:** quella del portale viene dalla data dei file nel suo elenco, e
  quella dell'istanza dal log del sync. Sono una corsa ciascuna, non una
  distribuzione.
- **Piattaforma:** le misure di tempo e RAM vengono da un portatile Intel, non
  dal server; la dimensione dei wheel invece è quella Linux x86_64.
- **Fuori dalla prova:** ensemble (`enfo`), onde (`wave`) e la griglia a 0,1°,
  che non c'era.

## Rollback

Solo documentazione e uno script fuori dall'applicazione: nessun codice di
Limen, nessuna dipendenza, nessuna configurazione cambiati.
