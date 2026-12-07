# Limen 90 · Benchmark champion–challenger (#826)

Stato al 5 dicembre 2026. Parte dell'epica #345, sopra il catalogo della #825.
Il benchmark misura e basta: non promuove modelli e non cambia soglie.

## Audit: che cosa c'era

| Pezzo | Dove | Che cosa fa | Che cosa mancava per la #826 |
|---|---|---|---|
| backtest generico | `limen_core.backtest` | soglia sul periodo di addestramento a carico fisso, embargo, fasce di anticipo | **l'app non lo usa** |
| backtest frane | `cli/backtest.py` | cella-ora; comune-giorno al 10 % (`per_comune`, #352); 5 % di celle (`colte_a_carico`) | soglia scelta e misurata **sulla stessa finestra**; nessun intervallo |
| backtest alluvioni | `cli/backtest_flood.py` | cella-giorno, giorni senza passaggio satellitare «non verificabili» | nessun carico fisso, nessun comune-giorno |
| backtest incendi | `cli/backtest_wildfire.py` | cella-giorno, tasso di base nella stagione, carico | nessuna soglia a carico fisso |
| sfidante ML | `LIMEN_BACKTEST_SFIDANTE`, `ml/promozione.py` | stesso tasso di celle-ora della V1, tag MLflow | solo frane; carico relativo alla V1, non al 10 % |
| ombra | `shadow-report` | champion contro sfidante dal vivo, a pari quantile | non è un replay |
| provenienza | `cli/provenienza.py` | commit, versione dei modelli, variabili | nessuna impronta dei dati né della divisione |

In nessun punto dell'app la soglia veniva scelta su un periodo e verificata su
un altro, e nessuna misura aveva un intervallo di confidenza.

## Che cosa aggiunge

Nessun framework parallelo. Il backtest delle frane resta lo stesso, e in più
scrive la sua **serie comune-giorno**:

- con `LIMEN_BACKTEST_SERIE=<etichetta>` ogni AOI salva, per ogni comune, il
  punteggio massimo di ogni giorno italiano;
- il file è deterministico: stessi dati, stessi byte.

Un comando nuovo applica il protocollo a quelle serie:

```bash
# 1. le serie: una finestra in calibrazione e una in prova, per ogni variante
LIMEN_BACKTEST_SERIE=V1 LIMEN_BACKTEST_AOI=it-liguria \
  LIMEN_BACKTEST_START=2019-01-01T00:00Z LIMEN_BACKTEST_END=2019-12-24T23:00Z uv run limen backtest
LIMEN_BACKTEST_SERIE=V1 LIMEN_BACKTEST_AOI=it-liguria \
  LIMEN_BACKTEST_START=2024-01-01T00:00Z LIMEN_BACKTEST_END=2024-12-31T23:00Z uv run limen backtest
# 2. il benchmark (gli altri nomi di motore nelle serie sono gli sfidanti)
LIMEN_BENCHMARK_SERIE='reports/serie_landslide_*.csv.gz' uv run limen benchmark
```

Il protocollo, `config/benchmark.yaml`, è fissato prima di qualunque misura:

1. **Unità:** il comune-giorno, giorno italiano.
   - Un evento del giorno D è colto se il suo comune è in allerta in uno dei
     giorni D-3 … D.
   - Le metriche per cella restano nei report del backtest.
2. **Verità e divisione:** vengono dal catalogo della #825.
   - Gli eventi contati sono quelli degli **episodi di prova**.
   - Gli eventi esclusi servono soltanto a non chiamare falso allarme
     un'allerta che li ha visti arrivare.
3. **Soglia:** si sceglie sui **soli giorni di calibrazione**, con
   `strict_cutoff` di limen-core 0.17: accende al più `floor(0,10 × n)`
   comuni-giorno con un punteggio (#893). Fino al 6/12/2026 era
   `cutoff_at_most`, che arrotonda il budget e poteva accenderne uno in più;
   nessun benchmark era ancora finito. Dalla #894 le serie del backtest
   scrivono vuoti i comuni-giorno senza celle misurate; quelle di prima
   (`V1-era5`) li contano col punteggio del terreno, e il laboratorio rifà le
   corse con l'etichetta `V1-era5-misurato`.
   - Si applica invariata ai giorni di prova.
   - Se le serie non hanno giorni di calibrazione la soglia **non si calcola**
     e il report lo scrive: sceglierla in prova sarebbe leakage.
4. **Metriche in prova:**
   - recall con anticipo dimostrato (allerta in D-3 … D-1), letta contro
     l'obiettivo; la recall con il giorno D è il limite alto, con il numero dei
     colti solo il giorno stesso. L'evento ha il giorno e non l'ora
     (limen-core#63), e un'allerta del giorno D può essere arrivata dopo
     (deciso il 7/12/2026, prima di qualunque benchmark finito). Il
     denominatore sono gli eventi con un giorno misurato in D-3 … D-1, e la
     non-regressione dello sfidante si legge con la stessa regola;
   - recall, carico, falsi allarmi, precisione, PR-AUC;
   - colti con 0, 1, 2 o 3 giorni di anticipo;
   - divisione per regione e per stagione.
   - Le stesse metriche anche alla soglia pubblica, il «Moderato» dello YAML.
5. **Intervalli:** bootstrap a cluster per **episodio**, con 2000 repliche e
   seme 345, quindi riproducibili.
   - Il confronto fra due motori è **appaiato**: gli stessi ricampionamenti
     sugli eventi verificabili per entrambi.
6. **Non regressione:** dichiarata prima del test. Uno sfidante non
   regredisce se:
   - il limite basso della differenza di recall è ≥ −2 punti;
   - il suo carico in prova è ≤ 10 %.
6b. **Gate dello sfidante (#873, fissato il 7/12/2026 prima di qualunque
   benchmark finito).** È GO solo se passano tutti i controlli; un
   controllo non misurabile dà INDETERMINATE, mai GO. I controlli:
   - la soglia viene dai soli giorni di calibrazione;
   - in prova lo sfidante accende al più il 10 % dei comuni-giorno;
   - il campione ha almeno 30 eventi con anticipo giudicabile per entrambi i
     motori, da almeno 10 episodi (sotto la soglia l'esito è INDETERMINATE:
     si aspettano altri eventi);
   - non regredisce, con il margine del punto 6;
   - la differenza appaiata stimata è di almeno +2 punti;
   - in ogni regione con almeno 10 eventi per entrambi, lo sfidante non perde
     più di 10 punti di recall con anticipo dimostrato.

   Con #880 è questo gate a decidere se un parametro si applica.
7. **Non misurato:**
   - un comune-giorno senza punteggio esce dal carico;
   - un evento senza alcun giorno misurato nella finestra è «non
     verificabile», né colto né mancato.
8. **Manifest:** contiene
   - lo SHA-256 di ogni serie, del protocollo e dello YAML del pericolo;
   - l'impronta del catalogo della #825;
   - i giorni di calibrazione e di prova;
   - commit e versioni.

   Escono il report `.md` con la provenienza e il `.metriche.json` che il
   laboratorio (#834) legge.

Test (`tests/unit/test_benchmark.py`, 18). Controllano che:

- cambiare i punteggi di prova non sposta la soglia;
- senza calibrazione non c'è soglia;
- colto, mancato e non verificabile sono contati come detto sopra;
- il non misurato esce dal carico;
- un evento escluso non trasforma un'allerta in falso allarme;
- PR-AUC è corretta;
- il bootstrap è deterministico e il confronto appaiato è nullo per un motore
  contro se stesso;
- le serie si rileggono byte per byte, nel giorno italiano;
- serie in conflitto fermano il comando;
- i periodi sono quelli del catalogo;
- carico, obiettivo e finestra coincidono con `calibration.backtest.comuni`
  di `landslide.yaml`;
- i giorni tagliati restano fuori, e un evento d'inizio prova vede le allerte
  dei giorni di calibrazione prima di lui.

## Limiti dichiarati

- **Pioggia oracolo.** Il backtest usa la pioggia osservata (ERA5), non quella
  prevista. Con le serie della pioggia emessa (C9, #851) si cambia solo
  l'ingresso: il protocollo resta lo stesso. Il manifest dice quali serie sono
  state usate.
- **Anticipo in giorni.** La #826 chiede le fasce 6, 12, 24, 48 e 72 h. Una
  serie giornaliera dà 0, 1, 2 e 3 giorni; le fasce sotto il giorno
  richiedono la serie oraria per comune, che pesa circa 24 volte di più.
- **Il giorno D conta.** Un'allerta nel giorno dell'evento ma dopo la sua ora
  conta come colto, e la finestra D-3 … D arriva fino a 96 h prima. Per questo
  il report dà accanto la recall con **almeno un giorno d'anticipo**, che
  non ha questo vantaggio.
- **Giorni tagliati.** Il primo e l'ultimo giorno italiano di una finestra
  allineata alla mezzanotte UTC sono parziali: restano fuori dalla serie.
- **Eventi fuori dalle serie.** Gli eventi di prova nei comuni o nei giorni
  che i backtest non hanno coperto non sono né colti né mancati: il report li
  conta a parte.
- **Solo frane.** Le serie le scrive per ora solo il backtest delle frane.
  - Per gli incendi (GO con riserva nella #825) il passo successivo è lo
    stesso `LIMEN_BACKTEST_SERIE` in `backtest-wildfire`.
  - Le alluvioni restano NO-GO: con 11 episodi in prova nessun confronto è
    possibile.

## Misure

**Nessuna eseguita.** Due corse C9 occupano le due corse parallele che questo
host regge. Le misure sono nel programma del laboratorio
(`config/lab_programma.yaml`):

- la #826 corre i backtest di Liguria, Lombardia e Piemonte sul 2019
  (calibrazione) e sul 2024 (prova), tutti con la pioggia ERA5
  (`LIMEN_BACKTEST_RAIN_MODEL=era5`, serie `V1-era5`);
- `limen benchmark` corre per ultimo, con la priorità più bassa.

Perché ERA5: l'archivio Open-Meteo interno serve `ecmwf_ifs025`, il modello di
default, solo dal 2023. Sul 2019 ogni ora è nulla e il backtest si ferma
(`backtest.rainfall.empty`, 6 dicembre 2026). Una soglia scelta su una pioggia
e applicata a un'altra non misurerebbe il motore, quindi le serie 2024 della
#712, su `ecmwf_ifs025`, restano fuori dal benchmark.

Qui non si riporta nessun numero che non sia stato misurato.

## Proposta di decisione (la decide una persona)

**GO sul protocollo, decisione sui risultati rimandata.**

- Il protocollo legge la baseline esistente con lo stesso criterio: alla
  soglia pubblica è il «colto se il comune è ≥ Moderato nella finestra» di
  `per_comune`. Cambia solo la grana: giorni D-3 … D invece delle 72 h orarie,
  quindi può contare qualche colto in più.
  Rileva il leakage per costruzione, con il test della soglia. Permette un
  confronto appaiato.
- Il GO sui risultati arriva quando le prime serie avranno mostrato che la V1
  contro se stessa dà differenza zero, e che i numeri alla soglia pubblica
  stanno vicino a quelli di `per_comune` per le stesse finestre, con la
  differenza spiegata dalla grana.
