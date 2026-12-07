# Limen 90 · ML Readiness (#833)

Stato al 7 dicembre 2026, misurato sull'installazione in esercizio (immagine
`sha-f010e2f`, database `limen-postgres`) in sola lettura: ogni sessione
`psql` era dentro `BEGIN READ ONLY; … ROLLBACK;`. Parte dell'epica #345.
Questo audit misura e basta: non addestra, non registra, non promuove, non
accende lo shadow.

**Verdetto: NO-GO** per usare lo sfidante ML in ombra come sfidante del
benchmark (#826). Non c'è un modello da confrontare, e il dataset da cui
nascerebbe ha due difetti che darebbero un AUC alto per le ragioni sbagliate
(sezione «Leakage»).

## Che cosa c'è (inventario)

| Pezzo | Stato misurato | Note |
|---|---|---|
| Versioni (`uv.lock` = immagine del worker) | limen-ml 0.4.0, limen-core 0.17.0, lightgbm 4.7.0, mlflow 3.18.0, shap 0.54.1, optuna 5.1.0, onnxruntime 1.32.0, egms-client 0.13.1 | stesse versioni nel lockfile e nel container `limen-worker` |
| `training_samples` | 37.476 righe, **solo frane** | 6.246 positivi (`italica`), 31.230 controlli (`background`); estratte tutte il 2026-11-08 14:36 UTC |
| Incendio, alluvione | 0 campioni | nessun dataset per #485 né per un primo sfidante alluvionale |
| `split_block` | 224 blocchi, da 1 a 557 righe, mediana 198,5 | positivi concentrati (blocco `16\|88`: 387 positivi su 557) |
| Versionamento del dataset | `dataset_version_id` **NULL su tutte le 37.476 righe** | la matrice ha uno SHA (`limen_ml.matrix_sha`) ma finisce solo sul run MLflow, che non c'è |
| MLflow | nessun container (per progetto: il tracking è il database `mlflow` sullo stesso Postgres) | il database `mlflow` ha **0 tabelle**; `/var/lib/limen/mlruns` nel worker è vuota. Nessun run, nessun modello registrato, nessuna versione |
| Shadow | `SCORING__MODE=champion_only` nel worker | passo `shadow_ml` del notturno: **13 su 13** «skipped, scoring mode is not shadow» negli ultimi 30 giorni |
| `model_runs` | **0 righe** in tutte le 38 partizioni (2026-11-07 … 2026-12-14) e nella `_default` | |
| Drift | `drift_monitor` ok 13/13, 0,5–0,9 s, `triggered=false` | senza righe in `model_runs` è un controllo a vuoto, non una misura |
| Retrain | 13/13 «skipped, no drift trigger» | |
| Notturno | 13 notti su 30 hanno girato | il Mac host va in sospensione (vedi #345) |
| `dataset_versions` | 113 righe | EGMS: 40 versioni dal 2026-11-13; `cell_insar_features` 312.550 celle su 20 versioni, periodo 2020-12-09 → 2025-11-19, 276.794 con velocità verticale |
| `egms_release` (notturno) | 5 errori su 13 (`ConnectTimeout`, poi `EgmsError`) | il controllo della nuova release non risponde |
| Backup | ultimo riuscito **2026-11-27**; 4 errori, gli ultimi 2026-12-06 e 2026-12-07 (`EndpointConnectionError`) | il backup include `mlflow.dump` e `mlruns.tar.gz`, ma oggi sarebbero vuoti; il ripristino è documentato (`make restore`, `docs/runbook.md`), non provato qui |

Le misure dell'8-9 novembre nelle issue chiuse (#486: «dataset, registry e
FIRMS assenti, shadow spento») valgono ancora per registry e shadow: il
dataset frane è stato estratto quel giorno, ma non è mai stato addestrato un
modello su questa installazione.

## Open-Meteo e CERRA: la pioggia d'addestramento

`ml/rain_features.py` chiede all'archivio il modello `cerra`. Sull'istanza
propria (`OPENMETEO__ARCHIVE_URL=http://openmeteo:8080/v1/archive`), stesso
punto (41,0 N 16,5 E), 72 ore:

| modello | 10-12/11/2019 | 10-12/11/2001 | 20-22/11/2026 |
|---|---|---|---|
| `cerra` | 72 null | 72 null | 72 null |
| `era5_land` | 72 null | 72 null | 72 null |
| `ecmwf_ifs025` | 72 null | 72 null | 6,0 mm |
| `era5` | 49,7 mm | 13,3 mm | 1,1 mm |
| (nessuno) | 49,9 mm | 13,3 mm | 5,7 mm |

Il client trasformava ogni `null` in 0,0 mm (`_parse_hourly`), quindi la serie
non era vuota e `enrich_rain_features` scriveva aggregati a zero **senza**
nemmeno il flag `degraded`. Impatto sui dati di oggi:

- 5.389 campioni hanno il blocco `rain`, tutti del 2000-2001 (5.346 controlli,
  43 positivi), riempiti quando l'archivio rispondeva davvero: 5.377 hanno
  `rain_30d_mm > 0`, 12 a zero;
- 32.087 campioni (86 %) **non hanno pioggia**; rilanciato oggi, `limen train`
  li avrebbe riempiti tutti di zeri.

Corretto in questa PR (sotto). Resta la scelta della fonte: CERRA non è
sincronizzato sull'istanza propria, ERA5 sì. Cambiare fonte cambia le feature
del modello, quindi va deciso con l'epica frane (#712), non qui.

Lo stesso schema tocca l'incendio: `ml/fire_features.py` usa il modello di
default (`OPENMETEO__MODELS=ecmwf_ifs025`), che sull'archivio dell'istanza
propria ha solo i giorni recenti. Lì il danno è minore: un giorno senza
osservazione non viene scritto e il campione resta in attesa. Ma la storia
FWI per addestrare non arriverebbe.

## Leakage e coerenza addestramento/servizio

1. **Confondimento temporale dei controlli.** Il tempo dei controlli è
   `2000-01-01 + (sha256(cella) mod 3650) giorni`: cadono **tutti** fra il 2000
   e il 2009. I positivi vanno dal 2000 al 2021: **4.050 su 6.246 (65 %)**
   stanno in anni senza un solo controllo. Ogni feature che dipende dalla data
   (copertura della pioggia, completezza del catalogo sismico, inizio della
   serie EGMS) separa le classi per data, non per pericolo.
2. **Pioggia mancante = 0 e quasi solo sui positivi.** `rain.*` non è fra le
   feature «non misurate» (`NON_MISURATA_SE_ASSENTE`): un campione senza blocco
   entra con 0,0. Senza pioggia: 99,3 % dei positivi contro 82,9 % dei
   controlli. Fra i campioni con pioggia, `rain_30d_mm` medio è 161 mm sui
   positivi e 83 mm sui controlli, quindi il segnale c'è; ma sulla matrice
   intera il modello impara «zero pioggia ⇒ frana», cioè il contrario.
   Al servizio la pioggia c'è sempre (`_bundle_to_feature_row`).
3. **InSAR dopo l'inizio della serie.** I campioni hanno InSAR vuoto (estratti
   prima del caricamento EGMS del 13/11). Riestratti oggi, `_insar_al` darebbe
   la misura ai soli 160 positivi dal 9/12/2020 in poi e a **nessun**
   controllo: la presenza del valore sarebbe l'etichetta. `_insar_al` evita il
   dato futuro, non il confondimento del punto 1.
