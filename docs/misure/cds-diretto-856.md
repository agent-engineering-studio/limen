# CDS diretto: ERA5 e CERRA orari per la pioggia del ML (#856, parte di #850)

Data: 7 dicembre 2026. Prima fetta della #856: un percorso dal Climate Data
Store di Copernicus per la **pioggia oraria** di ERA5 e CERRA su nodi e
finestre date, e la sua scelta esplicita in `limen train`. Niente climatologia,
niente ERA5-Land / CERRA-Land, niente ricalibrazione: quelle restano sulla #856.

## Perché

L'istanza Open-Meteo propria risponde `null` a ogni ora per `cerra`
(`/v1/archive?models=cerra`: 0/48 valori; CERRA non è sul bucket AWS di
Open-Meteo), mentre `era5` arriva (48/48). `ml/rain_features.py` chiedeva
`cerra`: con la #919 una serie vuota lascia il campione in attesa invece di
scrivere zeri, ma la pioggia d'addestramento resta da avere
([limen90-ml-readiness](limen90-ml-readiness.md), [audit](weather-autonomy-audit.md)).

## Che cosa fa il codice

| Pezzo | Dove |
|---|---|
| Campi giornalieri ERA5/CERRA: richiesta, download per giorno, lettura NetCDF in serie orarie per nodo | `src/limen/integrations/copernicus/cds_reanalysis.py` (`CdsRainClient`) |
| ERA5 per punto dalla copia ARCO (`reanalysis-era5-single-levels-timeseries`), un file per (cella 0,25°, anno) | stesso modulo (`CdsEra5PointClient`) |
| Fonte esplicita della pioggia d'addestramento | `LIMEN_TRAIN_RAIN_SOURCE=openmeteo` (default, com'era) \| `cds-era5` (serie per punto) \| `cds-cerra` (campi giornalieri) |
| Provenienza | il blocco `features.rain` porta `source` (`openmeteo:cerra`, `cds:era5`, `cds:cerra`); è una stringa, e `limen_ml.matrix.flatten` non la legge come colonna |
| Impostazioni | `COPERNICUS__CDS_URL`, `COPERNICUS__CDS_KEY` (senza, vale `COPERNICUS__EWDS_KEY`: stesso token ECMWF), `COPERNICUS__CDS_FOLDER` (default `$DATA_ROOT/cds`) |

Regole:

- **Mai un ripiego silenzioso.** Un valore sconosciuto di
  `LIMEN_TRAIN_RAIN_SOURCE` ferma `limen train` (uscita 2); `cds-*` senza
  chiave alza invece di tornare a Open-Meteo.
- **Mancante non è zero.** Un nodo fuori griglia, o con anche un'ora `NaN`
  nella finestra, torna con la serie vuota, e il campione resta in attesa
  come con Open-Meteo. Una coda fallita, una licenza non accettata o un file
  illeggibile danno serie vuote e `integration.degraded`, mai un'eccezione.
- **Stessa forma di Open-Meteo.** Un `WeatherSample` per ora, col timestamp
  che **chiude** l'ora di pioggia (Open-Meteo e ERA5 usano la stessa
  convenzione).
- **ERA5**: `total_precipitation` in metri, già l'accumulo orario a
  `valid_time`; il CDS ritaglia il riquadro dell'Italia (`area`
  47,2 / 6,6 / 35,4 / 18,6).
- **CERRA**: la pioggia c'è solo nel prodotto `forecast`, **accumulata
  dall'inizio della corsa**. Le corse partono ogni 3 h; gli anticipi 1, 2,
  3 h coprono le 24 ore, e l'ora è la differenza fra anticipi consecutivi
  (un accumulo che cala vale 0, mai una pioggia negativa). La griglia è una
  Lambert di 5,5 km con latitudine/longitudine 2-D e il CDS **non la
  ritaglia**: il file copre l'intero dominio europeo. Nel NetCDF del CDS
  corsa e anticipo sono fusi in `valid_time` (01 … 00 del giorno dopo), e
  l'anticipo si ricava dall'ora (verificato sul file vero, sotto). L'ora che
  chiude alle 00 sta nel file del giorno prima, che quindi si scarica anch'esso.
