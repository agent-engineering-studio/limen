# Che cosa vede Copernicus GFM sui casi EMS

Esito complessivo: **INCONCLUSIVE**. Vale evento per evento, e un GO vuol dire solo che GFM si può usare lì come riferimento osservativo, per le coppie indicate sotto. Non è una misura di accuratezza e non cambia nessun punteggio.

| Evento | Esito | Perché |
|---|---|---|
| EMSR664, Romagna, maggio 2023 | **GO** | coppie indipendenti utilizzabili: 4 (Budrio, Forlì, Ravenna) |
| EMSR795, Toscana, marzo 2025 | **GO** | coppie indipendenti utilizzabili: 1 (Sesto Fiorentino) |
| EMSR843, Lombardia, settembre 2025 | **NO-GO** | GFM esclude più di metà di ogni area con un'etichetta indipendente |

## Criteri

Una coppia è utilizzabile se l'etichetta EMS è un allagamento e viene da un'altra immagine, il passaggio è entro 24 ore, il satellite riprende almeno il 90% del perimetro EMS e GFM può giudicarne almeno il 50%. Un evento è GO con almeno una coppia utilizzabile, NO-GO se GFM esclude più di metà di ogni perimetro indipendente. L'esito complessivo è GO o NO-GO solo se tutti gli eventi concordano.

Le soglie sono state scelte dopo aver visto tempi, impronte e l'area di Forlì, prima di misurare le altre; le regole su perimetro, tipo di evento ed esito complessivo dopo una revisione, a misure note.

«Osservabile» vuol dire ripreso, non escluso da GFM e non già acqua di norma. Il resto **non è asciutto**: non si sa.

## Ogni prodotto EMS

