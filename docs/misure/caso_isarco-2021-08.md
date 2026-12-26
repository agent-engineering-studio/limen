# Piena dell'alto Isarco, 4-5 agosto 2021

Snapshot `isarco-2021-08` versione 1, licenza CC0-1.0. Dal 04/08 00:00 al 06/08 00:00, ora italiana.

| Domanda | Esito | Perché |
|---|---|---|
| Le osservazioni bastano a ricostruire la piena? | **GO** | ogni serie è completa e i due canali concordano su ogni istante comune |
| Si può rifare una previsione di allora? | **INCONCLUSIVE** | nessuna previsione emessa allora: una rianalisi non la sostituisce |

Un solo episodio non autorizza a cambiare un punteggio, una soglia o un'allerta.

## Copertura e massimi

| Stazione | Variabile | Letture | Buchi | Massimo | Quando |
|---|---|---|---|---|---|
| Isarco a Campo di Trens (`37230PG`) | portata | 288/288 | nessuno | 192,0 m³/s | 05/08 00:20 (stesso valore in altre 2) |
| Isarco a Campo di Trens (`37230PG`) | livello | 288/288 | nessuno | 381,0 cm | 05/08 00:20 (stesso valore in altre 2) |
| Isarco a Vipiteno (`32470PG`) | portata | 288/288 | nessuno | 42,9 m³/s | 04/08 22:20 (stesso valore in altre 3) |
| Isarco a Vipiteno (`32470PG`) | livello | 288/288 | nessuno | 142,0 cm | 04/08 22:20 (stesso valore in altre 3) |
| Rio Ridanna a Vipiteno (`36750PG`) | portata | 288/288 | nessuno | 111,0 m³/s | 05/08 00:10 (stesso valore in un'altra) |
| Rio Ridanna a Vipiteno (`36750PG`) | livello | 288/288 | nessuno | 403,0 cm | 05/08 00:10 (stesso valore in un'altra) |
| Vipiteno (`37100MS`) | pioggia | 576/576 | nessuno | 60,1 mm in tutto | — |

## Provincia e Open Data Hub

SIAG: i due canali espongono gli stessi sensori, non sono due prove indipendenti.

| Stazione | Variabile | Istanti comuni | Valori diversi | Doppioni | In contraddizione |
|---|---|---|---|---|---|
| `37230PG` | portata | un canale solo | — | 0 | 0 |
| `37230PG` | livello | un canale solo | — | 0 | 0 |
| `32470PG` | portata | 288 | 0 | 0 | 0 |
| `32470PG` | livello | 288 | 0 | 0 | 0 |
| `36750PG` | portata | 288 | 0 | 0 | 0 |
| `36750PG` | livello | 288 | 0 | 0 | 0 |
| `37100MS` | pioggia | 576 | 0 | 0 | 0 |

## Che cosa era già sull'Open Data Hub

Letture misurate fino alle 04/08 22:00, prendendo alla lettera l'ora di registrazione scritta dall'Hub. Le utilizzabili sono un minimo: se quell'ora fosse locale e non UTC, sarebbero di più. «Tardive» riguarda solo l'Hub: quando le abbia pubblicate la Provincia non si sa. «Ignote»: nessun canale dà un'ora di registrazione.

| Stazione | Variabile | Utilizzabili | Tardive | Ignote | Mancanti |
|---|---|---|---|---|---|
| `37230PG` | portata | 0 | 0 | 133 | 0 |
| `37230PG` | livello | 0 | 0 | 133 | 0 |
| `32470PG` | portata | 0 | 133 | 0 | 0 |
| `32470PG` | livello | 120 | 13 | 0 | 0 |
| `36750PG` | portata | 120 | 13 | 0 | 0 |
| `36750PG` | livello | 120 | 13 | 0 | 0 |
| `37100MS` | pioggia | 239 | 26 | 0 | 0 |

## Limiti

- il livello vale solo dentro la stessa stazione: lo zero idrometrico non è pubblicato.
- salvo la portata di 32470PG, l'ora di registrazione dell'Hub è circa due ore dopo la misura, quanto il fuso estivo: può essere un ritardo o un'ora locale scritta come UTC.
- la portata di 32470PG sull'Hub porta un'ora di registrazione del 2022: è stata ricaricata, e quando la Provincia l'avesse pubblicata non si sa.
- 37230PG non ha dati sull'Hub in questa finestra.
- del reticolo idrografico si conosce solo il nome del corso d'acqua.
- qualità assente: le fonti dichiarano dati grezzi, non validati, e non danno un campo di qualità.
- Report pericoli naturali 2021 della Provincia, evento ED30 2021046: documenta la piena a Chiusa, a valle; non è un perimetro allagato a Vipiteno e non è incluso qui.

## Licenza

- https://data.civis.bz.it/it/dataset/misure-meteo-e-idrografiche (CC0)
- https://docs.opendatahub.com/licensing/ (misure dei dataset aperti: in genere CC0)

## Trasformazioni

- ora locale (CEST) portata a UTC.
- finestra di due giorni di calendario italiani, fine esclusa.
- dall'Hub solo il passo della serie: i totali giornalieri di pioggia nello stesso tipo sono scartati.
- Provincia e Hub allo stesso istante sono una lettura sola, con il valore provinciale.
- nessuna interpolazione: un passo senza lettura resta mancante.

## File originali

| File | Scaricato (UTC) | SHA-256 |
|---|---|---|
| `prov_37230PG_Q.json.gz` | 2026-12-25 18:35 | `cebe4b2fcdc1d110…` |
| `prov_37230PG_W.json.gz` | 2026-12-25 18:35 | `e9e009907b452868…` |
| `prov_32470PG_Q.json.gz` | 2026-12-25 18:35 | `e42501f738e30d1c…` |
| `prov_32470PG_W.json.gz` | 2026-12-25 18:35 | `6897c91bcb1509c0…` |
| `prov_36750PG_Q.json.gz` | 2026-12-25 18:35 | `951f472780cc9691…` |
| `prov_36750PG_W.json.gz` | 2026-12-25 18:35 | `14e495357d17cb0d…` |
| `prov_37100MS_N.json.gz` | 2026-12-25 18:35 | `0d4cc7291b37bd72…` |
| `hub_hist.json.gz` | 2026-12-25 23:44 | `24ad3c16389fad9a…` |
| `hub_rain.json.gz` | 2026-12-25 23:44 | `acf4390915f12200…` |

Attribuzione: Provincia autonoma di Bolzano – Alto Adige, misure meteo e idrografiche; ripubblicate da Open Data Hub.

## Provenienza

| | |
|---|---|
| generato | 2026-12-25T23:44:59+00:00 |
| commit | `33c568f32792e7d5dab9fd2e8fc30585dc0d8ea4` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `limen case-report` |
| `LIMEN_REPORTS_DIR` | `<percorso locale>` |
