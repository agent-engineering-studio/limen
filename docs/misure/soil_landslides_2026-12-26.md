# Suolo sigillato e frane: aiuta a dire dove? (#1061)

Regole fissate prima dei risultati in
[protocollo-hrl-frane-1061.md](protocollo-hrl-frane-1061.md). Sola misura: nessun
punteggio, soglia o allerta cambia.

**Dove (statico): NO-GO. Quando (temporale): INCONCLUSIVE.**

## Verità: IFFI

Regioni valutate 20: beneficio in 2, nessuno in 8, peggioramento in 10.

| Regione | Celle franose | AUC senza | AUC con | Differenza | Intervallo 95 % | Frane prese nel 20 % di area: senza | con | Esito | Differenza senza CORINE |
|---|---|---|---|---|---|---|---|---|---|
| it-abruzzo | 5811 | 0.772 | 0.767 | -0.004 | -0.006 … -0.003 | 0.322 | 0.319 | peggiora | -0.004 |
| it-basilicata | 5866 | 0.698 | 0.699 | +0.001 | +0.000 … +0.003 | 0.251 | 0.253 | nessuno | +0.002 |
| it-calabria | 4489 | 0.735 | 0.777 | +0.042 | +0.037 … +0.048 | 0.352 | 0.423 | beneficio | +0.055 |
| it-campania | 8648 | 0.820 | 0.812 | -0.008 | -0.010 … -0.006 | 0.281 | 0.278 | peggiora | -0.008 |
| it-emilia-romagna | 11114 | 0.985 | 0.985 | -0.000 | -0.001 … +0.000 | 0.405 | 0.406 | nessuno | -0.001 |
| it-friuli-venezia-giulia | 3330 | 0.878 | 0.876 | -0.002 | -0.003 … -0.000 | 0.381 | 0.381 | peggiora | -0.003 |
| it-lazio | 4780 | 0.719 | 0.715 | -0.004 | -0.005 … -0.003 | 0.314 | 0.307 | peggiora | -0.005 |
| it-liguria | 4467 | 0.606 | 0.614 | +0.008 | +0.003 … +0.013 | 0.213 | 0.216 | nessuno | +0.007 |
| it-lombardia | 10908 | 0.992 | 0.992 | +0.000 | -0.000 … +0.000 | 0.450 | 0.451 | nessuno | +0.000 |
| it-marche | 8489 | 0.787 | 0.781 | -0.006 | -0.010 … -0.002 | 0.217 | 0.216 | peggiora | -0.006 |
| it-molise | 3681 | 0.793 | 0.791 | -0.002 | -0.005 … +0.002 | 0.239 | 0.240 | nessuno | -0.000 |
| it-piemonte | 13077 | 0.856 | 0.852 | -0.004 | -0.006 … -0.003 | 0.333 | 0.332 | peggiora | -0.005 |
| it-puglia | 791 | 0.886 | 0.884 | -0.002 | -0.004 … -0.001 | 0.809 | 0.807 | peggiora | -0.002 |
| it-sardegna | 1794 | 0.672 | 0.681 | +0.008 | +0.006 … +0.011 | 0.404 | 0.417 | nessuno | +0.010 |
| it-sicilia | 15145 | 0.817 | 0.808 | -0.009 | -0.011 … -0.007 | 0.298 | 0.294 | peggiora | -0.009 |
| it-toscana | 18919 | 0.862 | 0.859 | -0.003 | -0.004 … -0.002 | 0.236 | 0.235 | peggiora | -0.004 |
| it-trentino-alto-adige | 9425 | 0.606 | 0.620 | +0.015 | +0.011 … +0.019 | 0.239 | 0.251 | beneficio | +0.026 |
| it-umbria | 6624 | 0.767 | 0.766 | -0.001 | -0.003 … +0.001 | 0.233 | 0.231 | nessuno | -0.001 |
| it-valle-d-aosta | 2437 | 0.745 | 0.752 | +0.007 | +0.003 … +0.010 | 0.262 | 0.264 | nessuno | +0.019 |
| it-veneto | 3491 | 0.874 | 0.866 | -0.008 | -0.011 … -0.006 | 0.526 | 0.510 | peggiora | -0.011 |

