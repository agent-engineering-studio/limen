# Limen 90 — audit delle evidenze (#345, P0)

Misura del **5 dicembre 2026**, sul branch `research/limen90-audit` (HEAD `0127501`).

**Perimetro.** Audit in sola lettura, come chiede l'epica:
- non cambia scoring, soglie né comportamento operativo;
- sul DB operativo ha usato solo transazioni `READ ONLY`.

**Obiettivo dell'epica.** Cogliere entro 72 h il 90 % degli eventi verificati, con al massimo il 10 % di comuni-giorno in allerta. Le tappe 80/85/90 % sono traguardi di ricerca, non stime.

**Fonti.**
- `verifiche_eventi`, `job_runs`, `risk_assessments`, `training_samples`, `model_runs` e `cell_static_factors` sul DB `limen-postgres`, interrogati il 05/12 tra le 10:14 e le 10:19 UTC.
- `limen verifiche-report` lanciato nel container `limen-api`.
- I 188 report in `docs/misure` con la loro provenienza.
- Lo storico di issue e PR del repository.
- `uv.lock` e i pacchetti installati nel container `limen-worker`.

Questo documento non è un report di `limen archivia-report` e non entra nell'indice di `README.md`.

---

## 1. Sintesi

| Pericolo | Miglior punto archiviato al ≤ 10 % di carico | Miglior richiamo archiviato | In esercizio (`verifiche-report`, dal 7/11) | Verdetto |
|---|---|---|---|---|
| Frana | v1.1 (`pai2024`), 12 finestre: **74,4 % (232/312) a 9,7 %** di comuni-giorno, con la soglia Moderato reale | cancello 0,5: 83,0 % al 13,1 %. Taglio scelto per regione al 10 %: 88,1 %, ma in campione | 31 verificati, **2 anticipati**, carico lordo **63,2 %**. v1.1 dal 27/11: 0/8, +24 h 39,6 % | Lontano. Il backtest usa pioggia osservata, l'esercizio pioggia prevista: lo scarto 9,7 → 39,6 % non è spiegato |
| Alluvione | Lombardia `issued`: **80 %** con base 8 %. Emilia-Romagna: 77 % con base 7 % (unità: cella-giorno) | idrometri ER: 90 %, ma con base 28 % | 15 verificati, **8 anticipati (53 %)**, carico 10,2 % (+24 h 6,2 %) | Carico vicino al limite, richiamo a metà. Solo 2 regioni nel backtest, tutte a `flood-v1.3.0` (l'esercizio è a v1.4.0) |
| Incendio | `High`: 62–68 % con carico per cella 4,6–8,5 %. Cancello 0,5: 66–72 % al 7 % circa (unità: cella-giorno, non comune-giorno) | tetto 95/35 con cancello 0,3: 91 % nel 2025, ma base 27 % | 3 verificati, 1 anticipato, carico 1,2 % | Nessuna statistica: 3 eventi. Il backtest non usa il metro della #345 |

**Le cinque cose che contano di più.**
1. **Il denominatore è il collo di bottiglia, come previsto dall'epica.**
   - `verifiche_eventi` ha 89 righe, tutte di stampa, in 4 settimane (5/11–2/12).
   - Gli eventi verificabili sono 31 frane, 15 alluvioni e 3 incendi; 26 righe su 89 sono `non_verificabile`.
   - L'obiettivo P0 è di 300 episodi indipendenti per pericolo: oggi si è al 10 %, al 5 % e all'1 %.
2. **Backtest ed esercizio non usano lo stesso metro**, quindi i loro numeri non si possono confrontare direttamente (§4).
3. **L'esercizio degli ultimi 10 giorni non è misurabile in modo pulito.**
   - Il worker è rimasto fermo il 28, 29 e 30/11 e il 2/12.
   - `limen-nightly`, `limen-raccolta-eventi`, `limen-daily-report` e `limen-fedelta-racconti` non chiudono una corsa riuscita dal 26–27/11.
   - L'immagine in esercizio (`sha-4b4d26b`) non contiene #819, #822 e #823: mancano il filtro `measured` sulle previsioni e le migrazioni 105 e 106.
   - Dal 4/12 non c'è nessun evento registrato: la rimisura chiesta per l'11/12 oggi è vuota.
4. **Il ML non è riproducibile.**
   - `model_runs` ha 0 righe e il database `mlflow` ha 0 tabelle.
   - `mlruns` è vuota.
   - `training_samples` contiene solo frane, fino al 2021.
   - La promozione chiede un FAR per cella ≤ 30 %, che `landslide.yaml` stesso dichiara irraggiungibile anche per un oracolo.
5. **Nessuna variante archiviata raggiunge il 90 % al ≤ 10 %**, per nessun pericolo. Per la frana la leva più forte già misurata è stata la pioggia relativa più il cancello (v1.1). Tutte le altre leve di pioggia e suolo provate sono risultate negative (§3).

---

## 2. Stato misurato al 05/12/2026

### 2.1 Verità: `verifiche_eventi`

| Pericolo | Anticipata | Contemporanea | Mancata | Non verificabile | Totale |
|---|---|---|---|---|---|
| Frana | 2 | 2 | 27 | 26 | 57 |
| Alluvione | 8 | 3 | 4 | 11 | 26 |
| Incendio | 1 | 2 | 0 | 3 | 6 |

**Perché un evento è `non_verificabile`.**
- In 28 casi lo sfondo dei giorni precedenti non è più nello storico, perché le previsioni partono dal 4–6/11.
- In 8 casi il pericolo non era stato valutato nei giorni precedenti.
- In 3 casi nessuna corsa previsionale puntava all'evento.
- In 1 caso l'evento precede lo storico.

**Copertura.**
- Frane: Liguria 14, Toscana 12, Campania 10, poi poche unità in altre 10 regioni.
- Alluvioni: Campania 7, Lazio 4, Toscana 4, poi poche unità in altre 8 regioni.
- Incendi: Sicilia 3, Sardegna 2, Marche 1.
- Undici regioni non hanno nessuna frana. Per le stagioni c'è solo novembre.

**Precisione.**
- Ora: prevale T3 (76 righe su 89).
- Luogo: prevale P10. Nessuna riga è P0 o P1.

**Provenienza.**
- Tutte le righe vengono dalla stampa: `fonti` contiene solo `{url, data, titolo, testata}`.
- Nessuna riga viene da un ente (#509). L'unica riga `ente` in `dataset_versions` è di prova.
- La tabella non distingue `registra-verifica` da `raccolta-eventi`.

**Deduplicazione.**
- Nessun duplicato con lo stesso pericolo, gli stessi comuni e lo stesso giorno.
- La chiave però è solo lo slug. Lo stesso episodio dalla stampa e da un ente, oppure su due giorni o su più comuni, dà più righe. Non esiste una deduplicazione per episodio nello spazio e nel tempo.

**Cataloghi indipendenti caricati (`landslide_events`).**

| Catalogo | Eventi | Periodo |
|---|---|---|
| FraneItalia | 8.743 | 2010–2024 |
| RER2023 | 3.786 | 2023 |
| NR | 3.639 | — |
| IR | 2.673 | — |
| Marche-Umbria 2022 | 274 | 2022 |

- Il backtest per comune li usa.
- RER2023 non è ancora entrato in nessun backtest.
- Gli eventi `flood_events` di Copernicus EMS sono fermi al 7/11.

### 2.2 Esercizio

**`limen verifiche-report` del 05/12** (7.901 comuni × 22 giorni, dal 7/11 al 5/12, sfondo compreso):

| Pericolo | Verificati | Anticipati ≥ 6 h sopra lo sfondo | Con previsione ≥ Moderato | Tasso di base | Carico | Anticipo mediano |
|---|---|---|---|---|---|---|
| Frana | 31 | 2 (6 %) | 27 (87 %) | **100 %** | **63,2 %** | 39 h |
| Alluvione | 15 | 8 (53 %) | 9 (60 %) | 27 % | 10,2 % | 29 h |
| Incendio | 3 | 1 (33 %) | 2 (67 %) | 67 % | 1,2 % | 80 h |

- Per la frana lo sfondo è sempre già ≥ Moderato: l'87 % di eventi «apparenti» non è previsione.
- `LIMEN_VERIFICHE_DAL=2026-12-04` restituisce `verifiche_report.vuoto`: dal 4/12 non c'è nessun evento.

**Continuità del worker** (righe di `risk_assessments` per giorno UTC e battiti di `limen-worker-heartbeat`):
- 28, 29 e 30/11 e 2/12: zero righe e zero battiti.
- 3/12: 45 battiti.
- 4/12: parziale per alluvione (2.892 righe) e incendio (121.899).
- Le partizioni `*_default` sono vuote: quella parte è a posto.

**Job fermi.**

| Job | Ultima corsa riuscita | Note |
|---|---|---|
| `limen-nightly` | 27/11 03:29 | 21 errori |
| `limen-raccolta-eventi` | 27/11 | Questo da solo spiega l'assenza di eventi dopo il 2/12 |
| `limen-daily-report` | 27/11 | |
| `limen-fedelta-racconti` | 26/11 | |

- `limen-worker-interruzione` registra 16 interruzioni; l'ultima è del 5/12 alle 10:02.

**`latest_risk`.**
- Frana e alluvione: tutte le celle sono misurate.
- Incendio: **13,07 %** delle celle non misurate (40.849).

**`latest_forecast`.**
- Non ha ancora la colonna `measured`: la migrazione 106 non è applicata.
- **Non contiene nessuna riga frana.** Ci sono solo 286 celle per l'alluvione e 9/73/247 righe per l'incendio a +24/48/72 h, dalla corsa del 4/12 alle 14:30.
- La causa è da verificare dopo il deploy di #822 e #823 (§6, A3).

**Allerte (`alert_dispatches`).** La frana non invia allerte dal 27/11, mentre l'alluvione ne invia fino al 4/12. Queste righe sono per cella e per invio, quindi non si confrontano con il carico.

### 2.3 Versioni

| Pacchetto | Lock = container = ultima release |
|---|---|
| limen-core | 0.16.0 |
| limen-agents | 0.6.5 |
| limen-ml | 0.1.10 |
| rainfall-thresholds | 0.7.0 |
| dpc-radar | 0.9.0 |
| fwi-chain | 2.1.0 |
| effis-client | 0.5.0 |
| firms-client | 0.13.0 |
| copernicus-ems | 0.14.0 |
| glofas-ewds | 0.6.0 |
| egms-client | 0.13.0 |
| ispra-idrogeo | 0.17.0 |

- Le librerie sono allineate ovunque.
- L'**immagine dell'app** in esercizio è `sha-4b4d26b` (4/12, ore 11:09), 14 commit dietro `main`.
- Versioni dei motori in YAML: `limen-deterministic-v1.1`, `flood-v1.4.0`, `wildfire-v1.1.1`.

### 2.4 Statici (`cell_static_factors`, 312.550 celle)

- **Pieni:** pendenza, uso del suolo e S.
- **`flood_hazard_class`:** 42 %. Nel restante 58 % la cella cade su `susceptibility.unmapped`.
- **`pai_class_norm`:** 56 %.
- **`crop_burning_share`:** 19,5 %.
- **Mai alimentate:** `twi`, `dist_faults_m`, `water_wetness_temp` (0 righe). `extras` è `{}` ovunque.

### 2.5 ML

| Oggetto | Stato |
|---|---|
| `training_samples` | Solo frana: 37.476 campioni (6.246 ITALICA positivi, 31.230 di fondo), 224 blocchi spaziali, dal 2000 al 2021. Nessun campione per alluvione e incendio |
| `model_runs` | 0 righe da sempre. L'esercizio gira con `SCORING__MODE=champion_only`, quindi shadow e drift non partono, e il nightly è comunque fermo |
| MLflow | Tracking su `postgresql://…/mlflow`, che ha 0 tabelle. Artifact root `/var/lib/limen/mlruns`, vuota come `$DATA_ROOT/mlruns`. Nessun modello registrato |
| Parità train/serve | Parziale. Il feature store non usa `assemble_bundles` (`ml/feature_store.py:417-466`, nonostante la docstring a `:7`). La pioggia di training viene da CERRA, che si ferma al 2021. In servizio `rain_72h` è un minorante su 48 h (`core/scoring/ml_engine.py:390-392`), e i valori mancanti sono 0.0 in servizio ma NaN in training |
| Negativi | Celle e date pseudo-casuali, non accoppiate per stagione né per meteo (`ml/feature_store.py:700-704`) |
| Cancello di promozione | `gate_backtest` chiede un FAR per cella ≤ 0,30 (`ml/promozione.py:90-101`, `settings.py:750-754`). `landslide.yaml:480-488` documenta che un oracolo resta al 95–99 %. Il cancello è anche per cella, non sul metro della #345 |
| Storico | AUC-PR frana 0,597 ± 0,042 (luglio). Shadow del 20/7: correlazione 0,336, accordo di classe 43 %, esito «non promuovere». Incendio RF: AUC-PR 0,367. Nessuno dei tre è riproducibile oggi |

---

## 3. Registro degli esperimenti

**Esiti.**
- **R**: riuscito o adottato.
- **N**: negativo, cioè misurato peggiore o NO-GO.
- **I**: incompleto, nessun numero conclusivo.
- **—**: non eseguito.

I numeri sono riportati come si leggono nelle issue e PR citate.

### 3.1 Frana

| Rif. | Ipotesi | Numeri | Esito |
|---|---|---|---|
| #122 | Prima misura del V1 | Liguria 11/2019: hit 7,6 %, FAR 95,6 %. Un oracolo per nodo resta a FAR 95–98 % | N (cancello riscritto) |
| #243 | Riadattare α di Caine su ERA5 | AUC 0,85 contro 0,69, ma discriminazione in verifica 1,00 | N |
| #243 | Antecedenti per nodo | 147 contro 153 comuni su 313 al 10 % | N |
| #243 | Radar SRI al posto di ERA5 | 27 contro 26 frane su 372 al 5 % | N |
| #293, #282, #507 | Umidità del suolo: nodo, EDO SMI, SWI | AUC accoppiata 0,36–0,51. SWI: 0,715 → 0,715 | N |
| #287, #441 | Componente sismica, soglia abbassata dopo i terremoti | 0/39 colte. Celle-ora +91 % per 1 comune in più | N |
| #380, #497, #669 | EGMS, litologia più fine, IFFI pesato per affidabilità | AUC 0,45–0,54; 0,588 contro 0,628; 0,717 → 0,696 | N |
| #675, #668 | Evento più forte contro l'ultimo; precisione del catalogo | 63 = 63; P1 al 10,9 % contro tutte al 10,8 % | N (non è la causa) |
| #352 / PR #355 | Metrica per comune | V1 Caine: 49 % (153/313) al 10 % | R (strumento) |
| #676 / PR #710 | Innesco relativo (cumulata 24 h / q0,999 del nodo) | In verifica, al 5 % di carico: 71,2 % contro Caine 13,8 % | R |
| #656 / #717 | v1.1: relativa + cancello 0,6, tetto 0,34 | **74 % (232/312) al 9,7 %**. Calibrazione 78,3 / 11,7. Verifica 70,2 / 7,7 | R (in esercizio dal 26–27/11) |
| #712 | Cancello 0,5 | 83,0 % al 13,1 % | Decisione all'11/12 |
| PR #733 | Cancello anche a 48 e 72 h | 80,8 % al 17,3 % | N |
| PR #734 | Radar SRI con v1.1 | A parità di carico ne coglie meno di ERA5 (Liguria 15 contro 20) | N |
| #677 / PR #702 | Curva dei pluviometri sul radar | Rapporto radar/pluviometro 0,68; 33,6 % al 2 % | N |
| #670 / PR #722 | PAI v5.0 (2024) | Identico: 74 %, 9,7 % | R (neutro) |
| PR #726 | Mancati con la causa | 61/62 «cancello chiuso». 80/312 mancati con v1.1 | R (diagnosi) |
| #360 | DPC «Merging» nel sweep | 4 frane in 2 regioni; collegato ma spento | I |
| #506 / PR #594 | Soglie regionali (rainfall-thresholds#35) | Backtest lanciati, nessun risultato pubblicato | I |
| #712 | Pesi litologici da frequency ratio IFFI | AUC 0,53 → 0,63; backtest senza risultato | I |
| #505 / PR #597, #708 | Pluviometri Trentino e Lombardia | Trentino: 12/53 contro 15/53, dentro il rumore. Lombardia: nessun risultato | I |
| #815 / #824 | S per frequency ratio senza IFFI | Daunia: FR 0,676 contro S 0,762, Δ −0,086 [−0,155; −0,039] | N; HRL bloccato (EEA 503) |

**Backtest archiviati** (12 finestre, 585 eventi in 312 comuni, verità IR+NR):

| Variante | Comuni colti a 72 h (≥ Moderato) | Carico | Colti al 10 % (taglio per regione) |
|---|---|---|---|
| `caine-moderato` (v1) | 98,7 % | 77,2 % | 51,3 % |
| `pai2024` (v1.1) | 74,4 % | 9,7 % | **88,1 %** (in campione) |
| `relativa-cancello-0.5` | 83,0 % | 13,1 % | 84,0 % |

- `pai2024` dà gli stessi numeri di `relativa-cancello-0.6`.
- Regioni deboli per v1.1 al 10 %: Umbria 38,5 %, Liguria 52,6 %, Sicilia 68,4 %.

**Report del Trentino: non è un'anomalia** (chiarito il 5/12, A4). In `backtest_it-trentino-alto-adige_*_franeitalia-*` la metrica per cella riporta **0 celle-ora in allerta**, mentre quella per comune dà circa il 95 % di comuni-giorno ≥ Moderato. Sono giuste tutte e due, perché usano soglie diverse:
- le celle-ora contano da `LIMEN_BACKTEST_HIGH_LEVEL` in su, che di default è **High** (`cli/backtest.py:1341`);
- i comuni contano da **Moderato** in su.

Con la v1 senza cancello, a gennaio il Trentino sta a Moderato per la sola S e non arriva mai a High. Da #840 il report scrive il livello delle celle nella riga «Configurazione».

### 3.2 Alluvione

| Rif. | Ipotesi | Numeri | Esito |
|---|---|---|---|
| PR #605, #610 | Riferimento `issued` | ER: 77 %, base 7 %, FAR 78 %. Lombardia: 80 %, base 8 %, FAR 43 %. Ramo fluviale: 0 allerte | R (report) |
| #643 / PR #649 | Rarità della pioggia osservata (`flood-v1.4.0`) | Tempo di ritorno ≥ 2 anni sul 44 % degli eventi contro il 2 % di fondo. Effetto sulla #345 non misurato | R; I sull'impatto |
| #501 / PR #599 | Idrometri Arpae in `max` | 90 % di richiamo, ma rapporto sulla base da 10,3 a 3,2 | N |
| #420 | HRL WaterWetness | Lombardia: FAR da 43 % a 52 % | N (spento) |
| #469 | Regola d'area per la classe PAI | Perde la Sardegna (da 87 a 32) | N |
| #469 / #474 | Quota sul fondo (`cut_m` 52) | Falsi cella-giorno −22,5 % | I (manca la verità in Calabria) |
| #522 | Tempi di ritorno GloFAS nel punteggio | AUC 0,952 contro 0,953 | N (R come etichetta) |
| #233 | Filtro per area drenata | Nessun beneficio | N |
| #643 | Correzione del bias, nowcast, regola `outlier` | Perde Melito; 1 falso allarme; toglie temporali veri | N / I |
| #807 / #808 | Skill di GloFAS per lead time | Licenza del reforecast EWDS e timeout | — (bloccato) |
| #475 | Verità per le alluvioni lampo urbane | 9 eventi, tutti `non_verificabile`; obiettivo 30 a metà dicembre | I |
| #713 | Somma DEL/MONIT/GRA su EMS | `ST_Union` ha fatto crollare il Postgres di produzione; da rifare su una copia | I |

### 3.3 Incendio

| Rif. | Ipotesi | Numeri | Esito |
|---|---|---|---|
| #280–#291 | FWI contro Copernicus; osservazione alle 11 UTC | r 0,75. 11 UTC: rapporto da 2,85 a 3,16, carico −18 % | R |
| #295 / PR #462 | Pesi del combustibile CORINE | Sicilia, «Molto alto» da 8,0 % a 11,4 % | R |
| #476 / PR #650 | Cancello 0,3 | Italia 82/88/86 % su base 25/25/31 % | R (`wildfire-v1.1.1`) |
| #476 / PR #651, #732 | Tetto FWI per nodo 95/35 | Nord: falsi ×1,94 | N |
| #281, #283, #419, PR #729 | CDI, EFFIS Fuel Map, HRL, quota di bruciatura agricola | Rapporto 1,91 → 1,81; AUC 0,526; +0,02; AUC 0,389 | N |
| PR #731 | Mancati al Nord con la causa | 323/815 colti. Dei 492 mancati, 303 per il meteo (FWI ≤ 11,5) e 177 per il terreno | R (diagnosi) |
| #810 / PR #821 | Maschera dei vulcani per FIRMS | 1.574 → 0 rilevamenti di tipo 0 entro 8 km | R |
| PR #606 | Catasti regionali come verità | Sardegna: < 10 ha 49 %, ≥ 10 ha 77 % | R |
| #714, #485 | Fenologia, fulmini, innesco antropico; nuovo ML dopo v1.1 | — | — |

### 3.4 Trasversale

| Rif. | Voce | Esito |
|---|---|---|
| #483 / PR #534 | Il cancello di promozione legge hit, FAR e lead dal backtest | R come codice, mai esercitato |
| #486, #482 | Dataset ML, MLflow, shadow; feature store per l'alluvione | I. Al 05/12 sono ancora vuoti (§2.5) |
| #481 / PR #575 | Report con provenienza | R. Restano 37 report senza `LIMEN_IMAGE_TAG`, 4 con comando `-c`, e `misura_innesco_122.csv` citato ma non archiviato |
| #509 / PR #562 | Import degli eventi di un ente | I. Il formato c'è, ma non è stato caricato nessun ente reale |
| #347 | Raccolta eventi dalla cronaca | R, ma fragile: è ferma dal 27/11 |
| #500 | Frane dopo il 2021 (FraneItalia, RER2023, Marche-Umbria) | R come caricamento; RER2023 non è usato |
| #825–#834 | I workstream «Limen 90» | — (solo i corpi delle issue) |

---

## 4. Il metro: backtest ed esercizio non coincidono

| Aspetto | `limen backtest` (frana) | `limen verifiche-report` |
|---|---|---|
| Pioggia | Rianalisi ora per ora (ERA5): è un **nowcast con pioggia perfetta**, un maggiorante | Le corse previsionali davvero emesse (+24, +48, +72 h) |
| Serie | Una serie oraria | Il carico lordo è l'unione di fino a circa 12 corse per giorno bersaglio. Il «+24 h» si avvicina al backtest ma non coincide |
| Giorno | Civile, Europe/Rome (`cli/backtest.py:574`) | UTC (`data/repos/carico.sql:44`). `classi_previste.sql:26` invece usa Europe/Rome |
| «Colto» | Qualunque ora ≥ Moderato nelle 72 h prima, senza sottrarre lo sfondo e senza anticipo minimo | Corsa con bersaglio entro ±12 h (24 h per T3), classe strettamente sopra lo sfondo dei 10–4 giorni prima, anticipo ≥ 6 h |
| Denominatore | I comuni dell'AOI, nella finestra | Tutti i comuni d'Italia × i giorni con una corsa riuscita |
| Non misurato | Nessun filtro | Filtrato solo con #822, che non è ancora in esercizio |
| Finestre | 12 mesi umidi scelti per gli eventi | Tutti i giorni |

**Due difetti del metro in esercizio.**
1. **Pericolo fallito contato come valutato.** `job_runs` ha una riga per corsa, non per pericolo. Un pericolo che fallisce dentro una corsa riuscita conta lo stesso come valutato (`carico.sql:66-68`), e questo abbassa il carico.
2. **Esito congelato.** `esito` viene scritto una volta e non si ricalcola, mentre `anticipo_sopra_fondo` si ricalcola dalla `misura` (`verifiche_eventi_repo.py:152-157,188`). Se cambia la regola in limen-core, le due colonne divergono.

**Conseguenza.** Il 9,7 % del backtest e il 39,6 % dell'esercizio (+24 h, v1.1) misurano cose diverse. Lo scarto è la somma di:
- pioggia prevista contro pioggia osservata;
- mesi umidi contro tutti i giorni;
- denominatore AOI contro denominatore Italia;
- giorni con il worker fermo.

Finché non c'è un **replay point-in-time delle previsioni emesse** non si può attribuirlo a nessuna di queste voci. È la P0 «protocollo comune» dell'epica (#826).

---

## 5. Blocchi

| Blocco | Cosa ferma |
|---|---|
| Licenza del reforecast EWDS (`cems-glofas-reforecast`) e timeout della coda | #807, e quindi #808 (skill di GloFAS) |
| EEA ImageServer 503 | HRL per #815 e #824 |
| Token CLMS 403 (egms-client#55) | EGMS as-of (limen-core#42) |
| Lettera MASE (#495) pronta ma non inviata | Litologia 1:50k |
| Nessuna risposta del DPC (19/11); archivio SRI locale solo dalla fine del 2017 | Radar sulle 12 finestre: copre solo Sardegna 2018 e Liguria 2019 |
| Pluviometri regionali senza licenza aperta (Calabria, Campania, Liguria, Emilia-Romagna) | Pioggia osservata al posto di ERA5 |
| Nessuna attivazione EMS in Calabria | `cut_m` (#469/#474) |
| Il DB di produzione non regge geometrie pesanti (27/11) | Correzioni EMS solo su una copia |
| Torch su Mac x86 (#487) | Sottomodello di pioggia deep |

---

## 6. Priorità

L'ordine segue l'epica. Si misura prima di modificare, e ogni voce va nella sua issue esistente, senza aprirne di nuove.

### A — Rendere il metro leggibile (prima dell'11/12)

1. **Rimettere in esercizio un worker continuo e l'immagine di `main`** (#618).
   - Applicare 105 e 106 con `limen migrate` prima del nuovo tag, fuori dalle corse delle 02, 08, 14 e 20.
   - **Fatto il 5/12:** migrazione 106 applicata, deploy `sha-1afd54e` e raccolta rilanciata a mano su 7 giorni (6 eventi nuovi, 5 non verificabili).
   - **Causa dei job fermi, trovata il 5/12:** l'host (un Mac) va in sospensione: a batteria, «Maintenance Sleep» secondo `pmset -g log`. I cron a orario fisso (02:00, 06:10, 21:00) cadono nelle pause, e i giorni con zero righe sono pause più lunghe. Serve un host che non dorme: `pmset -c sleep 0` con l'alimentatore, oppure il server dedicato (#618).
   - Senza questo la finestra «dal 4/12» della #712 resta vuota e la scelta della soglia frane non ha dati.
2. **Rilanciare la raccolta eventi sui giorni persi**, dal 27/11 a oggi (#825). Lo si è già fatto una volta per 7 giorni, e sono arrivati 11 eventi.
3. **Capire perché `latest_forecast` non ha righe frana.** Va verificato dopo il deploy di #822 e #823. Se la previsione frane per cella non viene scritta, il metro previsionale della frana poggia solo su `risk_assessments`.
4. ~~Chiarire l'anomalia dei report del Trentino~~ **Fatto il 5/12:** non è un'anomalia, le due metriche usano soglie diverse (High per le celle, Moderato per i comuni; §3.1). Il report ora lo dice.
5. ~~Allineare il giorno a Europe/Rome in `carico.sql` e contare la riuscita per pericolo~~ **Fatto il 5/12** (PR #839, in esercizio da `sha-b0dea5e`). Sullo storico i numeri non cambiano: lo scarto fra backtest ed esercizio non viene da qui.

### B — Verità (#825)

6. Caricare almeno un ente reale con `importa-eventi` (#509) e aggiungere una colonna di provenienza (stampa o ente, raccolta o fact-check).
7. **Deduplicare per episodio** nello spazio e nel tempo, e riportare intervalli a cluster.
8. **Retro-verità sui cataloghi già caricati:**
   - FraneItalia 2022–24 e RER2023 per le frane;
   - EMS per le alluvioni;
   - EFFIS e i catasti per gli incendi.
   Danno il denominatore che la stampa non darà prima di mesi. Si usano nel replay del punto 9, non in `verifiche-report`, che ha bisogno di previsioni storiche emesse.

### C — Protocollo comune (#826)

9. **Replay point-in-time delle previsioni emesse.**
   - Per la frana: backtest con la pioggia prevista archiviata, dove c'è, accanto a ERA5.
   - Il «+24 h» è la prima riga da confrontare.
   - Va riusato `limen_core.backtest` (limen-core#23), senza duplicare la pipeline.
10. **Carico misurato anche su periodi non di evento**, per esempio un mese secco per regione. Va riportato con PR-AUC, lead time per fascia (0–2 / 2–12 / 12–24 / 24–48 / 48–72 h) e intervalli a blocchi.
11. **Alluvione:** rimisurare ER e Lombardia a `flood-v1.4.0` e calcolare la metrica per comune-giorno. Oggi è solo per cella.
12. **Incendio:** aggiungere a `backtest-wildfire` il carico per comune-giorno, perché ora riporta solo il carico per cella.

### D — Esperimenti (dopo il congelamento della baseline)

13. **Frana (#712, #643)**, nell'ordine:
    - pubblicare i backtest già lanciati delle soglie regionali (#506) e dei pesi litologici FR;
    - un oracolo di pioggia perfetta sui mancati, per sapere quanto è recuperabile;
    - poi ensemble ed EFI/SOT.
    Non ripetere EDO, SWI, antecedenti e radar senza un'ipotesi nuova (§3.1).
14. **Alluvione (#713):** prima #807 e poi #808. Va misurato l'effetto della rarità della pioggia (`flood-v1.4.0`) sulla #345.
15. **Incendio (#714):** al Nord i mancati sono per il 62 % meteo. Fenologia e umidità del combustibile vengono prima dei nuovi pesi del terreno.

### E — ML (#833, poi P2)

16. **Ricostruire il ML da zero in modo riproducibile:**
    - inizializzare MLflow;
    - un dataset per pericolo, con negativi accoppiati per stagione;
    - feature passate da `assemble_bundles`.
17. **Riscrivere il cancello di promozione sul metro della #345**, cioè il richiamo per comune a carico fisso con intervallo appaiato, al posto del FAR per cella ≤ 0,30, irraggiungibile. È un cambio di codice e di settaggi, da fare in una PR propria.

---

## 7. Cosa questo audit non ha fatto

- **Non ha letto le issue delle librerie** (egms-client#55, limen-core#23/#42, fwi-chain#15/#16, dpc-radar#57, copernicus-ems#32). Lo stato riportato viene dalle issue di Limen.
- **Non ha rilanciato nessun backtest.** I numeri del §3 sono quelli archiviati.
- **Non ha mappato `verifiche_eventi.comuni`**, che è un elenco di nomi, ai codici ISTAT. La copertura per comune resta da fare.
- **Ha lasciato un file e un'esecuzione di `migrate` in `limen-api`.** `limen verifiche-report` ha scritto `/var/lib/limen/reports/verifiche_2026-12-05.md` nel volume dei report del container. All'avvio ha anche lanciato `migrate`, che ha risposto `applied: 0`. Nessuna scrittura sul DB.
