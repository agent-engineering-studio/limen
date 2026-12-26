# Suolo sigillato e allagamenti da pioggia: ci sono abbastanza eventi? (#1062)

**Esito: INCONCLUSIVE.** La prova non si può fare con i dati di oggi. La regola attuale
resta com'è: `flood.yaml` non cambia. Il minimo, fissato prima (#475), è di **30 episodi
urbani datati in più regioni**.

## Quanti sono

Conteggio in sola lettura del 26 dicembre 2026 sul database del Mac. «Lampo» è la classe
«Flash flood» di Copernicus EMS; una cella è urbana con almeno il 30 % di suolo sigillato
nel 2024 (lo stesso `impervious_full` del motore). Conta ogni cella toccata dall'area allagata.

| Attivazione | Giorno | Regioni | Celle allagate | Lampo | Lampo e urbane | Comuni |
|---|---|---|---|---|---|---|
| EMSR659 | 2023-05-02 | Emilia-Romagna | 259 | 28 | 0 | 0 |
| EMSR664 | 2023-05-16 | Emilia-Romagna | 1596 | 673 | 34 | 7 |
| EMSR705 | 2023-11-02 | Toscana | 274 | 55 | 24 | 5 |
| EMSR721 | 2024-05-14 | Lombardia | 105 | 0 | 0 | 0 |
| EMSR762 | 2024-09-18 | Emilia-Romagna | 364 | 72 | 0 | 0 |
| EMSR771 | 2024-10-20 | Emilia-Romagna, Lombardia | 1105 | 0 | 0 | 0 |
| EMSR795 | 2025-03-14 | Toscana | 179 | 0 | 0 | 0 |
| EMSR800 | 2025-04-17 | Piemonte | 12 | 0 | 0 | 0 |
| EMSR843 | 2025-09-22 | Lombardia | 46 | 0 | 0 | 0 |
| EMSR855 | 2026-01-06 | Lazio | 39 | 0 | 0 | 0 |
| EMSR858 | 2026-01-20 | Sardegna | 101 | 22 | 0 | 0 |
| EMSR871 | 2026-03-31 | Basilicata, Molise, Puglia | 192 | 0 | 0 | 0 |

Gli episodi con almeno una cella urbana «lampo» sono **2, in 2 regioni**. Non sono nemmeno
allagamenti urbani puri: nelle stesse attivazioni sono esondati i fiumi, e «Flash flood»
comprende i torrenti. Nessuna attivazione è classificata come costiera.

Il [catalogo del 7 dicembre](catalogo_verita_2026-12-07.md), fatto sul vecchio server,
aveva anche 33 eventi dalla stampa, che oggi non sono in questo database. Non cambiano
l'esito: anche contando come urbani tutti i suoi 15 episodi del periodo d'esercizio e
tutte e 5 le attivazioni con celle «lampo», si arriva **al massimo a 20 episodi**.

## Che cosa manca, oltre agli eventi

- **La mappa di partenza.** Il confronto è fra 2018 e 2024, ma il servizio che
  distribuiva il 2018 non risponde.
- **Le date.** La mappa 2024 è uscita l'11 giugno 2026, dopo tutte le attivazioni della
  tabella. Usarla su quegli eventi sarebbe solo un'analisi a posteriori.
- **Le previsioni di allora.** L'archivio dei punteggi di questa installazione comincia il
  24 dicembre 2026.
- **I bacini.** Manca una geometria delle aree a monte: la quota sigillata a monte non è
  stata provata.

Per questo non sono state calcolate metriche delle varianti, né il controllo su
Lombardia ed Emilia-Romagna: con questi dati darebbero numeri senza valore di prova.

## Che cosa è verificato

Con prove automatiche, non con eventi veri: 0,4 di suolo sigillato moltiplica per 1,24;
senza pioggia l'asfalto da solo non alza niente; il ramo dei fiumi non cambia in nessuna variante; una mappa non si usa prima
del suo rilascio.

**Un limite confermato:** dove il dato manca, il motore non amplifica la pioggia, come se il
suolo non fosse sigillato. In città il punteggio può quindi essere troppo basso. Nel
confronto fra varianti, invece, una cella senza dato viene esclusa.

L'effetto della mappa 2024 sui punteggi, che non è una verifica contro
eventi, è in [suolo_2024_effetto_2026-12-26.md](suolo_2024_effetto_2026-12-26.md).

## Quando si riapre

Con 30 episodi urbani datati in più regioni, successivi all'11 giugno 2026 e con la
previsione archiviata. Gli eventi arrivano dal fact-check quotidiano; il confronto è
pronto: `limen backtest-flood --hrl-input` ([protocollo](protocollo_hrl_pluviale.md)).

## Come rifare il conteggio

```sql
WITH poligoni AS (
  SELECT activation_code, event_type, event_time::date AS giorno, geom AS p
    FROM flood_events
), celle AS (
  SELECT p.activation_code, p.event_type, p.giorno, g.aoi_id, g.id, f.imperviousness_norm AS i,
         cc.istat_code
    FROM poligoni p
    JOIN grid_cells g ON ST_Intersects(g.geom, p.p)
    LEFT JOIN cell_static_factors f ON f.cell_id = g.id
    LEFT JOIN cell_comune cc ON cc.cell_id = g.id
)
SELECT activation_code, min(giorno) AS giorno, string_agg(DISTINCT aoi_id, ', ') AS regioni,
       count(DISTINCT id) AS celle,
       count(DISTINCT id) FILTER (WHERE event_type = 'Flash flood') AS lampo,
       count(DISTINCT id) FILTER (WHERE event_type = 'Flash flood' AND i >= 0.3) AS lampo_urbane,
       count(DISTINCT istat_code) FILTER (WHERE event_type = 'Flash flood' AND i >= 0.3) AS comuni
  FROM celle GROUP BY 1 ORDER BY 2;
```

Alluvioni: Copernicus Emergency Management Service (© European Union). Suolo: Generated
using European Union's Copernicus Land Monitoring Service information, with funding by the
European Union.
