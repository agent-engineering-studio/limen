# Esercizio del server e apertura: le azioni rimaste

Questo documento raccoglie le voci delle sezioni «Dati ed esercizio del server»
e «Apertura e comunità» dell'epica
[#618](https://github.com/agent-engineering-studio/limen/issues/618). Le issue
di quelle voci sono **tutte chiuse**: il codice c'è. Resta per ciascuna
un'azione fuori dal codice (una decisione, un dato vero, un account) che solo
il curatore o un soggetto esterno può fare. Redatto l'11 dicembre 2026; i
numeri vengono dai file e dai commenti citati, e dove un numero manca si scrive
chi lo deve dare.

## Quadro

| Voce di #618 | Issue | Fatto (PR) | Resta | Chi |
|---|---|---|---|---|
| DTM HR-DTM 5 m v1.3 | #468 (chiusa) | #592, #615 | prima generazione delle tile del rilievo sull'Italia | chi gestisce il server |
| Backup fuori dal server | #490 (chiusa) | #304 (backup), MinIO locale | destinazione fuori dalla macchina | curatore (disco o bucket) |
| Costo di esercizio misurato | #492 (chiusa) | `limen llm-spend`, `spesa_llm` | costo del server, traffico | curatore |
| Agente notturno sulla qualità dei dati | #421 (chiusa) | #582, #583, #585 | issue GitHub automatica | curatore (token) + una PR |
| Installazione guidata | #409 (chiusa) | epica chiusa | niente: la casella di #618 si può spuntare | curatore |
| Limen portabile | #308 (chiusa) | epica chiusa; prova di ripristino in [pubblicazione-vps.md](./pubblicazione-vps.md) §3 | la prova `--ripristina` | curatore |
| DCAT-AP_IT e dati.gov.it | #504 (chiusa) | #563 | release con DOI su Zenodo; un ente che raccolga il catalogo | curatore + un ente |
| Eventi forniti dagli enti | #509 (chiusa) | #562 | il primo elenco vero di un ente | un ente |
| Piano di finanziamento | #512 (chiusa) | #621, #622 | chi riceve i fondi; costo misurato | curatore |
| MCP Events | #371 (chiusa) | #588, #595 | la prova con Event Intelligence | curatore + autore di Event Intelligence |
| Bus factor | #514 | decisione del 13/11/2026: per ora dipende solo dal curatore | — (già spuntata) | — |

## 1. Tile del rilievo sull'Italia (#468)

**Stato.** Adozione di HR-DTM Italia 5 m v1.3 decisa l'11/11/2026 con la PR
#592 (download in `scripts/init_data.sh` e `scripts/load_static_data.sh`, ricalcolo `dem`
automatico). Con la PR #615 le tile del rilievo stanno nell'init, sono servite
su `/rilievo/` e la SPA le cerca a runtime. Il 13/11 il vecchio `HRDTM5m.tif`
(22 GB) è stato cancellato.

**Resta.** La prima generazione sull'Italia intera: ore di calcolo, da lanciare
quando non gira un backtest.

**Come.** Il passo è già in `scripts/load_static_data.sh`, che è l'unica strada
per i dati statici (`CLAUDE.md`): parte quando il DTM c'è e, con il DTM
invariato, non rifà niente.

```bash
scripts/load_static_data.sh            # oppure, solo le tile:
docker exec limen-core limen dem-tiles # Italia intera; --aoi it-puglia per una regione
ls -l "$DATA_ROOT/tiles"/rilievo-*.pmtiles
```

Le tile vanno in `LIMEN_DEM_TILES_DIR` (default `$DATA_ROOT/tiles`), con
l'attribuzione obbligatoria `LIMEN_DEM_ATTRIBUTION` (lo script la imposta per
HR-DTM). Zoom da 5 a 11.

**Fatto quando:** il file `rilievo-*.pmtiles` dell'Italia esiste e la vista
«Rilievo» si accende sulla mappa. **Da verificare** sul server se la generazione
è già avvenuta dopo il 13/11: il repository non lo dice.

**Rischio.** Ore di CPU e disco: farla dopo i backtest in coda, e mai durante
un `load_static_data.sh` già in corso.

## 2. Backup fuori dal server (#490)