| Evento | Area | Prodotto EMS | Immagine EMS (UTC) | Passaggio GFM (UTC) | Orbita | Scarto | Ripresa | Osservabile | Referenza | Usabile |
|---|---|---|---|---|---|---|---|---|---|---|
| EMSR664 | 1 Forlì | DEL 0 | COSMO-SkyMed 2023-05-17 16:56 | S1A 2023-05-17 05:11 | 22 | -11,7 h | 2% | — | indipendente | no: area ripresa solo al 2% |
| EMSR664 | 1 Forlì | DEL 1 | RADARSAT-2 2023-05-18 16:55 | S1A 2023-05-18 16:58 | 44 | +0,1 h | 11% | — | indipendente | no: area ripresa solo al 11% |
| EMSR664 | 1 Forlì | DEL 2 | PAZ 2023-05-20 05:19 | S1A 2023-05-18 16:58 | 44 | -36,3 h | 13% | — | indipendente | no: passaggio più vicino a 36 ore |
| EMSR664 | 1 Forlì | DEL 3 | COSMO-SkyMed 2023-05-21 16:50 | S1A 2023-05-22 05:19 | 95 | +12,5 h | 100% | 64% | indipendente | sì |
| EMSR664 | 1 Forlì | GRA 0 | Pleiades 2023-05-22 10:27 | S1A 2023-05-22 05:19 | 95 | -5,1 h | 100% | 51% | indipendente | sì |
| EMSR664 | 2 Lugo | GRA 0 | SPOT-6-7 2023-05-21 10:08, aerial 2023-05-20 00:00 | — | — | — | — | — | non verificabile | no: una foto aerea ha il giorno ma non l'ora |
| EMSR664 | 3 Castel Bolognese | GRA 0 | Pleiades 2023-05-22 10:26 | S1A 2023-05-22 05:19 | 95 | -5,1 h | 100% | 27% | indipendente | no: osservabile solo al 27% |
| EMSR664 | 4 Faenza | GRA 0 | WorldView-2 2023-05-21 10:08 | S1A 2023-05-22 05:19 | 95 | +19,2 h | 100% | 35% | indipendente | no: osservabile solo al 35% |
| EMSR664 | 5 Cesena | GRA 0 | Pleiades Neo 2023-05-22 10:18 | S1A 2023-05-22 05:19 | 95 | -5,0 h | 100% | 44% | indipendente | no: osservabile solo al 44% |
| EMSR664 | 6 Budrio | GRA 0 | SPOT-6-7 2023-05-21 10:08 | S1A 2023-05-22 05:19 | 95 | +19,2 h | 100% | 67% | indipendente | sì |
| EMSR664 | 7 Ravenna | GRA 0 | SPOT-6-7 2023-05-21 10:08 | S1A 2023-05-22 05:19 | 95 | +19,2 h | 100% | 68% | indipendente | sì |
| EMSR664 | 8 Montalbano | GRA 0 | aerial 2023-05-21 00:00 | — | — | — | — | — | non verificabile | no: EMS ha mappato frane o colate, non un allagamento |
| EMSR795 | 1 Florence | DEL 0 | — | — | — | — | — | — | non verificabile | no: EMS non ha disegnato l'evento |
| EMSR795 | 2 Sesto Fiorentino | DEL 0 | Sentinel-1 2025-03-17 05:28 | S1A 2025-03-17 05:27 | 168 | 0,0 h | 100% | 61% | stessa scena | no: l'etichetta EMS viene dalla stessa immagine |
| EMSR795 | 2 Sesto Fiorentino | GRA 0 | Pleiades 2025-03-19 09:55 | S1A 2025-03-18 17:14 | 15 | -16,7 h | 100% | 61% | indipendente | sì |
| EMSR795 | 3 Marradi | DEL 0 | ICEYE 2025-03-16 00:39 | — | — | — | — | — | non verificabile | no: EMS non ha disegnato l'evento |
| EMSR795 | 4 Faenza | DEL 0 | — | — | — | — | — | — | non verificabile | no: EMS non ha disegnato l'evento |
| EMSR795 | 5 Borgo San Lorenzo | DEL 0 | Sentinel-1 2025-03-17 05:28 | — | — | — | — | — | non verificabile | no: EMS non ha disegnato l'evento |
| EMSR795 | 6 Montelupo | DEL 0 | Sentinel-1 2025-03-17 05:27 | S1A 2025-03-17 05:27 | 168 | 0,0 h | 100% | 50% | stessa scena | no: l'etichetta EMS viene dalla stessa immagine |
| EMSR795 | 7 San Piero a Sieve | GRA 0 | Pleiades 2025-03-18 10:04 | — | — | — | — | — | non verificabile | no: EMS non ha disegnato l'evento |
| EMSR795 | 8 Empoli | GRA 0 | Pleiades 2025-03-18 10:02 | — | — | — | — | — | non verificabile | no: EMS non ha disegnato l'evento |
| EMSR843 | 1 Seveso | DEL 0 | WorldView-2 2025-09-24 10:01 | S1A 2025-09-25 05:27 | 168 | +19,4 h | 100% | 33% | indipendente | no: osservabile solo al 33% |
| EMSR843 | 1 Seveso | DEL 1 | SPOT-6-7 2025-09-25 10:06 | S1A 2025-09-25 05:27 | 168 | -4,6 h | 100% | 33% | indipendente | no: osservabile solo al 33% |
| EMSR843 | 2 Blevio | GRA 0 | GeoEye-1 2025-09-24 10:35 | — | — | — | — | — | non verificabile | no: EMS ha mappato frane o colate, non un allagamento |

## Pixel misurati

