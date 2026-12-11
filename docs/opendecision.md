# Limen come situation room di OpenDecision: cosa resta

Le voci spostate nell'epica [#618](https://github.com/agent-engineering-studio/limen/issues/618)
dalla #768 (chiusa l'8/12/2026). Redatto l'11 dicembre 2026. Il riferimento
tecnico dell'interfaccia è [api.md](./api.md), «Situazione di un comune, una
cella o una regione»; il protocollo è quello delle applicazioni di OpenDecision,
versione 1.1 (`docs/protocollo-applicazioni.md` nel repository
[open-decision](https://github.com/agent-engineering-studio/open-decision)).

Limen in OpenDecision **porta prove con fonte e data, non decide e non allerta**.
Ogni testo che esce da qui lo dice: `status: Exercise` nel CAP, l'avviso degli
ambiti («per le allerte fanno fede la Protezione Civile e i Centri Funzionali
regionali») e la nota di `config/cap.yaml`.

## Stato delle voci

| Voce (da #768) | Stato | Dove |
|---|---|---|
| Feed `limen.situation`, `/api/situation/{istat}`, `tool_situation`, i quattro strumenti del protocollo dietro `OPENDECISION__MCP_TOOLS` | **fatto**, PR #957 | `src/limen/core/situation.py`, `src/limen/core/opendecision.py` |
| Oggetti cella e regione, azione CAP in `on_decision` | **fatto**, PR #1019 (feed 1.1) | `/api/situation/cell/…`, `/aoi/…`, `/cap/…`; `docs/contracts/situation-1.1.schema.json` |
| Pulsante «Apri in OpenDecision» nel dossier del workspace (#847) | **fatto**, PR #1005 (commit `17cc326`) | `frontend/src/components/WorkspacePage.tsx`, visibile solo con `OPENDECISION__PUBLIC_URL` |
| Riga di `CLAUDE.md` che conta i `tool_*` | **fatto**: restano 24, e dalla PR #1019 un test lo controlla (`tests/unit/test_mcp_server.py`) | — |
| Prova di accettazione contro un OpenDecision locale | da fare | [§1](#1-prova-di-accettazione-contro-un-opendecision-locale) |
| Ambiti e criteri validati con la protezione civile | da fare | [§2](#2-ambiti-criteri-e-cap-da-validare), lettera in [lettere/2026-12-richiesta-validazione-dpc.md](./lettere/2026-12-richiesta-validazione-dpc.md) |
| Credenziale o servizio separato per l'endpoint MCP | da decidere | [§3](#3-credenziale-o-servizio-separato-per-lendpoint-mcp) |
| Copiare `protocol.py` quando OpenDecision avrà una licenza compatibile con EUPL | bloccato: OpenDecision non ha una licenza | [§4](#4-copiare-protocolpy) |

## 1. Prova di accettazione contro un OpenDecision locale

Obiettivo: una decisione vera in OpenDecision che chiede a Limen le prove su un
comune, una cella e una regione, firma, riceve il collegamento e il CAP, e
legge l'esito. Su una macchina di prova, **mai** con le allerte di produzione.

### Limen

Nel `.env`:

```dotenv
LIMEN_AGENTI=1                       # avvia il container mcp (limen-ops su :8766)
OPENDECISION__MCP_TOOLS=true         # i quattro strumenti del protocollo
OPENDECISION__APP_ID=limen           # lo stesso --id della registrazione
OPENDECISION__PUBLIC_URL=http://127.0.0.1:<porta della SPA di OpenDecision>
```

`make up`, poi controllare il feed, un oggetto per tipo (sostituire con un
comune, una cella e una regione dell'istanza; nella cella il `|` va codificato
come `%7C`):

```bash
curl -s http://127.0.0.1:8080/api/situation/schema | head -c 300
curl -s http://127.0.0.1:8080/api/situation/<codice ISTAT a sei cifre>
curl -s "http://127.0.0.1:8080/api/situation/cell/<aoi>%7C<riga>%7C<colonna>"
curl -s http://127.0.0.1:8080/api/situation/aoi/<aoi>
curl -s http://127.0.0.1:8080/api/situation/cap/comune/<codice ISTAT>
```

Atteso: `format` `limen.situation`, `version` `1.1`; un pericolo senza dato con
`measured=false` e classe `null`, mai la classe più bassa; nel CAP `status`
`Exercise` e, per il non misurato, urgenza, gravità e certezza `Unknown`.

### OpenDecision

Dal suo repository (guida tecnica, sezione «Applicazioni»; protocollo §7-8):

- l'indirizzo MCP dev'essere `https`, oppure `http` solo verso `localhost`,
  `127.0.0.1`, `::1` o un nome senza punto;
- con l'API di OpenDecision sull'host:
  `uv run opendecision-store app register --id limen --name "Limen" --mcp-url http://127.0.0.1:8766/mcp`;
- con OpenDecision in Docker, il container non vede il loopback dell'host:
  attaccarlo alla rete `limen_default` e registrare `http://mcp:8766/mcp`
  (`make app-register ID=limen NAME="Limen" URL=http://mcp:8766/mcp`);
- `register` stampa la chiave di servizio una sola volta: non serve a questa
  prova (Limen non chiama OpenDecision), ma non va mai scritta nel repository;
- attivare l'applicazione nello spazio (`PUT
  /api/spaces/<id>/applications/limen`).

### I passi da verificare

| # | Passo | Atteso |
|---|---|---|
| 1 | OpenDecision chiama `describe_application` | `profile` `situation_room`, quattro ambiti (`frane`, `alluvioni`, `incendi`, `multirischio`), quattro criteri e tre controlli per ambito |
| 2 | Una decisione nell'ambito `frane` su un comune; `gather_evidence` | prove con `source_label`, `source_url` e `measured_at`; «cose non note» per ciò che manca; nessuna prova scartata da OpenDecision (`discarded` = 0) |
| 3 | Lo stesso con `kind` `cell` e `aoi` | come 2; per cella e regione allerta DPC, esposizione ed eventi verificati compaiono fra le «cose non note», perché si leggono per comune |
| 4 | Un pericolo non misurato nell'oggetto | compare fra le «cose non note», mai come «classe bassa» |
| 5 | Firma della decisione; `on_decision` | due azioni: il link alla pagina dell'oggetto e quello al suo CAP; Limen non scrive niente (nessuna riga nuova nel database, nessun invio) |
| 6 | `report_outcome` su un comune | eventi verificati prima e dopo la firma, su finestre uguali, come proposta |
| 7 | Il pulsante «Apri in OpenDecision» nel dossier del comune | apre OpenDecision su quel comune |
| 8 | Tempi | ogni chiamata entro `OD_APP_TIMEOUT` (10 s di default in OpenDecision); `gather_evidence` automatico entro `OD_RESEARCH_TIMEOUT` (120 s) |

**Go:** tutti gli otto passi come atteso, con i log di entrambi i lati e la
versione di Limen e di OpenDecision annotati in un commento sull'epica. **No-go:**
una prova scartata da OpenDecision, un numero che non è nella situazione, o una
scrittura di Limen.

## 2. Ambiti, criteri e CAP da validare

Sono scelte di presentazione scritte da Limen, non calibrazioni: vanno lette da
chi fa protezione civile. La lettera in
[lettere/2026-12-richiesta-validazione-dpc.md](./lettere/2026-12-richiesta-validazione-dpc.md)
le porta al Dipartimento della Protezione Civile.

**Ambiti** (`DOMAINS` in `src/limen/core/opendecision.py`): `frane`,
`alluvioni`, `incendi`, `multirischio`, ciascuno con un esempio di domanda
(«Chiudiamo la strada sotto il versante di [comune] nei prossimi giorni?»,
«Teniamo aperto il sottopasso di [comune] con le piogge previste?»,
«Autorizziamo gli abbruciamenti agricoli a [comune] questa settimana?»,
«Confermiamo l'evento all'aperto di [comune] per sabato?»).

**Criteri**, uguali per tutti gli ambiti: `esposizione`, `urgenza-72h`,
`reversibilita`, `dati-mancanti`.

**Controlli non compensabili**: `allerta-ufficiale` (la scelta ignora
un'allerta ufficiale in corso?), `non-misurato` (tratta come tranquilla una
zona non misurata?), `stima-come-allerta` (presenta la stima di Limen come
un'allerta ufficiale?).

**CAP della situazione** (`config/cap.yaml`, blocco `situazione`), un `info`
per pericolo:

| Classe di Limen | urgency | severity | certainty |
|---|---|---|---|
| None, Low | Future | Minor | Unlikely |
| Moderate | Expected | Minor | Possible |
| High | Expected | Moderate | Possible |
| VeryHigh | Expected | Severe | Likely |
| non misurato | Unknown | Unknown | Unknown |

`status` è sempre `Exercise` (lo schema del file vieta `Actual`); per una
regione oltre la metà di celle senza dato (`quota_non_misurata_max: 0.5`) il
pericolo esce non misurato. Categorie: `Geo` (frana), `Met` (alluvione), `Fire`
(incendio); l'alluvione porta l'attribuzione Copernicus e «non è un avviso di
piena».

**Chi decide:** il curatore cambia ambiti, criteri e mappatura dopo la
risposta; la mappatura sta nello YAML, quindi cambiarla non tocca il codice.
**Fatto quando:** la risposta è archiviata nell'epica e le eventuali modifiche
sono in una PR.

## 3. Credenziale o servizio separato per l'endpoint MCP

**Oggi.** `limen-ops` (container `mcp`, `limen mcp-serve`, trasporto HTTP su
:8766) non controlla credenziali sul trasporto: è protetto dal bind sul
loopback (`LIMEN_MCP_BIND`, default `127.0.0.1`). Solo gli strumenti che
scrivono chiedono `MCP_ADMIN_TOKEN`. OpenDecision sa mandare una credenziale
(`--mcp-token-env`, inviata come `Authorization: Bearer`), ma Limen oggi la
ignora. Per un OpenDecision su un'altra macchina l'endpoint va esposto, e
allora serve una credenziale.

| Opzione | Cosa | Pro | Contro |
|---|---|---|---|
| **A. Controllo del Bearer nel proxy** | una rotta di Caddy verso `mcp:8766` che accetta solo un header `Authorization` uguale a un segreto del `.env` | solo configurazione; TLS già lì | il segreto nel Caddyfile del compose; vale per tutti gli strumenti di `limen-ops`, non solo per OpenDecision |
| **B. Credenziale in Limen** | una nuova impostazione (per esempio `OPENDECISION__MCP_TOKEN`, `SecretStr`, vuota ⇒ strumenti del protocollo spenti, fail-closed) controllata da `limen mcp-serve` | il controllo vive col codice e si testa | una PR; **non** deve riusare `MCP_ADMIN_TOKEN` (stessa regola dei token del laboratorio: abilitare l'uno non abilita l'altro) |
| **C. Servizio separato** | un secondo container MCP con solo i quattro strumenti del protocollo e `tool_situation`, su una porta sua | superficie minima esposta; si spegne senza toccare `limen-ops` | un servizio in più nel compose, con il suo bind `LIMEN_*_BIND` sul loopback e il suo healthcheck |

Raccomandazione del documento, non decisione: **C con la credenziale di B**,
perché OpenDecision chiama solo quattro strumenti e non ha bisogno degli altri.

**Chi decide:** curatore. **Fatto quando:** un OpenDecision su un'altra macchina
chiama Limen in https con una credenziale, e senza la credenziale riceve un
rifiuto.

## 4. Copiare `protocol.py`

**Oggi.** Il protocollo dice che `packages/api/src/opendecision_api/applications/protocol.py`
si può copiare nell'applicazione così com'è. Limen non lo fa: OpenDecision non
ha una licenza (GitHub non ne riporta una all'11/12/2026), e un modulo senza
licenza non entra in un codice EUPL-1.2. I modelli in
`src/limen/core/opendecision.py` riscrivono i limiti documentati, e i test
controllano che le risposte li rispettino.

**Quando OpenDecision pubblica una licenza:**

1. controllare che sia compatibile con EUPL-1.2 (le permissive come MIT,
   BSD, Apache-2.0 si possono includere; per una copyleft serve che sia nella
   lista di compatibilità dell'EUPL);
2. copiare il modulo in `src/limen/core/` con l'intestazione di copyright e
   licenza originale (importa solo la libreria standard e pydantic);
3. sostituire i modelli riscritti in `opendecision.py` con quelli del modulo,
   tenendo i test di Limen: devono passare senza cambiare;
4. annotare la versione del protocollo copiata, e chi la aggiorna quando
   OpenDecision passa a una 1.x nuova.

**Chi:** il curatore (è anche il titolare di OpenDecision) sceglie la licenza;
la copia è una PR.

## Collegamenti

- [api.md](./api.md), [architecture.md](./architecture.md),
  [book/19-architettura-agentica.md](./book/19-architettura-agentica.md)
- `src/limen/core/situation.py`, `src/limen/core/opendecision.py`,
  `src/limen/core/standard/cap.py`, `src/limen/config/cap.yaml`,
  `src/limen/mcp/server.py`
- `docs/contracts/situation-1.0.schema.json`, `docs/contracts/situation-1.1.schema.json`
- Issue: #618, #768, #957, #1019, #847
