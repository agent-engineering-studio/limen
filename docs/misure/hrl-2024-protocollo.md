# HRL 2024: dataset sperimentale, fase 1 (#1060)

Stato al 26 dicembre 2026: **2021 e 2024 acquisiti e verificati** su tre tessere
europee da 100 km (Milano, Bologna, Daunia), da WEkEO, dataset
`EO:EEA:DAT:HRL:IMP`. **2018: INCONCLUSIVE.** Il catalogo lo offre
(`IMD_2018_100m_eu_03035_v020`), ma WEkEO lo prende dal server dell'Agenzia
europea dell'ambiente, che risponde 503; l'ImageServer pubblico risponde 403.

Codifica letta dai file: densità 0-100, 255 fuori copertura; variazione e
supporto `offset201` (100 = nessun cambio, 201 = invariato non sigillato).
I file non dichiarano un nodata: lo esclude il decodificatore.

```bash
uv run limen hrl-samples     # 19 file, circa 200 MB, in $DATA_ROOT/research/hrl
LIMEN_HRL_ISPRA=ispra.csv uv run limen hrl-compare   # report e snapshot da 1 km
```

`hrl-samples` vuole `WEKEO__USERNAME` e `WEKEO__PASSWORD`, e la licenza dei dati
accettata una volta sul sito di WEkEO. Rilanciarlo non riscarica ciò che c'è.
La revisione 2021 (`V01_R02`) non ha una data pubblica: negli snapshot vale il
giorno dello scarico, così un replay non la usa prima.

Il CSV ISPRA viene dalla
[tabella comunale SNPA 2026](https://www.snpambiente.it/wp-content/uploads/2026/10/consumo_suolo_2026_dati_principali-1.xlsx)
(CC BY 4.0, SHA-256 `716e884e4249c6585b0d5d869a2dc76fd1c7bb14205a2e54e8d56e867b8cf3bd`),
togliendo agli ettari 2025 gli incrementi netti degli anni seguenti:

```bash
uv run --no-project --with openpyxl python - tabella.xlsx ispra.csv <<'PY'
import csv, sys, openpyxl
righe = openpyxl.load_workbook(sys.argv[1], read_only=True, data_only=True)[
    "Comuni_2006_2025"].iter_rows(values_only=True)
testa = list(next(righe))
with open(sys.argv[2], "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["istat_code", "ha_2021", "ha_2024", "pct_2025", "ha_2025"])
    for r in righe:
        if r[0] is None:
            continue
        v = dict(zip(testa, r))
        netto = lambda y: v[f"Incremento netto {y}-{y + 1} [ettari]"]
        ha = v["Suolo consumato 2025 [ettari]"]
        ha24 = ha - netto(2024)
        ha21 = ha24 - netto(2023) - netto(2022) - netto(2021)
        w.writerow([f"{int(r[0]):06d}", round(ha21, 3), round(ha24, 3),
                    v["Suolo consumato 2025 [%]"], ha])
PY
```

## Procedura operativa

1. Recuperare un piccolo campione ufficiale per AOI, al più 10.000 celle di
   output, senza scaricare il paese. Preferire il pacchetto ufficiale 100 m
   o il prodotto 10 m, aggregato aritmeticamente su celle complete.
   Il raster deve iniziare su un bordo chilometrico EPSG:3035 ed essere
   orientato a nord. Non ricampionare per imitare una media (nearest
   neighbour non è media di superficie), non ritagliare eliminando i
   pixel mancanti. Documentare geometria effettiva dell'AOI.
2. Verificare metadata, anno di riferimento, versione, release, data di
   acquisizione, modalità di codifica, licenza e citazione. Non usare
   URL firmati o credenziali come sorgente nel manifest. Il parser verifica
   il contratto strutturale, non certifica l'origine del file; le informazioni
   in ingresso sono dichiarate dall'operatore.
3. Produrre lo snapshot sperimentale (senza database, nessun job di
   produzione). Esempio con valori di metadata da sostituire con quelli
   del prodotto effettivamente ottenuto:

```bash
uv run python -m limen.integrations.imperviousness.research \
    --raster /data/research/hrl/2024/milano-imd-100m.tif \
    --output /data/research/hrl/2024/milano-imd-100m-v1.json \
    --product density --reference-start 2024 --reference-end 2024 \
    --version <versione-da-metadati> --release-date <data-versione> \
    --retrieval-date <data-download> \
    --source https://doi.org/10.2909/982010c7-1efa-441f-a758-7ecb20bdaac4 \
    --license <licenza-da-metadati> --encoding percent --min-coverage 0.8
```

La quota 0,8 è un esempio, non una soglia di promozione scientifica.
Registrare la scelta prima della misura. La copertura usa **l'intera
cella** (non solo quella terrestre), esplicitamente; pertanto le celle di
costa con copertura parziale possono restare non valutabili. Per usare
un denominatore terrestre serve la relativa maschera verificata e una
nuova versione del contratto. Nessun dato mancante è implicitamente
zero.

4. Per [IMDC/IMDCS](https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness/imperviousness-change-2021-2024)
   usare file separati con `--product physical_change` oppure
   `technical_change`, riferimento 2021 e 2024. Verificare la codifica
   del file nei metadati ufficiali prima di scegliere `signed` (valori
   da -100 a +100) o `offset201` (0..200, 201 invariato non sigillato).
   Mai sottrarre semplicemente status di anni diversi. I valori sono
   punti percentuali; negativo significa diminuzione. Confidence
   resta una variabile distinta, non deducibile dalla copertura.
5. Confrontare 2018, 2021, 2024 su supporto comune; non sostituire mai
   l'output 2018 di produzione. Il replay usa `--cutoff YYYY-MM-DD`
   e rifiuta una versione rilasciata dopo la data di previsione. La release
   è condizione necessaria, non prova dell'effettiva disponibilità del file
   presso il sistema nel giorno del replay.

## Contratto di interscambio

JSON immutabile con `schema_version: 1`, `manifest` (prodotto, anno
iniziale/finale, versione, release/retrieval, fonte/licenza, SHA-256,
risoluzione, CRS, lato cella, unità, soglia e denominatore di copertura,
cutoff e stato) e `cells`. Ogni cella contiene `x_min`, `y_min` (angolo
sud-ovest EPSG:3035), `mean` in percentuale per IMD, punti percentuali
per IMDC/IMDCS, `valid_fraction`, `eligible`, `status`.
Per il campo Limen `imperviousness_norm`, convertire `mean / 100` solo
per le celle density eleggibili. Il match con celle/eventi DB deve
essere geometrico verificato e registrato; non assumere un ID arbitrario
né usare il vicino più prossimo. Non associare il dato tecnico a
cambiamento fisico. AVAILABLE significa dato strutturalmente disponibile
sopra la soglia richiesta, non GO scientifico. Un tentativo ripetuto e
identico è idempotente; un file esistente diverso è rifiutato.

## Test e passi ancora necessari

`uv run pytest tests/unit/test_hrl_research.py` prova i raster sintetici:
0 distinto da ignoto, delta signed/offset, risoluzione 10 m mantenuta,
copertura parziale, release futura, immutabilità. Nessun servizio esterno.

Per il confronto con il 2018 si aspetta che il server europeo torni. Solo dopo
si valuta l'integrazione con le pipeline esistenti, a valle delle misure #1062 e
#1061. Nessuna modifica a bootstrap, DB, soglie o configurazione operativa.
