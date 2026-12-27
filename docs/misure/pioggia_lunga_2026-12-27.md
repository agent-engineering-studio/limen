# Frane: contare anche la pioggia di 48 e 72 ore

27/12/2026. Regole fissate prima in [protocollo_pioggia_lunga.md](protocollo_pioggia_lunga.md).

**Esito: INCONCLUSIVE secondo il protocollo, e nessun motivo per cambiare regola.**
Sulle finestre di prova anche la regola di oggi supera il carico del 10 % (10,46 %),
e in quel caso il protocollo non dà un verdetto. Il confronto però va contro la
pioggia lunga: coglie 9,4 punti in meno e segnala di più. La regola resta quella di oggi.

## Taratura: dodici finestre della #122

| Regola | Cancello scelto | Colti | Carico medio |
|---|---|---:|---:|
| A, 24 ore (oggi) | 0,60 | 232 su 312 | 9,68 % |
| B, 24 e 48 ore | 0,70 | 201 su 312 | 9,69 % |
| C, 24, 48 e 72 ore | 0,80 | 154 su 312 | 8,46 % |

Il cancello tarato di A è quello già in uso.

## Prova: sedici finestre senza un rapporto precedente

| Regola | Colti | Carico medio |
|---|---:|---:|
| A, 24 ore (oggi) | 198 su 266 (74,4 %) | 10,46 % |
| B, cancello 0,70 | 173 su 266 (65,0 %) | 11,18 % |
| C, cancello 0,80 | 156 su 266 (58,6 %) | 10,25 % |

B meno A: **−9,4 punti**, intervallo al 90 % da −13,4 a −5,5. Perdono più di 10
punti Campania, Liguria, Piemonte, Sicilia e Umbria. Anche il Veneto (da 6 a 5 su
7), che però ha meno dei 10 comuni chiesti dal criterio 4.

| Criterio | Esito per B |
|---|---|
| 1. carico medio ≤ 10 % | no (11,18 %); no anche per A |
| 2. almeno 5 punti in più | no |
| 3. estremo basso sopra zero | no |
| 4. nessuna regione perde più di 10 punti | no |

Comuni colti e, fra parentesi, comuni-giorno a Moderato:

| Regione | Mese | Con frana | A 0,60 | B 0,70 | C 0,80 |
|---|---|---:|---:|---:|---:|
| calabria | 2008-12 | 18 | 18 (13,6 %) | 18 (15,2 %) | 18 (14,8 %) |
| campania | 2010-11 | 19 | 14 (19,3 %) | 12 (19,0 %) | 11 (19,2 %) |
| lazio | 2008-12 | 12 | 9 (18,4 %) | 8 (21,9 %) | 7 (18,3 %) |
| liguria | 2014-11 | 51 | 40 (19,0 %) | 34 (23,2 %) | 29 (22,7 %) |
| lombardia | 2010-11 | 24 | 19 (9,5 %) | 17 (12,4 %) | 16 (11,9 %) |
| marche | 2011-03 | 34 | 30 (12,1 %) | 29 (11,6 %) | 30 (13,5 %) |
| piemonte | 2014-11 | 20 | 16 (15,0 %) | 12 (15,6 %) | 8 (14,3 %) |
| puglia | 2014-09 | 6 | 0 (0,0 %) | 0 (0,0 %) | 0 (0,0 %) |
| sardegna | 2016-12 | 12 | 3 (4,4 %) | 4 (5,7 %) | 4 (6,0 %) |
| sicilia | 2012-02 | 16 | 14 (8,0 %) | 11 (7,5 %) | 10 (6,8 %) |
| toscana | 2010-11 | 12 | 6 (11,0 %) | 5 (10,0 %) | 3 (8,1 %) |
| umbria | 2010-01 | 11 | 8 (12,0 %) | 3 (10,7 %) | 1 (6,8 %) |
| abruzzo | 2009-06 | 8 | 7 (8,0 %) | 7 (9,0 %) | 7 (9,0 %) |
| emilia-romagna | 2010-03 | 9 | 2 (2,6 %) | 2 (2,2 %) | 2 (0,8 %) |
| friuli-venezia-giulia | 2010-11 | 7 | 6 (11,7 %) | 6 (11,2 %) | 6 (8,7 %) |
| veneto | 2009-04 | 7 | 6 (2,7 %) | 5 (3,5 %) | 4 (3,0 %) |

Pioggia e umidità ERA5 ci sono per ogni ora e ogni nodo delle sedici finestre (zero
valori mancanti, su una griglia di circa 0,25° controllata a parte). Lo zero della
Puglia è quindi misurato: ERA5 vi vede al massimo 35 mm in 24 ore.

## Che cosa si impara

- A parità di cancello la pioggia lunga recupera davvero dei mancati (a 0,60 B
  coglie 245 su 312), ma porta il carico al 13,9 %. Per tornare al 10 % il
  cancello deve salire, e si perdono più frane di quante se ne guadagnano.
- La regola di oggi coglie il 74,4 % anche su mesi mai usati, come sui dodici
  della taratura (74,4 %): quel numero non dipendeva dai casi scelti.
- L'obiettivo del 90 % resta lontano. Allungare la finestra non è la strada.

## Come è stato calcolato

Pioggia e suolo ERA5 dall'istanza Open-Meteo propria: è pioggia già caduta,
quindi un massimo e non la resa di una previsione. Per provare 36 varianti il
motore è stato riscritto in forma vettoriale. I controlli: sulle dodici finestre
di taratura ritrova il totale già noto (232 su 312); sulle sette confrontate con i
rapporti in archivio dà gli stessi comuni colti e lo stesso carico, a meno di
0,01 punti; con le piogge lunghe dà gli stessi numeri del motore ufficiale in
Umbria, dicembre 2008 (B 0,70: 5 e 11,12 %; C 0,60: 8 e 25,15 %; C 0,80: 5 e 7,58 %).

Lo script vettoriale non è versionato. Una misura del 27/11/2026 (#712) aveva già
provato un cancello su 48 e 72 ore sulle dodici finestre di taratura: 252 comuni su
312, con il 17,3 % di carico. Le sedici finestre di prova non ne facevano parte.

Durante la prova è emerso un difetto di `limen backtest`: con l'istanza propria
l'umidità del suolo restava al valore neutro senza dirlo. È corretto nello stesso ramo.

Frane: e-ITALICA (CC BY 4.0). Contiene informazioni modificate del Copernicus Climate
Change Service (ERA5) 2026.