## Verità: Frane datate

Regioni valutate 18: beneficio in 16, nessuno in 2, peggioramento in 0.

| Regione | Celle franose | AUC senza | AUC con | Differenza | Intervallo 95 % | Frane prese nel 20 % di area: senza | con | Esito | Differenza senza CORINE |
|---|---|---|---|---|---|---|---|---|---|
| it-abruzzo | 208 | 0.715 | 0.767 | +0.053 | +0.041 … +0.067 | 0.505 | 0.543 | beneficio | +0.093 |
| it-basilicata | 80 | - | - | - | - | - | - | - | - |
| it-calabria | 247 | 0.690 | 0.757 | +0.067 | +0.056 … +0.078 | 0.466 | 0.603 | beneficio | +0.095 |
| it-campania | 443 | 0.708 | 0.769 | +0.060 | +0.048 … +0.073 | 0.428 | 0.546 | beneficio | +0.093 |
| it-emilia-romagna | 351 | 0.727 | 0.745 | +0.018 | +0.013 … +0.022 | 0.439 | 0.474 | beneficio | +0.021 |
| it-friuli-venezia-giulia | 167 | 0.727 | 0.736 | +0.009 | +0.002 … +0.017 | 0.494 | 0.521 | nessuno | +0.008 |
| it-lazio | 307 | 0.654 | 0.705 | +0.052 | +0.040 … +0.063 | 0.417 | 0.518 | beneficio | +0.081 |
| it-liguria | 972 | 0.726 | 0.775 | +0.049 | +0.037 … +0.061 | 0.429 | 0.481 | beneficio | +0.058 |
| it-lombardia | 605 | 0.799 | 0.812 | +0.013 | +0.010 … +0.016 | 0.582 | 0.625 | beneficio | +0.017 |
| it-marche | 489 | 0.650 | 0.695 | +0.045 | +0.035 … +0.056 | 0.355 | 0.423 | beneficio | +0.071 |
| it-molise | 48 | - | - | - | - | - | - | - | - |
| it-piemonte | 425 | 0.738 | 0.774 | +0.036 | +0.029 … +0.043 | 0.494 | 0.572 | beneficio | +0.044 |
| it-puglia | 110 | 0.607 | 0.598 | -0.009 | -0.025 … +0.003 | 0.400 | 0.409 | nessuno | -0.005 |
| it-sardegna | 228 | 0.587 | 0.646 | +0.058 | +0.045 … +0.072 | 0.333 | 0.417 | beneficio | +0.073 |
| it-sicilia | 434 | 0.695 | 0.766 | +0.071 | +0.058 … +0.085 | 0.507 | 0.606 | beneficio | +0.133 |
| it-toscana | 541 | 0.655 | 0.773 | +0.118 | +0.102 … +0.134 | 0.403 | 0.628 | beneficio | +0.192 |
| it-trentino-alto-adige | 293 | 0.736 | 0.775 | +0.039 | +0.030 … +0.049 | 0.548 | 0.638 | beneficio | +0.052 |
| it-umbria | 165 | 0.603 | 0.687 | +0.084 | +0.069 … +0.103 | 0.370 | 0.473 | beneficio | +0.105 |
| it-valle-d-aosta | 103 | 0.681 | 0.744 | +0.063 | +0.043 … +0.086 | 0.466 | 0.534 | beneficio | +0.103 |
| it-veneto | 397 | 0.767 | 0.780 | +0.013 | +0.010 … +0.017 | 0.521 | 0.544 | beneficio | +0.014 |

## IFFI, per affidabilità dell'inventario