- **ERA5 per punto** (quella che usa `cds-era5`): la stessa ERA5 come serie
  oraria, CSV in uno zip, chiesta per (punto di griglia 0,25°, anno). I nodi
  a 0,1° si agganciano alla cella ERA5 più vicina, quindi quelli della stessa
  cella condividono un file. Un'ora vuota nel CSV è mancante, non zero.
- **Un file per (prodotto, giorno)** in `COPERNICUS__CDS_FOLDER`: un giorno
  già scaricato non torna in coda; il download va su un `.part` rinominato
  solo a file completo.
- `cdsapi` e `netCDF4` restano nel gruppo facoltativo `copernicus`
  (l'immagine del worker non li installa: `limen train` con il CDS gira
  sull'host). `cdsapi` non passa da `_http`, la stessa eccezione dell'EWDS.
- Con `cds-*` il limite «fine 2021» dell'archivio Open-Meteo non vale: CERRA
  sul CDS arriva al 2026 (anni 1984-2026 nel modulo di richiesta).

## Licenze (lette il 7/12/2026 dal catalogo del CDS)

| Dataset | Licenza | Accettata sull'account |
|---|---|---|
| `reanalysis-era5-single-levels` | **CC-BY-4.0** («CC-BY licence») | sì: `cc-by` rev. 1 in `/api/profiles/v1/account/licences` |
| `reanalysis-cerra-single-levels` | **CC-BY-4.0** («CC-BY licence») | sì: è la stessa licenza `cc-by` |
| `reanalysis-era5-single-levels-timeseries` | **CC-BY-4.0** | sì (richieste riuscite) |

Per CERRA **non serve accettare un'altra licenza**: il catalogo dichiara la
stessa CC-BY di ERA5, già accettata. Attribuzione: «Generated using Copernicus
Climate Change Service information [anno]», con il DOI del dataset (ERA5
10.24381/cds.adbb2d47; CERRA 10.24381/cds.622a565a).

## Misure dal vivo

Richieste: una giornata (23/11/2019, l'alluvione di Genova già usata
dall'audit), `total_precipitation`, NetCDF. ERA5 sul riquadro Italia, 24 ore;
CERRA `forecast`, 8 corse × anticipi 1-2-3 h, dominio intero. Inviate
insieme alle 21:01:51 UTC del 7/12.

### Coda

La coda del CDS è il costo dominante, e non dipende dalla dimensione della
richiesta. Stato dei due job letto da `/api/retrieve/v1/jobs/{id}?qos=true`:

| Job | Stato alle 22:09 UTC (dopo 68 min) | Limite QoS |
|---|---|---|
| ERA5 | `accepted` (in coda, non partito) | «Number of available slots for this dataset has been reached»: **2.909 richieste in coda, 100 in esecuzione** sul dataset |
| CERRA | `accepted` (in coda, non partito) | lo stesso limite del dataset, **più** «The maximum number of requests that access the ECMWF-MARS-C3S archive is 65»: **1.760 in coda, 65 in esecuzione** |

CERRA sta nell'archivio MARS (nastro), ERA5 single levels no: CERRA ha un
secondo collo di bottiglia.

Alle 22:38 UTC (96 minuti dopo) i due job erano ancora `accepted`; la coda
del dataset era scesa da 2.909 a 2.872 in mezz'ora. Per questo la
dimensione del file CERRA e il suo tempo di lettura **non sono misurati**, e
il lettore CERRA è provato solo su file finti con la forma attesa
(`time` × `step` × `y` × `x`, latitudine/longitudine 2-D): va riprovato sul
primo file vero prima di usare `cds-cerra` (i due job restano in coda e
scaricheranno in una cartella di prova).

**Aggiornamento (8/12, 03:37 UTC):** il job ERA5 è arrivato dopo **20.119 s
(5 h 35 min) di coda**, download 0,5 s, **93 KB** (24 ore d'Italia a 0,25°).
`read_era5` sul file vero: lettura in 0,22 s; Genova 68,87 mm, prima ora
2,62 mm, **identica alla serie per punto**; Palermo 6,82 mm (Open-Meteo 6,8 e
6,7). Il lettore dei campi ERA5 è quindi verificato.

**Aggiornamento (8/12, 09:28 UTC):** il job CERRA è arrivato dopo **41.170 s
(11 h 26 min) di coda**, download 3,9 s, **38,3 MB** per un giorno di una sola
variabile (24 campi 1069 × 1069, dominio intero). Il file vero **non** ha la
forma attesa: corsa e anticipo sono fusi in un'unica dimensione `valid_time`
(24 istanti dalle 01 del 23 alle 00 del 24), e i valori restano
**accumulati dall'inizio della corsa** (media sul dominio 0,09 → 0,18 → 0,28 mm
ai tre anticipi di ogni corsa, in tutte le otto corse); le longitudini vanno
da 0 a 360. Il lettore è stato corretto (l'anticipo si ricava dall'ora:
01→1, 02→2, 03→3, …, 00→3), con un test sulla stessa forma. Senza la
correzione ogni nodo sarebbe tornato vuoto: non misurato, non a zero.

Lettura del file vero: **1,5 s**, picco di memoria del processo **623 MB**
(il campo intero in `float64`). Pioggia del 23/11/2019, ore 01-23 UTC, CERRA
accanto a ERA5 (stessa finestra):

| Nodo | CERRA (mm) | ERA5 (mm) | Massimo orario CERRA / ERA5 (mm/h) |
|---|---|---|---|
| Genova città (44,41 N 8,93 E) | 93,1 | 66,2 | 6,59 / 4,55 |
| Genova, punto ERA5 (44,5 N 9,0 E) | 74,4 | 66,2 | 5,48 / 4,55 |
| Palermo (38,12 N 13,36 E) | 2,2 | 6,8 | 3,23 (alle 00 del 24) / 2,88 |
| Bari (41,12 N 16,87 E) | 0,0 | 0,0 | 0 / 0 |
| Bologna (44,49 N 11,35 E) | 4,6 | 5,5 | 0,88 / 1,26 |

A 5,5 km CERRA separa la costa genovese (93 mm) dal punto ERA5 a 10 km
(74 mm), che ERA5 a 0,25° vede uguali (66 mm). È un giorno solo: non è una
misura di cattura, che resta da fare contro i pluviometri.

### ERA5 per punto (ARCO): la strada che funziona oggi

`reanalysis-era5-single-levels-timeseries` (CC-BY-4.0, come ERA5) non
passa dalla coda dei campi.

| Richiesta | Attesa + elaborazione | Download | Dimensione |
|---|---|---|---|
| Genova (44,5 N 9,0 E), 1 giorno | 22,0 s | 0,4 s | 462 B (zip) |
| Palermo (38,0 N 13,25 E), **2000-2021**, 192.864 ore | 33,4 s | 0,7 s | 0,87 MB (zip; 7,4 MB di CSV) |
| `CdsEra5PointClient`, 5 celle × 2019, sequenziale | ~3 min 50 s in tutto (attesa 15-76 s, elaborazione 4-12 s a richiesta) | — | ~40 KB a (cella, anno); 212 KB in tutto |
| Stesso giro, secondo passaggio | dai file, nessuna richiesta | — | — |

Lettura: un anno di una cella è un CSV di ~8.760 righe, letto in millisecondi.

### Equivalenza con `era5` di Open-Meteo

Stesse celle (il punto di griglia 0,25°), stesse ore, `era5` dall'istanza
propria (`127.0.0.1:8085/v1/archive`), timestamp a fine ora in tutti e due.

| Confronto | Ore | CDS (mm) | Open-Meteo (mm) | Ore identiche arrotondando a 0,1 mm | Differenza massima |
|---|---|---|---|---|---|
| Genova, 23/11/2019 | 24 | 68,87 | 68,8 | 24/24 | 0,048 mm |
| Genova, 25/10-24/11/2019 | 721 | 381,4 | 373,9 | 675 | 0,099 mm |
| Bari | 721 | 70,3 | 67,4 | 695 | 0,096 mm |
| Potenza | 721 | 108,9 | 103,6 | 676 | 0,098 mm |
| Palermo | 721 | 168,9 | 162,8 | 676 | 0,098 mm |
| Bologna | 721 | 212,3 | 205,6 | 671 | 0,099 mm |
| Palermo, tutto il 2019 | 8.760 | 773,6 | 718,0 | 8.334 | 0,1 mm |

È lo **stesso dato**: nessuna ora differisce di più di 0,1 mm, e le ore
bagnate (≥ 0,1 mm) sono le stesse (1.245 su 1.245 a Palermo nel 2019). Ma
Open-Meteo lo **quantizza a 0,1 mm verso il basso** in una parte delle ore
(426 ore su 8.760 a Palermo, sempre −0,1), e così perde il **2-7 %** della
pioggia: −7,2 % sull'anno a Palermo, fra −2,0 e −4,9 % sui 30 giorni delle cinque celle. Arrotondando
il CDS a 0,1 mm la somma 2019 di Palermo è 760,6 mm, ancora 42,6 mm sopra
Open-Meteo: sono esattamente le 426 ore a −0,1.

Conseguenza: aggregati da `cds-era5` e da `era5` di Open-Meteo **non sono
intercambiabili** a soglia fissa. Le soglie del motore e del backtest
(`LIMEN_BACKTEST_RAIN_MODEL=era5`) sono misurate sulla versione Open-Meteo; un
modello addestrato con `cds-era5` vede qualche percento di pioggia in più,
soprattutto sui 30 giorni. Va misurato sulla distribuzione dei campioni
prima di confrontare le due fonti (non qui).

## Che cosa vuol dire per `limen train`

- **`cds-era5`** (serie per punto): una richiesta per (cella ERA5, anno). Le
  celle ERA5 sull'Italia sono qualche centinaio; con ~45 s a richiesta,
  sequenziali, tutte le celle dei campioni su 2000-2021 sono **ore**, non
  giorni, e la cartella rende il lavoro riprendibile.
- **`cds-cerra`** (campi giornalieri): una finestra di 30 giorni sono 32
  richieste del dominio intero, da 38 MB e 11 ore di coda l'una (misurate).
  I 37.476 campioni cadono su ~7.000 giorni distinti: **~270 GB** e una coda
  che, anche con richieste in parallelo, si misura in settimane. Così com'è
  non è praticabile per tutto lo storico: va bene per un sottoinsieme
  (pochi episodi, un confronto con i pluviometri), oppure servono richieste
  più grandi (più giorni per richiesta: meno code, stessi byte) e una
  riduzione all'Italia subito dopo il download.

## Che cosa resta sulla #856

- CERRA: confronto con le stazioni (la ragione per cui si preferiva CERRA:
  cattura 0,84 contro 0,71 di ERA5); richieste di più giorni e ritaglio
  all'Italia dopo il download, per rendere praticabile lo storico.
- Richieste ERA5 mensili sui campi (per la climatologia d'area).
- Le altre variabili dei consumatori d'archivio (T, UR, vento, umidità del
  suolo): la serie per punto ha T e vento, non l'umidità del suolo;
  ERA5-Land e CERRA-Land.
- La climatologia per percentili e il confronto delle distribuzioni
  servizio/addestramento (punto 6 della readiness), compresa la differenza
  di quantizzazione misurata sopra.
- La scelta della fonte di default per il ML, con l'epica frane (#712): qui
  il default resta `openmeteo`, quindi nessuna feature cambia senza una
  decisione.
