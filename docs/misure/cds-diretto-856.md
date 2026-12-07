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
| Richiesta, download per giorno, lettura NetCDF in serie orarie per nodo | `src/limen/integrations/copernicus/cds_reanalysis.py` |
| Fonte esplicita della pioggia d'addestramento | `LIMEN_TRAIN_RAIN_SOURCE=openmeteo` (default, com'era) \| `cds-era5` \| `cds-cerra` |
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
  ritaglia**: il file copre l'intero dominio europeo. L'ora che chiude alle
  00 sta nella corsa delle 21 del giorno prima, che quindi si scarica anch'essa.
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

| Job | Stato dopo 68 min | Limite QoS |
|---|---|---|
| ERA5 | `accepted` (in coda, non partito) | «Number of available slots for this dataset has been reached»: **2.909 richieste in coda, 100 in esecuzione** sul dataset |
| CERRA | `accepted` (in coda, non partito) | lo stesso limite del dataset, **più** «The maximum number of requests that access the ECMWF-MARS-C3S archive is 65»: **1.760 in coda, 65 in esecuzione** |

CERRA sta nell'archivio MARS (nastro), ERA5 single levels no: CERRA ha un
secondo collo di bottiglia.

<!-- RISULTATI_LIVE -->

## Che cosa vuol dire per `limen train`

Con un file per giorno, una finestra di 30 giorni sono ~31 richieste ERA5 o
~32 CERRA; i gruppi di giorni consecutivi riusano i file. I 37.476 campioni
frane cadono fra il 2000 e il 2021 su ~7.000 giorni distinti: con la coda
misurata oggi (un'ora e più per richiesta prima che parta, 100 slot per tutti
gli utenti) lo storico completo dal CDS è un lavoro di **giorni**, da far
girare sull'host in background, non dentro una sessione. Il riuso della
cartella lo rende riprendibile: un giro interrotto non rifà i giorni già
scaricati.

Due strade per accorciarlo, non fatte qui:

1. **Richieste mensili** invece che giornaliere per ERA5 (un mese d'Italia
   oraria è piccolo): un trentesimo delle richieste in coda.
2. **`reanalysis-era5-single-levels-timeseries`** (ARCO, CC-BY-4.0): serie
   orarie per punto, `total_precipitation` compresa, servite da un archivio
   ottimizzato per il tempo invece che dai campi giornalieri. Per nodi
   sparsi è la forma giusta; da misurare.

## Che cosa resta sulla #856

- Le misure dal vivo sopra, se la coda non le ha date oggi (equivalenza con
  `era5` di Open-Meteo su qualche nodo, dimensione, tempo di lettura CERRA
  sul dominio intero).
- Richieste mensili per ERA5 e la prova della serie ARCO per punto.
- Le altre variabili dei consumatori d'archivio (T, UR, vento, umidità del
  suolo), ERA5-Land e CERRA-Land.
- La climatologia per percentili, e il confronto delle distribuzioni
  servizio/addestramento (punto 6 della readiness).
- La scelta della fonte di default per il ML, con l'epica frane (#712):
  qui il default resta `openmeteo`, quindi nessuna feature cambia senza una
  decisione.
