# Frane: contare anche la pioggia di 48 e 72 ore (protocollo)

Scritto il 27/12/2026, **prima** di calcolare qualunque risultato. Non cambia il
motore né una soglia: dice come si misura e che cosa basta per proporre il
cambio, che resta una decisione del curatore.

## Perché

Con la regola di oggi Limen coglie 232 comuni con una frana su 312 (74 %), nei
dodici casi della #122. La diagnosi della #726 dice che 61 mancati su 62, in
cinque regioni, hanno piogge lunghe e moderate: in 24 ore non aprono il cancello.

## Che cosa si confronta

| Regola | Innesco |
|---|---|
| A | pioggia di 24 ore sul riferimento del nodo (oggi) |
| B | il massimo fra 24 e 48 ore, ognuna sul suo riferimento |
| C | il massimo fra 24, 48 e 72 ore |

- Riferimento: quantile 0,999 della cumulata al nodo, ERA5 1995-2007, istanza
  Open-Meteo propria.
- Pioggia: ERA5 dalla stessa istanza (`LIMEN_BACKTEST_RAIN_MODEL=era5`). È
  pioggia già caduta: il risultato è un massimo, non la resa di una previsione.
- Frane: e-ITALICA (IR, NR). Metro: comuni con un evento che arrivano a Moderato
  nelle 72 ore prima, e quota di comuni-giorno a Moderato, media delle finestre.
- Allargare la finestra può solo alzare l'innesco: B e C colgono di più **e**
  segnalano di più. Il confronto vale solo a pari carico, quindi ogni regola ha
  il suo cancello.

## Come si sceglie il cancello

Sulle dodici finestre della #122 (taratura): per ogni regola il valore più basso
fra 0,40 e 0,95, a passi di 0,05, che tiene il carico medio entro il 10 %. Fra B e
C si porta avanti quella che coglie più comuni; a parità, B.

## La prova

Finestre senza un rapporto in archivio, scelte dal solo conteggio delle frane:
per ogni regione il mese dal 2008 con più comuni colpiti, fuori dalle finestre già usate.
Le quattro regioni in fondo non sono mai state usate per tarare questa regola.

| Regione | Mese | Regione | Mese |
|---|---|---|---|
| Calabria | 2008-12 | Puglia | 2014-09 |
| Campania | 2010-11 | Sardegna | 2016-12 |
| Lazio | 2008-12 | Sicilia | 2012-02 |
| Liguria | 2014-11 | Toscana | 2010-11 |
| Lombardia | 2010-11 | Umbria | 2010-01 |
| Marche | 2011-03 | Piemonte | 2014-11 |
| Abruzzo | 2009-06 | Emilia-Romagna | 2010-03 |
| Friuli-Venezia Giulia | 2010-11 | Veneto | 2009-04 |

Il periodo di prova del catalogo (2020-2024) non si apre.

## Che cosa basta

**GO** solo se, sulle finestre di prova, valgono tutte:

1. carico medio della regola scelta ≤ 10 %;
2. almeno 5 punti di comuni colti in più della regola di oggi (A, cancello 0,60);
3. l'estremo basso dell'intervallo al 90 % della differenza è sopra zero
   (ricampionamento delle finestre, 10.000 volte, seme 1066);
4. nessuna regione con almeno 10 comuni colpiti perde più di 10 punti.

Si riporta anche A col cancello tarato allo stesso modo: se guadagna quanto la
regola scelta, il merito è della soglia e non della pioggia lunga, ed è **NO-GO**
per la regola nuova. Se la 1 fallisce per tutte, compresa A, l'esito è
**INCONCLUSIVE**. L'obiettivo del 90 % resta quello che è, raggiunto o no.
