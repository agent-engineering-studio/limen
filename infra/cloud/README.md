# Limen sui cloud pubblici

Il target di produzione di Limen è un **VPS con Docker** (vedi
[«Installing on a server»](../../docs/manual.md#installing-on-a-server) nel manuale). Questa cartella raccoglie, un provider per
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
2. **Si copia tutto, non si ricalcola niente.** Il database con un dump
   completo (`limen backup` senza esclusioni sul server di origine, `limen
   restore` sul cloud: sha256 e righe di ogni tabella dal manifest); i file
   dei container (la `DATA_ROOT` e l'object store) con una sincronizzazione
   incrementale, montati sul cloud agli stessi percorsi.
3. **Gli invarianti del compose restano veri**: worker a una replica con lo
   scheduler, API senza scheduler, database senza IP pubblico, un solo
   ingresso HTTPS, backup notturno su storage separato. Open-Meteo per ora
   non si porta: Limen la sta togliendo dalle dipendenze.
4. **Script numerati e rieseguibili**: `00-prerequisiti`, `01-esporta`,
   `02-infrastruttura`, `03-copia-dati`, `04-ripristina`, `05-avvia`,
   `06-verifica`, `99-elimina`, tutti lanciati dal server di origine.
   L'infrastruttura è dichiarativa (Bicep su
   Azure; Terraform o CloudFormation altrove), in due fasi: prima senza app,
   per il ripristino, poi con le app.
5. **Un README con architettura e costi**: prezzi di listino con fonte e data,
   una stima tipica e una massima, le leve per risparmiare, e cosa non viene
   portato.

Il passo `01-esporta.sh` e l'adattamento dei ruoli (`azure/scripts/ruoli_azure.py`)
valgono quasi uguali anche su AWS RDS e Cloud SQL, dove l'amministratore non
è superuser. Un provider nuovo parte da lì.
