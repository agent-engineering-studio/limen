# Allagamenti: portata dei fiumi con tre giorni di anticipo invece di sette

27/12/2026. Regole fissate prima in [protocollo_portata_3_giorni.md](protocollo_portata_3_giorni.md).

**Esito: GO secondo il protocollo, con un guadagno concentrato in Sicilia.** Con tre
giorni la portata coglie le stesse celle che con sette, con un tasso di base più
basso di un terzo abbondante. Questo non accende niente: è una decisione a parte.

## Prova: 17 casi, 2016-2023, mai usati

| | Solo pioggia (oggi) | Sette giorni | Tre giorni |
|---|---:|---:|---:|
| Celle allagate colte | 422 su 3.922 (10,8 %) | 791 (20,2 %) | 791 (20,2 %) |
| FAR per giorno-cella | 77,9 % | 72,4 % | 72,9 % |
| Tasso di base | 3,5 % | 12,8 % | 7,9 % |

| Criterio per «Tre» | Esito |
|---|---|
| 1. almeno 5 punti di celle colte in più | sì, +9,4 |
| 2. FAR al più 5 punti in più | sì, −5,0 |
| 3. tasso di base entro il 10 % | sì, 7,9 % |

«Sette» supera di nuovo il limite del tasso di base.

| Attivazione | Regione | Celle | Colte: pioggia | Colte: sette e tre | Base: pioggia / sette / tre | Nodi con portata |
|---|---|---:|---:|---:|---|---:|
| EMSR192 | Piemonte | 401 | 303 | 303 | 13 / 23 / 15 % | 80 su 80 |
| EMSR238 | Toscana | 85 | 0 | 0 | 0 / 0 / 0 % | 6 su 6 |
| EMSR260 | Emilia-Romagna | 216 | 0 | 0 | 0 / 0 / 0 % | 21 su 21 |
| EMSR260 | Lombardia | 14 | 0 | 0 | 0 / 0 / 0 % | 6 su 6 |
| EMSR330 | Sicilia | 376 | 0 | 102 | 0 / 21 / 13 % | 32 su 33 |
| EMSR332 | Friuli-Venezia Giulia | 41 | 0 | 0 | 18 / 26 / 18 % | 29 su 29 |
| EMSR332 | Veneto | 1.135 | 0 | 0 | 4 / 10 / 6 % | 189 su 191 |
| EMSR333 | Sicilia | 170 | 21 | 29 | 2 / 6 / 4 % | 39 su 45 |
| EMSR359 | Emilia-Romagna | 29 | 0 | 0 | 0 / 0 / 0 % | 6 su 6 |
| EMSR468 | Lombardia | 80 | 0 | 0 | 0 / 0 / 0 % | 7 su 7 |
| EMSR468 | Piemonte | 320 | 37 | 37 | 1 / 1 / 1 % | 29 su 29 |
| EMSR486 | Sardegna | 64 | 0 | 0 | 0 / 0 / 0 % | 16 su 17 |
| EMSR487 | Emilia-Romagna | 136 | 0 | 0 | 0 / 0 / 0 % | 6 su 6 |
| EMSR496 | Lazio | 37 | 0 | 0 | 0 / 26 / 13 % | 4 su 4 |
| EMSR548 | Sicilia | 763 | 20 | 279 | 2 / 21 / 13 % | 24 su 30 |
| EMSR634 | Marche | 14 | 0 | 0 | 0 / 0 / 0 % | 9 su 10 |
| EMSR649 | Sicilia | 41 | 41 | 41 | 11 / 49 / 28 % | 4 su 5 |

Pioggia e umidità coprono tutte le ore di tutti i casi.

## Quello che l'esito non dice

- **Il guadagno viene da tre alluvioni, tutte in Sicilia** (102, 8 e 259 celle). Negli
  altri 14 casi la portata non aggiunge una cella.
- **Quattro celle allagate su cinque restano mancate** anche con la portata. In undici
  casi nessuna regola coglie niente, e in otto di questi non c'è neanche un giorno di
  allerta: abbassano la media e aiutano il criterio 3.
- **Sulle otto finestre 2025-2026 il criterio 3 non passerebbe**: il tasso di base con
  tre giorni è 15,9 % (24,6 % con sette, 6,2 % con la pioggia), con le stesse 447
  celle su 569 e il FAR all'88,7 %. Erano già viste, quindi non pesano sull'esito.
- Pioggia e portata sono osservate, non previste: è un massimo.

## Misure senza peso sull'esito

| | Solo pioggia | Sette | Tre |
|---|---:|---:|---:|
| Media semplice dei casi, celle colte | 11,9 % | 15,8 % | 15,8 % |
| Media semplice dei casi, tasso di base | 3,1 % | 10,8 % | 6,6 % |
| Allerta fuori dalle 72 ore prima dell'evento | 2,5 % | 12,0 % | 6,3 % |
| Allerta nell'anno prima, stesse celle | 0,17 % | 0,57 % | 0,37 % |

L'anno va dal 379° giorno prima dell'evento all'inizio della finestra. Lo 0,37 %
vuol dire poco più di un giorno di allerta l'anno per cella.

## L'ora dell'evento conta

Per queste mappe l'unica ora disponibile è quella di attivazione, che a volte arriva
giorni dopo la pioggia. In Veneto e Friuli (tempesta Vaia, fine ottobre 2018) le
allerte c'erano, ma troppo presto per contare. **Dopo** aver visto i risultati ho
rifatto sette casi con la data scritta nel testo ufficiale (EMSR332: 30 ottobre 2018;
EMSR468: 3 ottobre 2020; EMSR496: 25 gennaio 2021; EMSR634: 15 settembre 2022) o, dove
il testo dà solo l'inizio del maltempo, con il giorno del passaggio del satellite
(EMSR359: 13 maggio 2019). È una verifica, non l'esito:

| | Solo pioggia | Sette | Tre |
|---|---:|---:|---:|
| Celle colte | 829 (21,1 %) | 1.298 (33,1 %) | 1.298 (33,1 %) |
| Tasso di base | 3,5 % | 12,7 % | 7,9 % |
| FAR per giorno-cella | 70,1 % | 64,9 % | 65,3 % |

I tre criteri passano anche così, e il guadagno si estende a Veneto (da 368 a 446
celle) e Lazio (da 0 a 22).

## Come è stato calcolato

Motore, soglie (`flood-v1.4.0`), celle e metriche sono quelli di `limen
backtest-flood`. Uno script esterno, non versionato, gli dà le mappe vecchie, la
pioggia ERA5 dell'istanza propria e la portata GloFAS v4 da EWDS, e cambia solo i
giorni del picco. Prima della prova ha ritrovato le celle colte e i tassi di base
delle otto finestre 2025-2026 del rapporto precedente. Database in sola lettura,
niente scritto in produzione.

L'ora del passaggio del satellite viene dai file. Dove manca (EMSR192, EMSR238,
EMSR649) si è usato il giorno dopo l'attivazione: tocca solo il FAR. Per ogni
attivazione tutte le ore di passaggio valgono per tutta l'area osservata, quindi il
FAR è approssimato, allo stesso modo per le tre regole.

Contains modified Copernicus Emergency Management Service information 2026. Contiene
informazioni modificate del Copernicus Climate Change Service (ERA5) 2026.
