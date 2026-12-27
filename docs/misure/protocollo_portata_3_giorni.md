# Allagamenti: portata dei fiumi con tre giorni di anticipo invece di sette (protocollo)

Scritto il 27/12/2026, **prima** di calcolare qualunque punteggio su questi casi.
Non cambia il motore, una soglia o la produzione.

## Perché

La prova con i [sette giorni](portate_ewds_2026-12-27.md) è finita NO-GO: coglie più
celle allagate, ma tiene in allerta le stesse celle un giorno su quattro. L'ipotesi:
il picco dei sette giorni seguenti accende l'allerta troppo presto. La pioggia
guarda già tre giorni avanti.

## Che cosa si confronta

| Regola | Portata |
|---|---|
| Pioggia | nessuna (com'è oggi) |
| Sette | picco dei 7 giorni a partire da quello giudicato |
| Tre | picco dei 3 giorni a partire da quello giudicato |

Tutto il resto è uguale: `flood.yaml` com'è, livello Alto, replica `observed`,
pioggia e suolo ERA5 dall'istanza propria, portata e piena ordinaria (due anni
prima della finestra) da EWDS. Una sola variante, nessuna taratura.

## I casi

Le dodici attivazioni che Limen possiede sono già state usate. Qui si usano quelle
italiane più vecchie, dal sito pubblico di Copernicus EMS (novembre 2016 - febbraio
2023), con almeno una mappa di delineazione. Regole decise guardando solo le mappe:

- acqua: poligoni di alluvione; osservato: tutta l'area di interesse del prodotto;
- fuori le inondazioni del mare, che Limen non modella: EMSR409 (Venezia) e EMSR642
  (mareggiata, attivata come tempesta);
- fuori le coppie attivazione-regione con meno di 10 celle allagate;
- istante dell'evento: quello di attivazione, l'unico che la fonte dà con l'ora.
  Eccezione EMSR330, attivata una settimana dopo: il testo ufficiale dice sera del
  18 ottobre 2018, quindi la mezzanotte seguente;
- finestra: 14 giorni prima e 3 dopo, come nel comando.

| Attivazione | Regione | Evento (UTC) | Celle allagate |
|---|---|---|---:|
| EMSR192 | Piemonte | 2016-11-24 20:04 | 401 |
| EMSR238 | Toscana | 2017-09-10 18:33 | 85 |
| EMSR260 | Emilia-Romagna | 2017-12-12 14:57 | 216 |
| EMSR260 | Lombardia | 2017-12-12 14:57 | 14 |
| EMSR330 | Sicilia | 2018-10-19 00:00 | 376 |
| EMSR332 | Veneto | 2018-11-01 21:08 | 1.135 |
| EMSR332 | Friuli-Venezia Giulia | 2018-11-01 21:08 | 41 |
| EMSR333 | Sicilia | 2018-11-04 19:52 | 170 |
| EMSR359 | Emilia-Romagna | 2019-05-15 11:22 | 29 |
| EMSR468 | Piemonte | 2020-10-04 16:18 | 320 |
| EMSR468 | Lombardia | 2020-10-04 16:18 | 80 |
| EMSR486 | Sardegna | 2020-11-28 16:19 | 64 |
| EMSR487 | Emilia-Romagna | 2020-12-06 14:26 | 136 |
| EMSR496 | Lazio | 2021-01-27 17:31 | 37 |
| EMSR548 | Sicilia | 2021-10-27 11:31 | 763 |
| EMSR634 | Marche | 2022-09-16 09:48 | 14 |
| EMSR649 | Sicilia | 2023-02-09 02:33 | 41 |

Le celle sotto il pavimento di suscettibilità restano fra le allagate e contano come
mancate. Le otto finestre 2025-2026 si rifanno a parte, senza peso sull'esito.

## Che cosa basta

Gli stessi tre criteri della prova precedente. **GO** per «Tre» solo se, sommando i
casi e contro la sola pioggia, valgono tutti:

1. la quota di celle allagate colte sale di almeno 5 punti;
2. il FAR per giorno-cella non sale di più di 5 punti;
3. il tasso di base resta entro il 10 %.

Con meno di otto casi misurabili l'esito è **INCONCLUSIVE**. Un caso è misurabile se
pioggia e umidità coprono tutte le ore; i nodi con portata si riportano.

Si riportano anche, senza peso sull'esito:

- la media semplice dei casi, perché Veneto e Sicilia da soli sono metà delle celle;
- l'allerta fuori tempo: quota di giorni in allerta delle celle allagate **fuori** dalle
  72 ore prima dell'evento. Il tasso di base conta anche i giorni giusti, quindi
  penalizza un'allerta puntuale: tre giorni giusti su diciotto valgono già il 17 %;
- il carico su un anno intero prima di ogni evento, sulle celle allagate.

Un GO non accende niente: accendere la portata resta una decisione a parte.
