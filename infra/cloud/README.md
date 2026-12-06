# Limen sui cloud pubblici

Il target di produzione di Limen è un **VPS con Docker** (vedi «Installing on a
server» nel README principale). Questa cartella raccoglie, un provider per
sottocartella, gli script per portare un'istanza che gira su servizi gestiti
di un cloud pubblico, senza cambiare il codice applicativo.

| Provider | Cartella | Stato | Architettura |
|---|---|---|---|
| Microsoft Azure | [`azure/`](./azure/README.md) | pronto | Container Apps + PostgreSQL Flexible Server + Azure Files |
| Amazon Web Services | `aws/` | da fare | — |
| Google Cloud | `gcp/` | da fare | — |

## Le regole comuni a ogni provider

Un provider nuovo segue lo schema di `azure/`, così le cartelle restano
confrontabili:

1. **Nessuna modifica all'applicazione.** Stesse immagini GHCR, con lo stesso
   tag `sha-<commit>` dell'origine. Nessun SDK del provider nel codice: lo
   storage è una share montata con `OBJECT_STORE__BACKEND=filesystem` (o un
   endpoint S3-compatibile via `OBJECT_STORE__ENDPOINT_URL`).
2. **Lo stato si sposta con il backup di Limen** (`limen backup` con store su
   filesystem sul server di origine, `limen restore` sul cloud): verifica
   sha256 e righe del manifest. Ciò che il backup esclude si ricalcola.
3. **Gli invarianti del compose restano veri**: worker a una replica con lo
   scheduler, API senza scheduler, database senza IP pubblico, un solo
   ingresso HTTPS, backup notturno su storage separato, Open-Meteo propria.
4. **Script numerati e rieseguibili**: `00-prerequisiti`, `01-esporta`,
   `02-infrastruttura`, `03-ripristina`, `04-avvia`, `05-verifica`,
   `06-dati-statici`, `99-elimina`. L'infrastruttura è dichiarativa (Bicep su
   Azure; Terraform o CloudFormation altrove), in due fasi: prima senza app,
   per il ripristino, poi con le app.
5. **Un README con architettura e costi**: prezzi di listino con fonte e data,
   una stima tipica e una massima, le leve per risparmiare, e cosa non viene
   portato.

Il passo `01-esporta.sh` e l'adattamento dei ruoli (`azure/scripts/ruoli_azure.py`)
valgono quasi uguali anche su AWS RDS e Cloud SQL, dove l'amministratore non
è superuser. Un provider nuovo parte da lì.
