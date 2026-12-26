# HRL e alluvioni pluviali: protocollo di replay offline (#1062)

Stato: **INCONCLUSIVE**. Il 26/12/2026 gli episodi urbani datati sono 2 sui 30
richiesti: [conteggio](suolo_allagamenti_urbani_2026-12-26.md). È disponibile una prima modalità di confronto
appaiato sul motore del backtest esistente; nessun dato operativo è stato
interrogato, nessun raster è stato scaricato, nessuna misura reale né nuova
calibrazione è attestata qui.

```bash
LIMEN_BACKTEST_FLOOD_LEVEL=moderate limen backtest-flood \
  --hrl-input /dati/esperimento/frozen.json \
  > reports/pluvial_hrl.metriche.json
```

L'opzione CLI esplicita precede il pool DB, le migrazioni e le richieste HTTP.
Senza l'opzione il comportamento normale non cambia. Non è una variabile
accessibile allo scheduler o alla ricerca autonoma del Lab. Il runner usa le
funzioni `_replay`, `_metrics`, `conta_hit` e `metriche_report` dello
stesso backtest. Tiene distinti gli episodi anche se toccano la stessa
cella. Configurazione e SHA-256 dell'export sono nel report.

## Export congelato, da costruire in Lab su dati già acquisiti

Lo schema JSON `limen-flood-hrl-replay-v1` contiene:

- `model_version` (commit/versione esatta registrata dall'esportatore),
  `min_coverage` (frazione positiva fissata prima della misura) e
  `min_episodes` (es. 30, ma rappresentatività regionale da verificare);
- `baseline_manifest` e `updated_manifest`, copie del manifest density
  #1060 (product=density, reference_end=anno intero, unit=percent,
  release_date=YYYY-MM-DD, sha256 del raster). Se disponibile la data di
  pubblicazione con ora verificata, dichiarare `available_at` ISO con
  timezone; altrimenti il replay ammette lo strato dal giorno UTC seguente.
  Non confondere l'anno di riferimento con la data di rilascio;
- `episodes`: elenco di episodi indipendenti con id univoco, aoi, kind
  (pluvial oppure fluvial_control, il resto escluso), start/end in formato
  ISO a mezzanotte UTC, celle e nodi. La verità è una mappa
  `truth` cell_id → data/ora dell'evento, e `observed` è la mappa
  cell_id → date/ore delle osservazioni che consentono di misurare gli
  allarmi. Riusare il catalogo #565 e le finestre dei backtest, non creare
  un secondo catalogo;
- `nodes` (un elenco ordinato) con mappe YYYY-MM-DD → valore per
  rain_issued (previsione a 72h come effettivamente emessa),
  soil, discharge_ratio, ed eventuali quantiles già disponibili. Non
  supplire al forecast mancante con osservazioni successive;
- `cells`: elenco con static (oggetto StaticFactors, incluso cell_id e
  impermeabilizzazione baseline in 0–1), node (indice intero), lat/lon,
  municipality (codice ISTAT), baseline_coverage, updated_density
  (frazione normalizzata 0–1 oppure null), updated_coverage. Derivare le
  frazioni dividendo la media percentuale dell'artefatto #1060 per 100,
  accettando soltanto celle eleggibili. Il join geometrico deve essere
  documentato: CRS, lower-left x/y, lato e corrispondenza esatta alla
  cella o zonale per poligono; non inferire il cell_id con nearest point.
  L'input JSON è un'interfaccia di ricerca, non una nuova tabella o una
  modifica al contratto del dataset in uso.

Fixture eseguibile: `tests/unit/test_flood_hrl_replay.py`.

## Varianti e limiti

1. Baseline 2018 originale.
2. Densità candidata più recente, a parità di meteo, soglie e celle.
3. Densità candidata senza ampliamento trigger pluviale.
4. Densità candidata senza ampliamento suscettibilità pluviale.
5. Densità candidata senza entrambi. GloFAS, soglie, gate di allerta
   invariati; nessuna modifica a flood.yaml.

Le varianti usano lo stesso sottoinsieme coperto ed emesso. Una cella
esclusa per mancanza di copertura o forecast è contata, non diventa
permeabile o mancata. Nessun periodo pre-rilascio viene presentato come
skill operativa. Gli episodi fluviali vanno letti come controlli
distinti. Il carico comuni-giorno è relativo ai soli comuni rappresentati
nell'export, non a tutti i comuni d'Italia. Non è lecito estrapolarlo
da un export limitato alle aree osservate.

Restano da completare con il dataset #1060 e con l'evidenza del catalogo:
export reale e controllo semantico dei join, ablation supervisionate e
varianti fisiche del bacino a monte (solo se disponibili geometrie
idrologiche), change e confidenza separati, split cronologico e
geografico per episodi, curva a pari carico, intervalli bootstrap a blocchi,
criteri numerici preregistrati e misura indipendente. Per questo anche
un report con molte righe appaiate resta INCONCLUSIVE. Nessuna
promozione automatica, modifica alla produzione o nuovo scheduler.
