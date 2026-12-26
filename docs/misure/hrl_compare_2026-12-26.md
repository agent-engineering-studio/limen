# HRL Imperviousness 2021 e 2024 sui campioni (#1060)

Sola misura: nessun dato della mappa cambia. Quote in percentuale della cella
da 1 km, copertura minima 0.8, variazioni in punti percentuali.

Una tessera è un quadrato di 100 km: comprende anche i territori vicini.

| Tessera | Celle misurate | 2021 | 2024 | Differenza | Variazione fisica | Variazione tecnica | Non spiegata | 10 m contro 100 m, scarto medio |
|---|---|---|---|---|---|---|---|---|
| milano | 10000/10000 | 9.005 | 8.921 | -0.084 | +0.07 | -0.101 | -0.053 | 0.013 |
| bologna | 9999/10000 | 4.017 | 3.979 | -0.038 | +0.039 | -0.049 | -0.027 | 0.011 |
| daunia | 10000/10000 | 2.126 | 2.064 | -0.062 | +0.014 | -0.06 | -0.016 | 0.01 |

«Non spiegata» è la differenza che i due strati di variazione non coprono.

| Tessera | Crescita fisica di almeno 1 punto | Calo fisico | Celle salite per differenza | Celle scese per differenza | Affidabilità media del suolo sigillato | Quota sotto 70 |
|---|---|---|---|---|---|---|
| milano | 117 | 0 | 120 | 158 | 78.1 | 0.309 |
| bologna | 61 | 0 | 62 | 54 | 77.4 | 0.31 |
| daunia | 16 | 0 | 17 | 19 | 76.1 | 0.357 |

## Confronto con ISPRA per comune

Il suolo consumato ISPRA conta anche cantieri, cave e sterrati: ci si aspetta lo
stesso ordine fra comuni, non lo stesso valore. L'accordo riguarda i livelli, non
il cambiamento fra i due anni. Quota ISPRA di un anno: quota 2025 per ettari
dell'anno diviso ettari 2025. Confini comunali ISTAT del 1° gennaio 2023.

| Tessera | Comuni interi | Senza dato ISPRA | Ordine 2021 (Spearman) | Ordine 2024 | ISPRA 2024 | HRL 2024 |
|---|---|---|---|---|---|---|
| milano | 542 | 1 | 0.98 | 0.98 | 16.18 | 10.36 |
| bologna | 91 | 0 | 0.989 | 0.989 | 8.89 | 4.64 |
| daunia | 192 | 0 | 0.954 | 0.949 | 6.08 | 2.29 |

| Comune | ISPRA 2024 | HRL 2021 | HRL 2024 |
|---|---|---|---|
| Sesto San Giovanni | 69.2 | 52.5 | 52.1 |
| Corsico | 65.8 | 57.8 | 57.5 |
| Cusano Milanino | 65.7 | 50.0 | 49.7 |
| Bologna | 34.3 | 26.0 | 25.7 |
| Prato | 33.4 | 23.7 | 23.6 |
| Casalecchio di Reno | 32.0 | 21.8 | 21.6 |
| Airola | 20.6 | 11.9 | 11.4 |
| Campobasso | 20.1 | 12.8 | 12.6 |
| Montesarchio | 18.8 | 9.5 | 9.1 |

## Fonti

Generated using European Union's Copernicus Land Monitoring Service information,
with funding by the European Union; dati modificati (medie per cella e per comune):

- CLMS_HRLNVLCC_IMD_S2021_R100m_…_03035_V01_R02: <https://doi.org/10.2909/569736fc-5b1b-4df0-8742-f4098640e1fb>
- CLMS_NVLCC_IMD_S2024_R100m_…_03035_V01_R01: <https://doi.org/10.2909/982010c7-1efa-441f-a758-7ecb20bdaac4>
- CLMS_NVLCC_IMDC_C2021-2024_R100m_…_03035_V01_R01: <https://doi.org/10.2909/903ca546-46ff-4452-8ea1-61b5480c2730>
- CLMS_NVLCC_IMDCS_C2021-2024_R100m_…_03035_V01_R01: <https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness/imperviousness-change-2021-2024>
- CLMS_NVLCC_IMD_S2024_R10m_…_03035_V01_R01 e CLMS_NVLCC_IMDCL_S2024_R10m_…_03035_V01_R01: <https://doi.org/10.2909/f0bcb6f0-d775-4218-bec1-13adea01ff8f>
- ISPRA/SNPA, Consumo di suolo, edizione 2026 (CC BY 4.0): <https://www.snpambiente.it/wp-content/uploads/2026/10/consumo_suolo_2026_dati_principali-1.xlsx>,
  CSV derivato SHA-256 `312f1e7992a799f41ccdc699a36c335ca04ceaa212eb13ccac25ea66869510d5`

## Provenienza

| | |
|---|---|
| generato | 2026-12-26T09:04:23+00:00 |
| commit | `24a9a53728b670434e9a352127dcaff435ecfe0c` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `main.py hrl-compare` |
| `LIMEN_HRL_ISPRA` | `<percorso locale>` |
| `LIMEN_REPORTS_DIR` | `<percorso locale>` |
