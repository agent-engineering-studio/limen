# Failure intelligence — perché un evento è stato mancato (#832)

Registro delle verifiche: **inizio → 2026-12-06** · allerte dal 2026-11-06 al 2026-12-06

Diagnosi deterministica dal breakdown salvato, nessun LLM. Margine «vicino alla soglia» 0.05, quota del terreno maggioritaria 0.5, tolleranza di ricostruzione 0.01, raggio dei vicini 10 km.

## Eventi mancati

| Causa | landslide | flood | wildfire | Totale |
|---|---|---|---|---|
| `background_ceiling` — fondo già al massimo raggiungibile dal terreno | 3 | 1 | 0 | **4** |
| `static_unmapped` — suscettibilità di ripiego (cella non mappata) | 0 | 1 | 0 | **1** |
| `trigger_below_threshold` — innesco sotto soglia | 26 | 2 | 1 | **29** |
| **Totale** | 29 | 4 | 1 | **34** |

Flag: `caine_fallback` 29, `imprecise_place` 2, `imprecise_time` 30, `missing_signals` 2, `near_threshold` 2, `unmapped` 1

| Evento | Fondo | Prevista max | Serviva | Causa | Scarto | Innesco (serviva) | Predisp. | Fonte | Flag |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-19-frana-esino-lario | Moderate | — | High | `trigger_below_threshold` | 0.095 | meteo 0.352 (0.590) | 0.825 | sweep | imprecise_time, caine_fallback |
| 2026-11-19-frana-monterosso-al-mare | Moderate | — | High | `trigger_below_threshold` | 0.091 | meteo 0.347 (0.575) | 0.914 | sweep | imprecise_time, caine_fallback |
| 2026-11-19-frana-vezzano-ligure | Moderate | — | High | `trigger_below_threshold` | 0.126 | meteo 0.267 (0.582) | 0.820 | sweep | imprecise_time, caine_fallback |
| 2026-11-19-frana-vittorio-veneto | Moderate | — | High | `trigger_below_threshold` | 0.087 | meteo 0.398 (0.616) | 0.813 | sweep | imprecise_time, caine_fallback |
| 2026-11-21-frana-pellezzano | High | High | VeryHigh | `trigger_below_threshold` | 0.193 | meteo 0.482 (0.965) | 0.854 | forecast | imprecise_time, caine_fallback |
| 2026-11-21-frana-pozzuoli | High | High | VeryHigh | `trigger_below_threshold` | 0.188 | meteo 0.482 (0.952) | 0.780 | forecast | imprecise_time, caine_fallback |
| 2026-11-22-frana-garessio | Moderate | Moderate | High | `trigger_below_threshold` | 0.095 | meteo 0.376 (0.613) | 0.870 | forecast | imprecise_time, caine_fallback |
| 2026-11-22-frana-levanto | Moderate | Moderate | High | `trigger_below_threshold` | 0.055 | meteo 0.405 (0.541) | 0.867 | forecast | imprecise_time, caine_fallback |
| 2026-11-22-frana-vernazza | Moderate | Moderate | High | `trigger_below_threshold` | 0.102 | meteo 0.245 (0.501) | 0.913 | forecast | imprecise_time, caine_fallback |
| 2026-11-23-frana-carrara | High | Moderate | VeryHigh | `background_ceiling` | 0.224 | meteo 0.484 (—) | 0.912 | forecast | imprecise_time, caine_fallback |
| 2026-11-23-frana-castelnuovo-magra | Moderate | Moderate | High | `trigger_below_threshold` | 0.062 | meteo 0.498 (0.653) | 0.825 | forecast | imprecise_time, caine_fallback |
| 2026-11-23-frana-la-spezia | Moderate | Moderate | High | `trigger_below_threshold` | 0.130 | meteo 0.221 (0.545) | 0.863 | forecast | imprecise_time, caine_fallback |
| 2026-11-23-frana-massa | High | Moderate | VeryHigh | `background_ceiling` | 0.208 | meteo 0.501 (—) | 0.891 | forecast | imprecise_time, caine_fallback |
| 2026-11-23-frana-pellezzano | High | High | VeryHigh | `trigger_below_threshold` | 0.195 | meteo 0.476 (0.964) | 0.854 | forecast | imprecise_time, caine_fallback |
| 2026-11-23-frana-stazzema | High | Moderate | VeryHigh | `trigger_below_threshold` | 0.206 | meteo 0.472 (0.988) | 0.941 | forecast | imprecise_time, caine_fallback |
| 2026-11-24-frana-recco | Moderate | Moderate | High | `trigger_below_threshold` | 0.104 | meteo 0.296 (0.555) | 0.851 | sweep | imprecise_time, caine_fallback |
| 2026-11-25-frana-napoli | High | High | VeryHigh | `trigger_below_threshold` | 0.135 | meteo 0.631 (0.969) | 0.794 | sweep | imprecise_time, caine_fallback |
| 2026-11-25-frana-pozzuoli | High | High | VeryHigh | `trigger_below_threshold` | 0.131 | meteo 0.631 (0.958) | 0.772 | sweep | imprecise_time, caine_fallback |
| 2026-11-26-frana-rapallo | Moderate | Moderate | High | `trigger_below_threshold` | 0.093 | meteo 0.296 (0.529) | 0.881 | sweep | caine_fallback |
| 2026-11-26-frana-impruneta | Moderate | Moderate | High | `trigger_below_threshold` | 0.061 | meteo 0.443 (0.596) | 0.819 | forecast | imprecise_time, caine_fallback |
| 2026-11-26-frana-muggia | Moderate | Moderate | High | `trigger_below_threshold` | 0.049 | meteo 0.498 (0.620) | 0.777 | forecast | imprecise_time, near_threshold, caine_fallback |
| 2026-11-28-frana-lamon | Moderate | Moderate | High | `trigger_below_threshold` | 0.088 | meteo 0.423 (0.642) | 0.837 | forecast | caine_fallback |
| 2026-11-28-frana-levico-terme | Moderate | Moderate | High | `trigger_below_threshold` | 0.099 | meteo 0.410 (0.659) | 0.818 | forecast | imprecise_place, caine_fallback |
| 2026-11-28-frana-sestriere | Moderate | Moderate | High | `trigger_below_threshold` | 0.072 | meteo 0.390 (0.571) | 0.841 | forecast | caine_fallback |
| 2026-11-28-frana-cortina-d-ampezzo | Moderate | Moderate | High | `trigger_below_threshold` | 0.039 | meteo 0.397 (0.494) | 0.930 | sweep | imprecise_time, near_threshold, caine_fallback |
| 2026-11-28-frana-genova | Moderate | Moderate | High | `trigger_below_threshold` | 0.070 | meteo 0.326 (0.500) | 0.921 | forecast | imprecise_time, caine_fallback |
| 2026-11-29-frana-rapallo | Moderate | Moderate | High | `trigger_below_threshold` | 0.116 | meteo 0.244 (0.535) | 0.881 | forecast | imprecise_time, caine_fallback |
| 2026-11-29-frana-rovere-della-luna | Moderate | Moderate | High | `trigger_below_threshold` | 0.141 | meteo 0.205 (0.558) | 0.877 | forecast | imprecise_time, caine_fallback |
| 2026-12-05-frana-benevento | High | Moderate | VeryHigh | `background_ceiling` | 0.351 | meteo 0.275 (—) | 0.750 | forecast | imprecise_time, caine_fallback |
| 2026-11-19-alluvione-castel-sant-angelo | VeryHigh | — | — | `background_ceiling` | — | fluvial 0.924 (—) | 0.800 | sweep | imprecise_time |
| 2026-11-24-alluvione-fermignano | None | — | Moderate | `trigger_below_threshold` | 0.250 | pluvial 0.000 (0.417) | 0.600 | sweep | imprecise_time, missing_signals |
| 2026-11-25-alluvione-iglesias | None | — | Moderate | `static_unmapped` | 0.250 | pluvial 0.000 (—) | 0.150 | sweep | imprecise_place, imprecise_time, missing_signals, unmapped |
| 2026-11-26-alluvione-lodi | None | — | Moderate | `trigger_below_threshold` | 0.211 | pluvial 0.048 (0.312) | 0.800 | sweep | imprecise_time |
| 2026-12-05-incendio-barga | None | — | Moderate | `trigger_below_threshold` | 0.160 | fwi 0.093 (0.279) | 0.860 | sweep | imprecise_time |