**Stato.** Il backup notturno dello stato funziona (#304): ~202 MB in 41 s,
ripristinato e verificato in 62 s (`docs/manual.md`, «Backup and restore»). Finisce sul
MinIO locale (`infra/docker/docker-compose.backup.yml`), cioè sulla stessa
macchina: protegge da un errore o da un database rotto, non da un guasto del
disco. Rimandata su richiesta del curatore; il 13/11 il curatore prepara un
disco esterno.

**Due strade, entrambe solo configurazione:**

**A. Disco esterno sotto il MinIO locale** (quella in preparazione). Nel `.env`:

```dotenv
LIMEN_BACKUP_DIR=/percorso/del/disco/esterno/limen-backup
BACKUP__BUCKET=limen-backup
BACKUP__ENDPOINT_URL=http://minio:9000
BACKUP__ACCESS_KEY_ID=limen-backup
BACKUP__SECRET_ACCESS_KEY=...       # segreto, lo genera installa.sh
LIMEN_MINIO_ROOT_USER=limen-admin
LIMEN_MINIO_ROOT_PASSWORD=...       # segreto
```

Il disco deve essere montato **prima** dell'avvio di MinIO, e allo stesso
percorso a ogni avvio (una riga in `/etc/fstab`): se manca, Docker crea la
cartella sul disco di sistema e il backup torna sulla stessa macchina senza
avvisare. Poi il MinIO locale (avvia MinIO e prepara bucket e utente):
`docker compose $(scripts/env.sh args) -f infra/docker/docker-compose.backup.yml --profile backup up -d --wait minio`,
poi lo stesso compose con `run --rm minio-init`. Le
copie già fatte si spostano copiando la vecchia `LIMEN_BACKUP_DIR` sul disco
con MinIO fermo.

**B. Object Storage S3-compatibile su un'altra infrastruttura** (Aruba, R2, B2,
MinIO su un'altra macchina; mai AWS/Azure/GCP). È la stessa scelta della
pubblicazione su VPS, [pubblicazione-vps.md](./pubblicazione-vps.md) §3, strada A.

**Verifica, per entrambe:**

```bash
docker exec limen-core limen backup        # un backup adesso
docker exec limen-core limen backup list   # deve elencarlo, con la data di adesso
```

e una prova di ripristino su una macchina isolata, mai sul database di
produzione: [pubblicazione-vps.md](./pubblicazione-vps.md) §3. Il job registra
`integration.degraded label=backup.stale` se l'ultimo backup riuscito ha più di
`BACKUP__ETA_MASSIMA_ORE` (36) ore.

**Rischi.** Un disco USB staccato fa saltare il backup in silenzio fino a
`backup.stale`; la passphrase della CA dei sensori (`BACKUP__PASSPHRASE_CA`)
va tenuta anche fuori dal server, altrimenti quella copia non si apre.

**Fatto quando:** un backup notturno riuscito su una destinazione che non è il
disco del server, e un ripristino provato da lì.

## 3. Costo di esercizio misurato (#492)

**Stato.** La spesa dei modelli è misurata: ogni chiamata scrive una riga in
`spesa_llm` (migrazione 083) con il ruolo e il modello che ha risposto, e
`limen llm-spend` dà token e spesa del mese contro
`LLM__ANTHROPIC_BUDGET_MENSILE_USD` (10 $). I dati partono dal 9/11/2026: il
primo mese intero è novembre.

```bash
docker exec limen-lab-agents limen llm-spend
```

I token sono pubblici (`/api/status/llm`, pagina Diagnostica); **i dollari no**:
restano nei log e nella CLI, e non si copiano in issue o documenti pubblici
(`CLAUDE.md`, «One monthly cap on Claude»).

**Resta, dal curatore:**

| Voce | Da dove | Stato |
|---|---|---|
| Costo del server attuale (e della VPS Aruba, se c'è) | fattura o contratto | da chiedere al curatore |
| Traffico in uscita della mappa | pannello del fornitore, o log del proxy | da misurare |
| Costo dell'Object Storage del backup | preventivo Aruba | da chiedere |

Sul traffico: il Caddy del compose oggi **non scrive un log di accesso** (nella
sua configurazione non c'è una direttiva `log`); l'nginx dell'host lo scrive in
`/var/log/nginx/limen.access.log` (`infra/nginx/limen.conf.template`). Se il
server attuale usa Caddy, il traffico si legge dal pannello del fornitore,
oppure si aggiunge il log in una PR.

**Fatto quando:** una tabella mese per mese (server, traffico, modelli) in
[finanziare-limen.md](./finanziare-limen.md) §1, con la data della misura.

## 4. Issue automatica dall'agente sulla qualità dei dati (#421)

**Stato.** La parte deterministica è fatta con la #582 (`limen data-quality` e
il passo notturno); al primo giro ha trovato lo sweep fermo per `land_cover`.
Righe raggruppate con la #583; paragrafo dell'AI (parole, mai numeri) con la
#585. Il job `limen-qualita-dati` gira in `lab-agents` all'ora notturna più tre
(`run_qualita_dati` in `src/limen/lab_agents/jobs.py`). Rimandata alla fine il
13/11: il curatore crea il token.

**Resta.** Aprire (o aggiornare) un'issue su GitHub quando il riepilogo trova
un problema. **Oggi non c'è nessuna impostazione per un token GitHub**:
`Settings` non ha una sezione GitHub e il codice non chiama l'API di GitHub.
Servono:

1. **Dal curatore:** un token *fine-grained* limitato al solo repository
   `agent-engineering-studio/limen`, permesso **Issues: read and write** e
   nient'altro, con una scadenza. Va nel `.env` del server, mai nel
   repository.
2. **Una PR**, con queste regole già scritte negli invarianti:
   - una sezione nuova in `limen.config.settings.Settings` (nomi in inglese,
     per esempio `GITHUB__TOKEN` come `SecretStr` e `GITHUB__REPOSITORY`);
     vuota ⇒ niente issue (fail-closed, come `MCP_ADMIN_TOKEN`);
   - la chiamata passa da `limen.integrations._http` (`fetch_with_retry`);
     GitHub giù ⇒ `integration.degraded`, il riepilogo resta;
   - gira in `lab-agents`, dove sta già il job: è un'uscita del laboratorio,
     non di `limen-core`;
   - una sola issue aperta alla volta per lo stesso problema (cercarla prima
     di aprirne un'altra), con il testo del riepilogo: parole, mai dollari.

**Fatto quando:** un problema trovato di notte produce un'issue, e il giorno
dopo lo stesso problema la aggiorna invece di aprirne una nuova.

## 5. DCAT-AP_IT, DOI su Zenodo, dati.gov.it (#504)

**Stato.** I metadati DCAT-AP_IT del pacchetto rapido sono fatti (PR #563,
`src/limen/data/dcat.py`): un `dcatapit:Dataset` per licenza, una
`dcatapit:Distribution` per file con dimensione e SHA-256, in Turtle
(`catalogo-dcat-ap_it.ttl`). Il pacchetto si costruisce con
`limen static-snapshot package`. **Nessuna release è pubblicata**: `gh release
list` è vuoto all'11/12/2026, e `LIMEN_PACCHETTO_URL` in `env/static-data.env.example` è
vuota.

**Resta.**

1. **Il pacchetto.** Le tre risorse hanno tre licenze che non si mescolano
   (ISPRA CC BY-SA 4.0, OSM ODbL 1.0, il resto CC BY 4.0; la litologia resta
   fuori, `src/limen/data/pacchetto_statico.py`).
2. **Il DOI su Zenodo.** Un record Zenodo ha una sola licenza: servono **tre
   record**, uno per risorsa, o un record per la sola risorsa CC BY se gli
   altri restano asset della release GitHub. L'integrazione GitHub–Zenodo
   archivia il sorgente del repository, non gli asset: i file del pacchetto
   vanno caricati come record di tipo *dataset*. Per avere gli URL di download
   prima di generare i metadati, si riserva il DOI («Reserve DOI») sulla bozza
   del record.
3. **dati.gov.it.** Il portale raccoglie i cataloghi delle pubbliche
   amministrazioni: un progetto privato ci arriva se **un ente** (una Regione,
   un Centro Funzionale, un'università) pubblica il catalogo nel proprio
   portale o lo segnala. Da trovare: è un contatto del curatore.

**Passi:**

```bash
# sul server, con il database pieno
docker exec limen-core limen static-snapshot package \
  --output /percorso/pacchetto \
  --base-url https://zenodo.org/records/<id>/files     # URL dei file sul record riservato
```

Poi: controllo del Turtle con il validatore semantico di AgID (`dcat.py` dice
che è il formato che accetta), caricamento dei file sul record, pubblicazione,
e `LIMEN_PACCHETTO_URL` in `env/static-data.env.example` verso il `manifest.json` pubblicato,
così `nuovo_host.sh --da-zero` lo usa (riga «pacchetto rapido» dello script).

**Chi:** curatore (account Zenodo, release), un ente (dati.gov.it).
**Fatto quando:** un DOI risolve al pacchetto e un portale pubblico ne
raccoglie i metadati.

## 6. Il primo elenco di eventi di un ente (#509)

**Stato.** Formato aperto e import fatti (PR #562): `limen import-events FILE
--authority «Nome» --license «Licenza»`, CSV (virgola o punto e virgola) o
GeoJSON di punti, una riga per evento, formato in
[guida/partecipare.md](./guida/partecipare.md) («Il formato del file degli
eventi») con un [file di esempio](./guida/eventi-ente-esempio.csv). L'import è
idempotente (impronta in `dataset_versions`) e un file con un errore non scrive
niente.

**Resta.** Un elenco vero di un ente: interventi di Protezione civile, frane
rilevate dai tecnici, aree allagate viste a terra, con la licenza dichiarata.

**Passi, quando arriva:**

```bash
docker exec limen-core limen import-events /percorso/file.csv \
  --authority "Nome dell'ente" --license "CC BY 4.0"
docker exec limen-core limen verifications-report
```

Gli eventi entrano in `verifiche_eventi` (e le frane anche in
`landslide_events`, `source = 'ente'`); un evento più vecchio dello storico
delle previsioni resta `non_verificabile`, ma una frana entra comunque nel
truth set del backtest.

**Chi:** un ente lo fornisce; il curatore lo chiede (la richiesta può citare
[finanziare-limen.md](./finanziare-limen.md), voce 2, dove «almeno un elenco di
un ente importato con la sua licenza» è un indicatore).
**Fatto quando:** un elenco importato, con la licenza nel campo `fonti`.

## 7. Chi riceve i fondi (#512)

**Stato.** Bozza [finanziare-limen.md](./finanziare-limen.md) (IT+EN) con la
PR #621; link da README e `FUNDING.yml` con la #622. La sezione 5 «Chi riceve i
fondi» dice ancora «da completare dal curatore».

**Resta.** La scelta del soggetto: è la decisione 3 dell'[ADR
0002](./adr/0002-account-e-contributi.md) (Open Collective Europe come fiscal
host, oppure un'associazione del Terzo Settore iscritta al RUNTS), da prendere
con un commercialista. E il costo misurato, sezione 3 qui sopra.

**Fatto quando:** la sezione 5 di `finanziare-limen.md` e
`finanziare-limen.en.md` nomina il soggetto, e la sezione 1 ha il costo
misurato.

## 8. La prova di MCP Events con Event Intelligence (#371)

**Stato.** L'estensione sperimentale MCP Events è sul server `limen-ops`
(PR #588, `src/limen/mcp/eventi.py`): `events/list` e `events/poll`, solo
poll, dietro `MCP__EVENTI` (spenta di default, perché la specifica è una
bozza). Quattro eventi, da tabelle esistenti: `limen.alert.dispatched`,
`limen.risk.class_changed`, `limen.source.unmeasured`,
`limen.forecast.escalated` (quest'ultimo con la PR #595, storia da
`risk_assessments`, nessuna tabella nuova).

**Resta.** La prova con [Event
Intelligence](https://github.com/sarooo17/event-intelligence) (runtime Node,
pre-v1), proposta dal suo autore.

**Passi**, su una macchina di prova o in locale, **mai nel percorso delle
allerte**:

```bash
# nel .env
LIMEN_AGENTI=1          # avvia il container mcp
MCP__EVENTI=true
make up
# limen-ops risponde su http://127.0.0.1:8766/mcp (loopback, LIMEN_MCP_BIND)
```

Poi si punta Event Intelligence a quell'indirizzo, si chiede `events/list`
(quattro nomi) e si fa `events/poll` con il cursore su `limen.risk.class_changed`
attraverso almeno uno sweep orario. Da annotare nella #371: versione di Event
Intelligence, versione della bozza, eventi ricevuti, cursori, errori.

**Rischi.** La specifica può cambiare: il file `mcp/eventi.py` si butta senza
toccare altro. Esporre `limen-ops` fuori dal loopback vuole TLS davanti e una
credenziale (vedi [opendecision.md](./opendecision.md) §4, stesso problema).

**Chi:** curatore, con l'autore di Event Intelligence.
**Fatto quando:** un evento di Limen arriva a Event Intelligence e il resoconto
è nella #371.

## Collegamenti

- [pubblicazione-vps.md](./pubblicazione-vps.md),
  [adr/0002-account-e-contributi.md](./adr/0002-account-e-contributi.md),
  [opendecision.md](./opendecision.md)
- [runbook.md](./runbook.md), [deployment.md](./deployment.md),
  [finanziare-limen.md](./finanziare-limen.md),
  [analisi-costi-cloud.md](./analisi-costi-cloud.md)
- `scripts/load_static_data.sh`, `infra/docker/docker-compose.backup.yml`,
  `env/backup.env.example`, `env/ai.env.example`, `env/agents.env.example`
