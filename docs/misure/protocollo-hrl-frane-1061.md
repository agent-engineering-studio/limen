# #1061 — HRL e suscettibilità statica (sperimentale)

Il comando offline riutilizza classificatori, frequency ratio, validazione spaziale a blocchi e bootstrap del laboratorio di suscettibilità. Confronta FR base, +IMD, +IMDC e +entrambi sul *medesimo* insieme di celle con copertura valida dei due prodotti. È un'ablazione preliminare, non cambia il laboratorio di produzione, la S o lo sfidante ML.

```sh
uv run python -m limen.cli.susceptibility_soil --input export.json \
  --density hrl-density.json --change hrl-physical-change.json \
  --output report.json --min-coverage 0.8
uv run pytest tests/unit/test_susceptibility_soil.py
```

Nessuna rete/DB, né download impliciti. I file sono locali e non si committano. Congelare export, parametri del protocollo, date e soglia di copertura prima di osservare i dati. Il comando produce gli SHA256 degli input e manifest. Schema input (valori fittizi, NON misure):

```json
{
  "crs": "EPSG:3035",
  "cutoff": "2026-12-01",
  "truth": "iffi_inventory",
  "products": {
    "density": {"sha256": "<sha256 raster>", "release_date": "2026-06-11", "available_date": "2026-06-12"},
    "change": {"sha256": "<sha256 raster>", "release_date": "2026-06-11", "available_date": "2026-06-12"}
  },
  "cells": [
    {"cell_id": "example", "x": 4500500, "y": 2500500, "landslide": true, "stratum": "thin",
     "values": {"slope_deg": 20, "elevation_m": 200, "twi": 6, "lithology": "clay", "landuse_code": "311"}}
  ]
}
```

L'export delle celle deve avere id unici e centroidi nella griglia EPSG:3035 da 1 km esattamente allineata agli artefatti #1060. Non si arrotondano i centroidi. Se non coincidono, preparare zonali per le geometrie vere e passare il dato già associato nell'export: omettere le due opzioni di artefatto e inserire in ogni cella `soil: {"density":{"value":0.4,"coverage":0.95},"change":{"value":-2,"coverage":0.93}}`. IMD è in [0,1], change fisico in punti percentuali con segno. Metadati e data di effettiva disponibilità devono essere verificati a monte, non inferiti dal nome o anno del prodotto. Le date del fixture sono illustrative, non prova dei rilasci.

Il confronto è statico ed esplorativo: output top-level sempre INCONCLUSIVE. Una cella senza frana censita non è un negativo certo e gli strati IFFI non sono etichette indipendenti. Il comando non verifica ancora separazione di poligoni/episodi correlati fra fold, recupero di eventi indipendenti datati, parità train/serve ML, score a 72 ore, fattori di versante o perdita di vegetazione. Tali attività e i veri campioni Bologna/Daunia devono seguire dopo #1060, senza promozione automatica. Riutilizzare il laboratorio #824 per S, S senza IFFI e confronti esistenti, e #568 per lo sfidante, prima di estendere il modello.

Non dedurre causalità da una maggiore AUC e non interpretare FR come probabilità. La prova non autorizza alcuna modifica a pesi/allerte.

## Misura sui dati veri: regole fissate il 26/12/2026, prima di vedere i risultati

Comando: `limen soil-landslides` (sola lettura; `LIMEN_SOIL_AOI` limita le regioni).
Domanda: aggiungere il suolo sigillato al FR di base aiuta a dire **dove** franano le
celle? Celle, blocchi, fold e bootstrap di `config/susceptibility_lab.yaml`; classi del
suolo di `susceptibility_soil.py`; copertura minima 0,8.

1. **Italia, densità 2024**, una regione alla volta: FR contro FR + densità, con due verità
   tenute separate: celle che toccano una frana IFFI; celle con una frana datata
   (FraneItalia, e-ITALICA) localizzata entro 1 km (P0, P1).
2. **Tre tessere da 100 km** (Milano, Bologna, Daunia), dove c'è anche la variazione fisica
   2021-2024: FR, + densità, + variazione, + entrambe. Descrittiva, non decide.
3. **Ridondanza:** lo stesso confronto togliendo l'uso del suolo CORINE dal FR.
   Descrittiva, non decide.

Una regione si valuta con almeno 100 celle franose e 30 blocchi. C'è **beneficio** se la
AUC sale di almeno 0,01 e il limite basso dell'intervallo al 95 % è sopra zero; c'è
**peggioramento** se il limite alto è sotto zero.

- **GO** (solo a una prova ulteriore, mai alla produzione): per tutte e due le verità,
  beneficio in almeno due terzi delle regioni valutate e nessun peggioramento.
- **NO-GO:** almeno 10 regioni valutate per una verità, e per quella il criterio non è
  raggiunto.
- **INCONCLUSIVE:** negli altri casi.

La parte **temporale** (quando) resta INCONCLUSIVE a priori: il 2024 è uscito l'11/06/2026,
dopo tutte le frane datate disponibili, e non ci sono previsioni emesse allora da rileggere.

Limiti noti prima della misura: IFFI e le frane datate si censiscono di più vicino a case e
strade, quindi un guadagno può misurare **dove si guarda** e non dove frana; una cella senza
frana censita non è una cella stabile; il raster è successivo agli eventi.

## Esito del 26/12/2026

Report: [soil_landslides_2026-12-26.md](soil_landslides_2026-12-26.md).

**Dove: NO-GO. Quando: INCONCLUSIVE.** Il motore delle frane non cambia: il suolo sigillato
non entra nella suscettibilità.

Le due verità si contraddicono. Con le frane datate c'è beneficio in 16 regioni su 18; con
IFFI in 2 su 20, e 10 peggiorano. La variazione fisica 2021-2024 non aggiunge niente nelle
tre tessere.

**Perché, letto dopo la misura** (descrittivo, non decide): la tabella «Dove stanno le
frane» del report. In pianura le celle con una frana datata sono circa 44 volte più
frequenti dove è quasi tutto costruito che dove non lo è (4,85 % contro 0,11 %); quelle IFFI
no (3,7 % contro 3,5 %). La spiegazione più semplice è che le frane datate vengono in gran
parte dalla cronaca e si notano dove ci sono case e strade. Anche i tagli stradali possono
contare: questi dati non separano le due cause. Un motore addestrato così potrebbe
imparare dove si guarda invece di dove frana.

Nel report una frana sul bordo fra due celle conta per ognuna, perciò i totali per fonte
superano di poco le righe del catalogo.

**Non provati:** quota sigillata a monte del versante (manca una geometria dei bacini),
perdita di alberi, distanza dalle strade, sfidante ML. S e S senza IFFI non sono state
rifatte: restano le misure della #824. Senza un beneficio statico non si è simulata la
previsione a 72 ore. Per riaprire servono frane datate rilevate sul
terreno o dall'alto, non dalla cronaca. Ne esistono due inventari, con i caricatori già
pronti ma non caricati in questa installazione: Emilia-Romagna 2023
(`python -m limen.cli.ingest_rer2023`) e Marche-Umbria 2022 (`python -m limen.cli.ingest_marche_umbria`). Coprono solo
quelle zone e pochi eventi.
