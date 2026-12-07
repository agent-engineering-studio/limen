# Catalogo degli eventi veri (#825)

Impronta del catalogo: `ffcafc32505592394b728e1b7e412e7be066791065d7abd95a73bee437bd5aa2`. Un evento è un pericolo in un comune in un
momento; segnalazioni dello stesso pericolo nello stesso comune entro
24 h sono un evento solo. Un episodio raccoglie gli eventi di
una regione separati da meno di 48 h, ed è l'unità degli
intervalli di confidenza.

## Per pericolo

| | Frane | Alluvioni | Incendi |
|---|---|---|---|
| segnalazioni | 19069 | 363 | 39752 |
| eventi (comune-evento) | 13863 | 363 | 31370 |
| doppioni tolti | 5206 | 0 | 8382 |
| eventi confermati da più fonti | 160 | 0 | 133 |
| episodi in calibrazione | 4519 | 4 | 966 |
| episodi in prova | 1788 | 11 | 842 |
| episodi in esercizio | 31 | 15 | 264 |
| episodi in escluso | 15 | 0 | 1 |
| precisione su un 90 % colto, in prova | ±1.4 punti | ±18.4 punti | ±2.0 punti |
| episodi in prova contro l'obiettivo di 300 | raggiunto | mancano 289 | raggiunto |
| regioni con almeno un evento | 20 | 14 | 20 |

La precisione è la mezza ampiezza dell'intervallo di Wilson al 95 % su una quota
colta del 90 %, contando gli episodi e non gli eventi: dice quanto finemente il
periodo di prova può distinguere «90 %» da quello che gli sta vicino.

## Periodi

| pericolo | calibrazione | prova | esercizio |
|---|---|---|---|
| Frane | 1996-01-01 → 2019-12-24 | 2020-01-01 → 2024-12-31 | 2026-01-01 → 2099-12-31 |
| Alluvioni | 2023-01-01 → 2024-06-23 | 2024-07-01 → 2026-06-30 | 2026-07-01 → 2099-12-31 |
| Incendi | 2003-01-01 → 2020-12-24 | 2021-01-01 → 2025-12-31 | 2026-01-01 → 2099-12-31 |

Un episodio a cavallo di due periodi, o nel vuoto fra l'uno e l'altro, è
«escluso»: non sta né in calibrazione né in prova.

## Frane: copertura

Per fonte (un evento confermato conta per ogni sua fonte): franeitalia 8640, NR 3004, IR 2188, rer2023 119, stampa 61, marche_umbria_2022 11.

Per stagione: autunno 4088, estate 2217, inverno 4127, primavera 3431.

Per regione: it-liguria 1709, it-lombardia 1361, it-toscana 1192, it-marche 1114, it-campania 1064, it-sicilia 984, it-emilia-romagna 851, it-piemonte 836, it-veneto 818, it-lazio 638, it-calabria 611, it-trentino-alto-adige 607, it-abruzzo 413, it-sardegna 392, it-umbria 346, it-friuli-venezia-giulia 333, it-puglia 180, it-valle-d-aosta 172, it-basilicata 163, it-molise 79.

Per anno: 1996 6, 1997 4, 1998 1, 1999 6, 2000 29, 2001 10, 2002 144, 2003 175, 2004 245, 2005 190, 2006 158, 2007 92, 2008 336, 2009 491, 2010 1041, 2011 629, 2012 608, 2013 978, 2014 1350, 2015 631, 2016 536, 2017 429, 2018 1063, 2019 1213, 2020 756, 2021 909, 2022 428, 2023 679, 2024 665, 2026 61.

## Alluvioni: copertura

Per fonte (un evento confermato conta per ogni sua fonte): ems 330, cronaca 33.

Per stagione: autunno 201, inverno 18, primavera 144.

Per regione: it-emilia-romagna 162, it-lombardia 71, it-toscana 57, it-sardegna 15, it-molise 15, it-basilicata 9, it-campania 9, it-puglia 8, it-lazio 7, it-piemonte 3, it-liguria 3, it-marche 2, it-friuli-venezia-giulia 1, it-calabria 1.

Per anno: 2023 91, 2024 148, 2025 49, 2026 75.

## Incendi: copertura

Per fonte (un evento confermato conta per ogni sua fonte): catasti 27656, effis 3837, cronaca 10.

Per stagione: autunno 7737, estate 20623, inverno 470, primavera 2540.

Per regione: it-sardegna 22414, it-basilicata 3764, it-emilia-romagna 1713, it-sicilia 1437, it-puglia 783, it-calabria 544, it-lazio 184, it-campania 157, it-lombardia 71, it-molise 58, it-piemonte 55, it-abruzzo 48, it-toscana 41, it-liguria 29, it-veneto 22, it-umbria 18, it-friuli-venezia-giulia 17, it-marche 6, it-trentino-alto-adige 6, it-valle-d-aosta 3.

Per anno: 2003 43, 2004 48, 2005 823, 2006 1266, 2007 2224, 2008 1465, 2009 1406, 2010 1651, 2011 1935, 2012 1714, 2013 1106, 2014 1529, 2015 1192, 2016 1076, 2017 1628, 2018 461, 2019 1259, 2020 1018, 2021 1915, 2022 1654, 2023 1649, 2024 1309, 2025 1778, 2026 1221.

## Fonti

| fonte | pericolo | raccolta | licenza | indipendente da Limen | usata per tarare |
|---|---|---|---|---|---|
| franeitalia | landslide | stampa | CC BY 4.0 (Zenodo 10.5281/zenodo.15144334) | sì | — |
| NR | landslide | cronaca e rapporti tecnici | CC BY 4.0 (Zenodo 10.5281/zenodo.14204473) | sì | — |
| IR | landslide | cronaca e rapporti tecnici | CC BY 4.0 (Zenodo 10.5281/zenodo.14204473) | sì | — |
| rer2023 | landslide | rilievo dopo l'evento | CC BY 4.0 (Zenodo 10.5281/zenodo.13742643) | sì | — |
| marche_umbria_2022 | landslide | rilievo dopo l'evento | CC BY 4.0 | sì | — |
| stampa | landslide | stampa | dati derivati; le testate restano dei loro autori | sì | — |
| ems | flood | satellite, solo per le attivazioni richieste | Copernicus, accesso libero (Reg. UE 1159/2013) | sì | — |
| catasti | wildfire | rilievo dell'ente | IODL 2.0 (Basilicata), CC BY 4.0 (Sardegna, Emilia-Romagna) | sì | — |
| effis | wildfire | satellite, incendi da circa 30 ha in su | Copernicus EMS, accesso libero (Reg. UE 1159/2013) | sì | fuel di wildfire.yaml, perimetri 2021-2023 (#295) |
| cronaca | alluvione, incendio | stampa | dati derivati; le testate restano dei loro autori | sì | — |

## Fuori dai comuni

Righe che non cadono in nessun comune (mare, estero, coordinate sbagliate),
lasciate fuori dal catalogo: flood:ems 24, landslide:IR 14, landslide:NR 26, landslide:franeitalia 68, wildfire:catasti 25, wildfire:effis 24.

## Provenienza

| | |
|---|---|
| generato | 2026-12-07T20:29:03+00:00 |
| commit | `d796bc5a899cb5b2dc9d54bbbc57f93824d6d7a3` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `limen catalogo-verita` |
| `LIMEN_REPORTS_DIR` | `<percorso locale>` |