4. **Inventario IFFI come feature.** `distance_to_iffi_m` (mediana 185 m sui
   positivi, 768 m sui controlli) e `iffi_density_500` (18 contro 2) vengono
   dall'inventario di oggi, non da quello alla data del campione, e i positivi
   ITALICA sono spesso frane censite anche in IFFI. È predisposizione vera, ma
   anche una via per cui l'etichetta rientra: va misurata con e senza.
5. **Statiche vuote in addestramento, piene al servizio.** `susc_ispra` e
   `twi` sono NULL sul 100 % dei campioni; il bundle di servizio li porta. Il
   modello non le userebbe: non è leakage, è un modello cieco a due fattori
   della V1. `pai_class_norm` manca sul 47 % dei controlli e sul 12 % dei
   positivi (0 in entrambi i percorsi): la mancanza stessa è informativa.
6. **Pioggia di servizio ≠ pioggia di addestramento.** Servizio: previsione
   `ecmwf_ifs025`, finestra di 48 h (quindi `rain_72h_mm` è un limite
   inferiore, scritto nel codice) e `api_30_mm` per i 30 giorni.
   Addestramento: rianalisi CERRA (o ERA5) oraria. Prodotti e risoluzioni
   diverse: serve almeno un confronto delle distribuzioni prima di leggere lo
   shadow.