| Evento | Area | Prodotto | km² | Ripresi | Osservabili | Acqua di norma | Allagato per GFM |
|---|---|---|---|---|---|---|---|
| EMSR664 | 1 Forlì | DEL 3 | 3207 | 100% | 64% | 1% | 62,98 km² |
| EMSR664 | 1 Forlì | GRA 0 | 50 | 100% | 51% | 0% | 0,09 km² |
| EMSR664 | 3 Castel Bolognese | GRA 0 | 46 | 100% | 27% | 0% | 0,07 km² |
| EMSR664 | 4 Faenza | GRA 0 | 13 | 100% | 35% | 0% | 0,00 km² |
| EMSR664 | 5 Cesena | GRA 0 | 25 | 100% | 44% | 0% | 0,03 km² |
| EMSR664 | 6 Budrio | GRA 0 | 596 | 100% | 67% | 0% | 1,85 km² |
| EMSR664 | 7 Ravenna | GRA 0 | 419 | 96% | 68% | 6% | 8,80 km² |
| EMSR795 | 2 Sesto Fiorentino | DEL 0 | 96 | 100% | 61% | 2% | 0,83 km² |
| EMSR795 | 2 Sesto Fiorentino | GRA 0 | 96 | 100% | 61% | 2% | 0,03 km² |
| EMSR795 | 6 Montelupo | DEL 0 | 440 | 100% | 50% | 1% | 23,10 km² |
| EMSR843 | 1 Seveso | DEL 0 | 327 | 100% | 33% | 0% | 0,06 km² |
| EMSR843 | 1 Seveso | DEL 1 | 327 | 100% | 33% | 0% | 0,06 km² |

In questa corsa 12 misure sono state rifatte dai raster e tornano identiche.

## Ritardi

| Evento | Passaggio GFM (UTC) | Pubblicato dopo | Elaborato il | Versione |
|---|---|---|---|---|
| EMSR664 | 2023-05-17 05:11 | riprocessamento | 2024-05-18 | GFM v3.1.0 |
| EMSR664 | 2023-05-18 16:58 | riprocessamento | 2024-05-07 | GFM v3.1.0 |
| EMSR664 | 2023-05-22 05:19 | riprocessamento | 2024-04-30 | GFM v3.1.0 |
| EMSR795 | 2025-03-17 05:27 | 2,8 h | 2025-03-17 | GFM v3.1.0 |
| EMSR795 | 2025-03-18 17:14 | 4,5 h | 2025-03-18 | GFM v3.1.0 |
| EMSR843 | 2025-09-25 05:27 | 2,1 h | 2025-09-25 | v4.0.0 |

## Limiti

- Il perimetro EMS è quello del prodotto, non la nuvolosità o il bordo della singola immagine.
- Il passaggio utile in Romagna è del 22 maggio 2023: vede la piena che resta, non il picco.
- Il prodotto GFM del 2023 è un riprocessamento: non dice in quanto tempo sarebbe arrivato allora.
- «Utilizzabile» non vuol dire ricco: dove GFM vede quasi niente acqua (ultima colonna) il confronto dice poco. Il caso solido è la Romagna.
- Tre eventi non descrivono tutta l'Italia.
- Quanto GFM ed EMS concordino non è misurato qui.

## Dati

Metadati raccolti il 2026-12-25 e 2026-12-26; condizioni d'uso: https://global-flood.emergency.copernicus.eu/api/v1/terms/ (accesso libero e gratuito, con attribuzione).

- https://stac.eodc.eu/api/v1 (STAC, collezione GFM)
- https://data.eodc.eu/collections (raster GFM, solo le finestre misurate)
- https://catalogue.dataspace.copernicus.eu/odata/v1 (impronte delle scene Sentinel-1)
- https://rapidmapping.emergency.copernicus.eu (attivazioni EMS)

Contains modified Copernicus Emergency Management Service information [2023, 2025].

## Provenienza

| | |
|---|---|
| generato | 2026-12-25T23:57:08+00:00 |
| commit | `88fac52a892f5aef8510951a90a8349a0bb7a83b` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `limen gfm-coverage` |
| `LIMEN_GFM_SAMPLE_DIR` | `<percorso locale>` |
| `LIMEN_REPORTS_DIR` | `<percorso locale>` |
