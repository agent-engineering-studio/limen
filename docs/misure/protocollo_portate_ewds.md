# Allagamenti: accendere la portata dei fiumi con lo storico Copernicus (protocollo)

Scritto il 27/12/2026, **prima** di calcolare qualunque risultato. Non cambia il
motore né una soglia, e non scrive riferimenti in produzione.

## Perché

La portata di un fiume si legge in rapporto alla sua piena ordinaria: il 90°
percentile di due anni. L'istanza Open-Meteo propria ha circa due mesi di
portate, quindi nessun nodo ha una piena ordinaria e gli allagamenti usano solo
la pioggia. L'archivio ufficiale GloFAS su EWDS (Copernicus, gratuito) ha la
storia che manca. La #448 aveva preferito Open-Meteo perché i due riferimenti
differiscono di oltre il 19 % in un nodo su dieci; allora però la previsione
veniva da Open-Meteo. Qui numeratore e denominatore vengono dalla stessa fonte.

## Che cosa si confronta

| | Portata |
|---|---|
| Prima | nessuna (com'è oggi) |
| Dopo | picco dei 7 giorni seguenti sulla piena ordinaria del nodo, tutti e due da EWDS |

- `limen backtest-flood`, livello Alto, replica `observed`, soglie di
  `flood.yaml` com'è. Pioggia e suolo: ERA5 dall'istanza propria.
- La piena ordinaria usa solo i due anni **prima** della finestra.
- Pioggia e portata sono osservate, non previste: il risultato è un massimo.
- Acqua osservata: Copernicus EMS.

Finestre di prova, mai usate per tarare le soglie della portata: Toscana
2025-03, Piemonte 2025-04, Lombardia 2025-09, Lazio 2026-01, Sardegna 2026-01,
Puglia, Molise e Basilicata 2026-03. Emilia-Romagna, Lombardia e Toscana
2023-2024 si riportano a parte: su quelle le soglie sono nate.

## Che cosa basta

La portata entra come massimo con la pioggia, quindi può solo aggiungere avvisi.
**GO** solo se, sommando le finestre di prova, valgono tutte:

1. la quota di celle allagate colte sale di almeno 5 punti;
2. il FAR per giorno-cella non sale di più di 5 punti;
3. il tasso di base (giornate in cui una cella poi allagata era in allerta
   comunque) resta entro il 10 %.

Con meno di tre finestre misurabili l'esito è **INCONCLUSIVE**.