7. **FIRMS / incendio.** `_fire_days_before` conta solo i giorni
   **strettamente prima** della data: nessun leakage. Ma non ci sono campioni
   incendio, quindi non è misurato su dati veri.
8. **Sismica.** `_pga_max_before` usa la stessa finestra e la stessa query di
   `SeismicCheck`, solo eventi fino al campione: coerente.

## Correzione in questa PR

- `OpenMeteoHttpClient.get_rainfall_grid(..., require_precipitation=True)`:
  un nodo con precipitazione `null` a ogni ora torna come serie vuota e logga
  `integration.degraded reason=precipitation_all_null`. Il default resta
  invariato, quindi backtest e servizio non cambiano.
- `enrich_rain_features` lo chiede, e un nodo senza pioggia **non scrive
  niente**: il campione resta in attesa e il conteggio esce in
  `rain_enrich.done unmeasured=N`. Prima scriveva zeri con un flag
  `degraded` che l'addestramento non legge.
- Test: `tests/unit/test_feature_enrichers.py` (serie tutta null → vuota;
  campione degradato non scritto).

Nessun cambio a punteggi, YAML, motori o soglie; nessun modello addestrato.

## Matrice di readiness per pericolo

| | Frane | Alluvione | Incendio |
|---|---|---|---|
| Dataset versionato | no (`dataset_version_id` NULL) | no (0 campioni) | no (0 campioni) |
| Feature as-of | no (punti 1-3) | n/d | codice ok, dati assenti |
| Pioggia storica | 14 % dei campioni; fonte `cerra` vuota sull'istanza | n/d | `ecmwf_ifs025` in archivio vuoto prima dei giorni recenti |
| Modello registrato | no | no | no |
| Shadow 7 notti | no (spento, 0 righe) | no | no |
| Backup degli artefatti | backup fermo al 27/11 | — | — |
| **Readiness** | **NO-GO** | **NO-GO** | **NO-GO** |

## Che cosa serve per un GO (lavoro residuo della #833)

In ordine, ognuno in un ambiente isolato (copia del database, mai la
produzione):

1. **Fonte della pioggia storica**: sincronizzare `cerra` sull'istanza
   Open-Meteo, oppure passare a `era5` con una decisione nell'epica #712 (ERA5
   cattura meno pioggia d'innesco: 0,71 contro 0,84).
2. **Controlli abbinati nel tempo**: il tempo di un controllo va estratto
   dalla stessa distribuzione dei positivi (anno e stagione), non da una
   finestra fissa 2000-2009. È una modifica a `feature_store.py`, da fare con
   la #712 perché cambia il dataset.
3. **Pioggia mancante come NaN**, non 0, in `to_matrix`; idem per le feature
   per cui «assente» non vuol dire zero.
4. **Riestrarre** con `dataset_version_id` valorizzato e lo SHA della matrice
   nel report d'addestramento; ablazione con e senza le feature IFFI.
5. **Addestrare e registrare** (MLflow su Postgres, già configurato), poi
   `SCORING__MODE=shadow` **sull'ambiente isolato** per sette notti
   consecutive, con drift su righe vere.
6. **Backup**: l'endpoint del bucket non risponde dal 6/12; senza backup un
   registry riempito sarebbe un artefatto non recuperabile.
7. **Incendio (#485)** e **alluvione**: estrazione dei campioni; per
   l'incendio prima la fonte meteo storica (punto 1, stessa causa).

## Riproduzione

Le query (sola lettura) sono in questa forma:

```bash
docker exec -i limen-postgres psql -U limen -d limen -X -q <<'SQL'
BEGIN READ ONLY;
SELECT hazard_type, label_source, label, count(*) FROM training_samples GROUP BY 1,2,3;
SELECT job_id, scope, status, count(*) FROM job_runs
 WHERE job_id = 'limen-nightly' AND started_at > now() - interval '30 days' GROUP BY 1,2,3;
SELECT count(*) FROM model_runs;
ROLLBACK;
SQL
# registry MLflow (database `mlflow`, stesso Postgres)
docker exec -i limen-postgres psql -U limen -d mlflow -X -q -c '\dt'
# archivio Open-Meteo dell'istanza propria, per modello
curl -s 'http://127.0.0.1:8085/v1/archive?latitude=41&longitude=16.5&hourly=precipitation&start_date=2019-11-10&end_date=2019-11-12&timezone=UTC&models=cerra'
```