## Eventi non verificabili

| Causa | landslide | flood | wildfire | Totale |
|---|---|---|---|---|
| `history_missing` — storico assente (retention o prima dell'installazione) | 18 | 9 | 2 | **29** |
| `not_assessed` — pericolo non valutato nei giorni prima | 6 | 1 | 1 | **8** |
| `no_forecast_run` — nessuna corsa previsionale puntava all'evento | 5 | 2 | 2 | **9** |
| `unmeasured` — input dinamico assente (non misurato) | 0 | 0 | 1 | **1** |
| **Totale** | 29 | 12 | 6 | **47** |

## Eventi colti (anticipati o contemporanei)

| Causa | landslide | flood | wildfire | Totale |
|---|---|---|---|---|
| `trigger_driven` — spinto dall'innesco | 3 | 11 | 3 | **17** |
| `predisposition_driven` — spinto dalla predisposizione statica | 1 | 0 | 0 | **1** |
| **Totale** | 4 | 11 | 3 | **18** |

Flag: `caine_fallback` 2, `imprecise_place` 3, `imprecise_time` 17, `missing_signals` 3, `unmapped` 1

| Evento | Fondo | Prevista max | Serviva | Causa | Scarto | Innesco (serviva) | Predisp. | Fonte | Flag |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-25-frana-castelforte | Moderate | High | — | `trigger_driven` | — | meteo 0.629 (—) | 0.774 | sweep | imprecise_time, caine_fallback |
| 2026-11-26-frana-mercogliano | Moderate | High | — | `trigger_driven` | — | meteo 0.941 (—) | 0.799 | sweep | imprecise_time |
| 2026-11-28-frana-montecorice | Moderate | Moderate | — | `trigger_driven` | — | meteo 0.793 (—) | 0.786 | sweep | imprecise_time |
| 2026-11-28-frana-quincinetto | Moderate | Moderate | — | `predisposition_driven` | — | meteo 0.526 (—) | 0.908 | sweep | imprecise_time, caine_fallback |
| 2026-11-25-alluvione-frattamaggiore | Low | High | — | `trigger_driven` | — | pluvial 0.824 (—) | 0.713 | forecast | imprecise_place, imprecise_time, unmapped |
| 2026-11-25-alluvione-gioia-sannitica | None | High | — | `trigger_driven` | — | pluvial 0.837 (—) | 0.800 | sweep | imprecise_time, missing_signals |
| 2026-11-25-alluvione-marano-di-napoli | None | VeryHigh | — | `trigger_driven` | — | pluvial 0.955 (—) | 0.800 | forecast | imprecise_time |
| 2026-11-25-alluvione-melito-di-napoli | None | High | — | `trigger_driven` | — | pluvial 0.820 (—) | 0.600 | forecast | imprecise_time |
| 2026-11-25-alluvione-pontecagnano-faiano | None | Moderate | — | `trigger_driven` | — | pluvial 0.765 (—) | 0.800 | sweep | imprecise_time |
| 2026-11-25-alluvione-salerno | High | VeryHigh | — | `trigger_driven` | — | pluvial 1.000 (—) | 0.800 | forecast | imprecise_place, imprecise_time |
| 2026-11-25-alluvione-san-marzano-sul-sarno | High | High | — | `trigger_driven` | — | pluvial 0.927 (—) | 0.800 | sweep | imprecise_time |
| 2026-11-26-alluvione-campobasso | Low | High | — | `trigger_driven` | — | fluvial 0.680 (—) | 0.800 | forecast | imprecise_place |
| 2026-11-26-alluvione-grado | Moderate | — | — | `trigger_driven` | — | pluvial 0.762 (—) | 0.800 | sweep | imprecise_time |
| 2026-11-26-alluvione-isola-di-capo-rizzuto | None | VeryHigh | — | `trigger_driven` | — | pluvial 1.000 (—) | 0.800 | forecast | imprecise_time, missing_signals |
| 2026-11-26-alluvione-terracina | Low | — | — | `trigger_driven` | — | pluvial 0.665 (—) | 0.800 | sweep | imprecise_time, missing_signals |
| 2026-11-23-incendio-quartu-sant-elena | Low | High | — | `trigger_driven` | — | fwi 0.572 (—) | 0.901 | sweep | imprecise_time |
| 2026-11-25-incendio-cagliari | Moderate | — | — | `trigger_driven` | — | fwi 0.572 (—) | 0.862 | sweep | imprecise_time |
| 2026-11-25-incendio-scicli | Moderate | Moderate | — | `trigger_driven` | — | fwi 0.563 (—) | 0.935 | sweep | imprecise_time |

## Allerte senza evento noto (comune-giorno)

| Causa | landslide | flood | wildfire | Totale |
|---|---|---|---|---|
| `unmeasured` — input dinamico assente (non misurato) | 2 | 0 | 0 | **2** |
| `trigger_driven` — spinto dall'innesco | 1324 | 4682 | 223 | **6229** |
| `predisposition_driven` — spinto dalla predisposizione statica | 1170 | 0 | 0 | **1170** |
| `unknown` — causa ignota (formula non ricostruita) | 13 | 0 | 0 | **13** |
| **Totale** | 2509 | 4682 | 223 | **7414** |

### landslide

2509 comuni-giorno. Ramo dell'innesco: meteo 2496. Flag: `caine_fallback` 1425, `factors_unreadable` 13, `missing_signals` 2, `near_threshold` 1605, `stale_factors` 265

- `unmeasured` · 063086:2026-12-05 (Vico Equense): input dinamico assente (non misurato); punteggio 0.558; meteo 0.414; predisposizione 0.885; quota del terreno 0.310; tetto con innesco pieno 0.793
- `unmeasured` · 065100:2026-12-05 (Positano): input dinamico assente (non misurato); punteggio 0.563; meteo 0.414; predisposizione 0.913; quota del terreno 0.319; tetto con innesco pieno 0.798
- `trigger_driven` · 004241:2026-11-12 (Vezza d'Alba): spinto dall'innesco; punteggio 0.551; meteo 0.463; predisposizione 0.776; quota del terreno 0.272; tetto con innesco pieno 0.766
- `trigger_driven` · 030021:2026-11-12 (Cavazzo Carnico): spinto dall'innesco; punteggio 0.561; meteo 0.545; predisposizione 0.725; quota del terreno 0.254; tetto con innesco pieno 0.743
- `trigger_driven` · 037062:2026-11-12 (Alto Reno Terme): spinto dall'innesco; punteggio 0.597; meteo 0.605; predisposizione 0.735; quota del terreno 0.257; tetto con innesco pieno 0.755
- `predisposition_driven` · 001224:2026-11-07 (Ronco Canavese): spinto dalla predisposizione statica; punteggio 0.554; meteo 0.373; predisposizione 0.891; quota del terreno 0.312; tetto con innesco pieno 0.804
- `predisposition_driven` · 002048:2026-11-07 (Cravagliana): spinto dalla predisposizione statica; punteggio 0.558; meteo 0.373; predisposizione 0.901; quota del terreno 0.315; tetto con innesco pieno 0.808
- `predisposition_driven` · 002057:2026-11-07 (Fobello): spinto dalla predisposizione statica; punteggio 0.550; meteo 0.371; predisposizione 0.904; quota del terreno 0.316; tetto con innesco pieno 0.802
- `unknown` · 002048:2026-11-06 (Cravagliana): causa ignota (formula non ricostruita)
- `unknown` · 063007:2026-11-06 (Barano d'Ischia): causa ignota (formula non ricostruita)
- `unknown` · 063078:2026-11-06 (Serrara Fontana): causa ignota (formula non ricostruita)

### flood

4682 comuni-giorno. Ramo dell'innesco: fluvial 1564, pluvial 3118. Flag: `missing_signals` 1526, `near_threshold` 1233, `stale_factors` 567, `unmapped` 136

- `trigger_driven` · 006009:2026-11-07 (Arquata Scrivia): spinto dall'innesco; punteggio 0.516; fluvial 0.645; predisposizione 0.800; tetto con innesco pieno 0.800
- `trigger_driven` · 006069:2026-11-07 (Fraconalto): spinto dall'innesco; punteggio 0.516; fluvial 0.645; predisposizione 0.800; tetto con innesco pieno 0.800
- `trigger_driven` · 006190:2026-11-07 (Voltaggio): spinto dall'innesco; punteggio 0.516; fluvial 0.645; predisposizione 0.800; tetto con innesco pieno 0.800

### wildfire

223 comuni-giorno. Ramo dell'innesco: fwi 223. Flag: `near_threshold` 112, `stale_factors` 7

- `trigger_driven` · 080007:2026-11-12 (Bagnara Calabra): spinto dall'innesco; punteggio 0.437; fwi 0.465; predisposizione 0.940; tetto con innesco pieno 0.940
- `trigger_driven` · 080063:2026-11-12 (Reggio di Calabria): spinto dall'innesco; punteggio 0.422; fwi 0.465; predisposizione 0.908; tetto con innesco pieno 0.908
- `trigger_driven` · 080081:2026-11-12 (Sant'Eufemia d'Aspromonte): spinto dall'innesco; punteggio 0.463; fwi 0.465; predisposizione 0.996; tetto con innesco pieno 0.996

## Provenienza

| | |
|---|---|
| generato | 2026-12-07T21:16:52+00:00 |
| commit | `ede8c1b311a68fe7141cd4e3d1cde992d64fe2dc` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `limen failure-report` |
| `LIMEN_BACKUP_DIR` | `<percorso locale>` |
| `LIMEN_DATA_ROOT` | `<percorso locale>` |
| `LIMEN_DOMINIO` | `localhost` |
| `LIMEN_FAILURE_AL` | `2026-12-06` |
| `LIMEN_IMAGE_PREFIX` | `ghcr.io/agent-engineering-studio/limen-` |
| `LIMEN_IMAGE_TAG` | `sha-88d4aae` |
| `LIMEN_IMPERVIOUSNESS_RASTER` | `<percorso locale>` |
| `LIMEN_LAB_IMAGE_TAG` | `latest` |
| `LIMEN_LAB_MEMORIA` | `3g` |
| `LIMEN_PROXY_BIND` | `127.0.0.1` |
| `LIMEN_REPORTS_DIR` | `<percorso locale>` |
