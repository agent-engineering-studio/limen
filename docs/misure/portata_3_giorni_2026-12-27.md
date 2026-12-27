# Allagamenti: portata dei fiumi con tre giorni di anticipo invece di sette

27/12/2026. Regole fissate prima in [protocollo_portata_3_giorni.md](protocollo_portata_3_giorni.md).

**Esito: GO secondo il protocollo, ma fragile.** Senza una sola alluvione (Sicilia,
ottobre 2021) sarebbe NO-GO, e con date dell'evento più vicine alla pioggia il
guadagno scende da 9,4 a 5-6,5 punti, appena sopra il minimo. Non basta per accendere
la portata: è una decisione a parte.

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

- **Dipende da un'alluvione.** Togliendo un caso alla volta il GO resta sempre, tranne
  senza EMSR548 (Sicilia 2021): il guadagno scende a 3,5 punti e il criterio 1 fallisce.
  Da lì vengono 259 delle 369 celle in più; le altre da EMSR330 (102) e EMSR333 (8),
  sempre in Sicilia. Negli altri 14 casi la portata non aggiunge una cella.
- **Le 102 celle di EMSR330 non sono un vero anticipo.** Le coglie solo l'allerta del
  16 ottobre, tre giorni prima: è la coda di una piena precedente, già in calo quando
  arrivò l'alluvione. La metrica le conta; senza, il guadagno sarebbe di 6,8 punti.
- **Dove la portata aiuta, il tasso di base supera il limite**: 12,0 % nei tre casi con
  guadagno. In otto casi le celle allagate non hanno neanche un giorno di allerta, con
  o senza portata; senza quegli otto il tasso di base sarebbe 9,5 %.
- **Quattro celle allagate su cinque restano mancate** anche con la portata. In undici
  casi nessuna regola coglie niente.
- **Sulle otto finestre 2025-2026 sarebbe NO-GO**: il FAR sale di 6,5 punti (da 82,2 a
  88,7 %) e il tasso di base è 15,9 % (24,6 % con sette, 6,2 % con la pioggia), con le
  stesse 447 celle su 569 colte da «Sette». Erano già viste, quindi non pesano.
- Pioggia e portata sono ricostruite a posteriori, non previste: è un massimo. La
  portata GloFAS è un modello alimentato da ERA5, non una misura.

## Misure senza peso sull'esito

| | Solo pioggia | Sette | Tre |
|---|---:|---:|---:|
| Media semplice dei casi, celle colte | 11,9 % | 15,8 % | 15,8 % |
| Media semplice dei casi, tasso di base | 3,1 % | 10,8 % | 6,6 % |
| Allerta fuori dalle 72 ore prima dell'evento | 2,5 % | 12,0 % | 6,3 % |
| Allerta nell'anno prima, stesse celle | 0,17 % | 0,57 % | 0,37 % |

L'anno va dal 379° giorno prima dell'evento all'inizio della finestra; la piena
ordinaria usa due anni che lo comprendono, quindi il carico può essere sottostimato. Lo 0,37 %
vuol dire poco più di un giorno di allerta l'anno per cella.

## L'ora dell'evento conta molto

Per queste mappe l'unica ora disponibile è quella di attivazione, che a volte arriva
giorni dopo la pioggia: le allerte giuste risultano allora troppo presto per contare.
**Dopo** aver visto i risultati ho rifatto i casi in cui il testo ufficiale o il
passaggio del satellite indicano un momento precedente. È una verifica, non l'esito.

| Attivazione | Data usata nella verifica (UTC) | Da dove |
|---|---|---|
| EMSR260, Emilia-Romagna | 2017-12-12 07:58 | satellite |
| EMSR332 | 2018-10-30 12:00 | testo, fine del maltempo |
| EMSR333 | 2018-11-03 17:00 | satellite |
| EMSR359 | 2019-05-13 12:00 | satellite |
| EMSR468 | 2020-10-03 12:00 | testo |
| EMSR486 | 2020-11-27 12:00 | testo |
| EMSR496 | 2021-01-25 12:00 | testo, fine della pioggia |
| EMSR548 | 2021-10-24, 00:00 o 12:00 | testo, tarda sera del 23 |
| EMSR634 | 2022-09-15 18:00 | testo |

| Celle colte su 3.922 | Solo pioggia | Sette | Tre | «Tre» meno pioggia |
|---|---:|---:|---:|---:|
| Regola del protocollo | 422 | 791 | 791 | +9,4 punti |
| Date riviste, EMSR548 alle 12:00 | 1.062 | 1.343 | 1.315 | +6,5 punti |
| Date riviste, EMSR548 alle 00:00 | 830 | 1.306 | 1.040 | +5,4 punti |

- I tre criteri passano ancora, di poco sul primo: il FAR sale di circa 2 punti e il
  tasso di base di «Tre» è 6,8 %.
- In EMSR548 la pioggia da sola coglie 235 celle con le 12:00, non 20: gran parte del
  guadagno dell'esito ufficiale nasce dall'ora di attivazione.
- «Tre» non equivale sempre a «Sette»: con EMSR548 alle 00:00 perde 266 celle che
  «Sette» coglie.
- Con queste date il guadagno arriva anche dal Veneto (da 368 a 446 celle) e dal Lazio
  (da 0 a 22, ma lì l'acqua venne dallo svuotamento di una diga, che Limen non modella).

## Come è stato calcolato

Motore, soglie (`flood-v1.4.0`), celle e metriche sono quelli di `limen
backtest-flood`. Uno script esterno, non versionato, gli dà le mappe vecchie, la
pioggia ERA5 dell'istanza propria e la portata GloFAS v4 da EWDS, e cambia solo i
giorni del picco. Prima della prova ha ritrovato le celle colte e i tassi di base
delle otto finestre 2025-2026 del rapporto precedente. Database in sola lettura,
niente scritto in produzione.

Coppie escluse perché sotto le 10 celle allagate: EMSR488 Lazio (7), EMSR468 Liguria
(5), EMSR332 Trentino-Alto Adige (2), EMSR192 Lombardia (0).

L'ora del passaggio del satellite viene dai file. Dove manca (EMSR192, EMSR238,
EMSR649) si è usato il giorno dopo l'attivazione: tocca solo il FAR. Per ogni
attivazione tutte le ore di passaggio valgono per tutta l'area osservata, quindi il
FAR è approssimato, allo stesso modo per le tre regole.

Contains modified Copernicus Emergency Management Service information 2026. Contiene
informazioni modificate del Copernicus Climate Change Service (ERA5) 2026.