| Regione | Inventario denso | Inventario scarso |
|---|---|---|
| it-abruzzo | -0.007 | -0.003 |
| it-basilicata | +0.001 | +0.000 |
| it-calabria | +0.042 | - |
| it-campania | -0.008 | -0.011 |
| it-emilia-romagna | -0.000 | - |
| it-friuli-venezia-giulia | -0.002 | - |
| it-lazio | -0.003 | -0.006 |
| it-liguria | +0.008 | - |
| it-lombardia | -0.000 | - |
| it-marche | -0.006 | - |
| it-molise | -0.002 | -0.003 |
| it-piemonte | -0.004 | -0.006 |
| it-puglia | -0.002 | -0.002 |
| it-sardegna | - | +0.008 |
| it-sicilia | -0.009 | - |
| it-toscana | -0.003 | +0.001 |
| it-trentino-alto-adige | +0.015 | - |
| it-umbria | -0.001 | -0.003 |
| it-valle-d-aosta | -0.005 | +0.007 |
| it-veneto | -0.008 | - |

## Tre tessere, con la variazione fisica 2021-2024 (IFFI)

Differenza di AUC dal FR di base, con l'intervallo al 95 %.

| Tessera | Celle | Franose | + densità | + variazione | + entrambe |
|---|---|---|---|---|---|
| milano | 10294 | 2186 | -0.001 (-0.002 … -0.000) | -0.000 (-0.000 … +0.000) | -0.001 (-0.002 … -0.000) |
| bologna | 10065 | 5765 | -0.001 (-0.001 … +0.000) | -0.000 (-0.000 … +0.000) | -0.001 (-0.001 … +0.000) |
| daunia | 10235 | 5349 | +0.002 (+0.001 … +0.003) | -0.000 (-0.001 … -0.000) | +0.002 (+0.001 … +0.003) |

## Dove stanno le frane, per pendenza e suolo sigillato

Tabella aggiunta dopo aver visto i risultati: descrive, non decide. Quota di celle con
almeno una frana; «pianura» è una pendenza media sotto 5°.

| Terreno | Quota sigillata | Celle | Frane datate | IFFI |
|---|---|---|---|---|
| pianura | <0.01 | 28491 | 0.11% | 3.5% |
| pianura | 0.01-0.1 | 42528 | 0.31% | 3.8% |
| pianura | 0.1-0.3 | 14432 | 1.23% | 5.0% |
| pianura | 0.3-0.6 | 6124 | 2.78% | 4.6% |
| pianura | >=0.6 | 1279 | 4.85% | 3.7% |
| pendio | <0.01 | 154623 | 0.86% | 62.0% |
| pendio | 0.01-0.1 | 51319 | 6.06% | 72.7% |
| pendio | 0.1-0.3 | 8247 | 14.45% | 66.6% |
| pendio | 0.3-0.6 | 1508 | 24.54% | 55.3% |
| pendio | >=0.6 | 133 | 33.83% | 40.6% |

## Limiti

- Celle 312550: 3603 escluse per tutti i modelli perché la mappa ne copre
  meno dell'80%. Frane datate usate, per fonte: franeitalia 4612, IR 1974, NR 2132.
- Dove la AUC di partenza supera 0.99 il beneficio minimo è impossibile.
- IFFI e le frane datate si censiscono di più vicino a case e strade: un guadagno può
  misurare dove si guarda, non dove frana.
- Una cella senza frana censita non è una cella stabile.
- Il raster 2024 è uscito l'11/06/2026, dopo gli eventi: niente qui dice quando frana.

## Fonti

Generated using European Union's Copernicus Land Monitoring Service information, with
funding by the European Union; dati modificati (media per cella). Frane: ISPRA IFFI
(CC BY-SA 4.0), FraneItalia e e-ITALICA.

## Provenienza

| | |
|---|---|
| generato | 2026-12-26T11:27:43+00:00 |
| commit | `c33cc72d74e9393dafd3bafc2fa8aa32ec4a47db` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `limen soil-landslides` |
| `LIMEN_BACKUP_COPIA` | `<percorso locale>` |
| `LIMEN_DISCO_DATI` | `<percorso locale>` |
| `LIMEN_DOCKER_HOST` | `<percorso locale>` |
| `LIMEN_IRENE` | `0` |
| `LIMEN_REPORTS_DIR` | `<percorso locale>` |
