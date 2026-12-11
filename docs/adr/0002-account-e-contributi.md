# ADR 0002 — Account e contributi

- **Stato:** proposta (11 dicembre 2026). Diventa «accettata» quando il
  curatore ha scelto un'opzione per ciascuna delle cinque decisioni sotto.
- **Contesto:** epica [#618](https://github.com/agent-engineering-studio/limen/issues/618),
  sezione «Account e contributi»; decisione del curatore del 25/11/2026. Riapre
  l'epica #69 (autenticazione rimossa, chiusa).
- **Collegati:** [finanziare-limen.md](../finanziare-limen.md) §5 «Chi riceve i
  fondi» (#512), [ADR 0001](./0001-autonomia-meteo.md) (licenza dei dati
  meteo), [pubblicazione-vps.md](../pubblicazione-vps.md).

Le ADR stanno in `docs/adr/NNNN-titolo.md`, una per decisione, e non si
riscrivono: una decisione cambiata è una ADR nuova che sostituisce la vecchia.

## Contesto

Il 25/11/2026 il curatore ha deciso che **servono gli account**: chi
contribuisce di più riceve servizi diversi e superiori, per esempio un
ricercatore rispetto a un utente qualunque.

Oggi Limen non ha utenti. L'epica #69 ha tolto l'autenticazione (migrazione
`045_drop_auth.sql`: niente tabelle `users`, `sessions`, `auth_codes`), e
`CLAUDE.md` lo fissa in due invarianti:

- «Frontend = Vite (no Next.js), and **no user auth**»;
- «The install token is not a login»: `INSTALLAZIONE__TOKEN` è un segreto
  condiviso, «no users, no sessions».

Le azioni privilegiate di oggi passano da segreti di servizio, non da persone:
`MCP_ADMIN_TOKEN`, `LAB__ADMIN_TOKEN`, `INSTALLAZIONE__TOKEN`. Le uniche
scritture pubbliche sono `POST /api/contributi`, `POST
/api/sensori/registrazione`, `POST /api/installazione/*` e `POST /a2a`.

**Questa ADR non cambia `CLAUDE.md`.** Le due righe si cambiano nella PR che
introduce gli account, insieme al codice, e non prima: finché quella PR non è
unita gli invarianti valgono come sono scritti.

## Principi (fissati dal curatore il 25/11/2026)

1. La mappa pubblica e la classe di pericolo restano **gratuite e senza
   account**.
2. Un'informazione di sicurezza **non si mette mai** dietro un contributo:
   classi di pericolo, «non misurato», allerte per comune, CAP della
   situazione, avvisi Telegram per comune restano pubblici.
3. Limen resta **EUPL-1.2** e installabile da chiunque: gli account sono una
   funzione dell'istanza pubblica, non un requisito del software. Un'istanza
   senza account deve funzionare come oggi.

Da questi principi segue un vincolo tecnico: **nessun endpoint che oggi
risponde senza credenziali può cominciare a chiederle**. Gli account aggiungono
quote più alte e servizi nuovi; non tolgono niente a chi non ne ha uno.

## Le cinque decisioni

### 1. Identità

| Opzione | Dati | Costo | Regola «niente cloud provider» | Note |
|---|---|---|---|---|
| **A. Clerk** (servizio esterno) | da verificare dove risiedono e con quale accordo sul trattamento | per utente attivo, listino da chiedere | Clerk non è AWS/Azure/GCP, ma è un SaaS esterno: l'identità degli utenti esce dalla VPS. Va deciso esplicitamente se la regola lo copre | Integrazione rapida in React; OpenDecision usa già Clerk (OIDC) per le sue persone |
| **B. Keycloak** in un container | sulla VPS | nessuna licenza (Apache-2.0); RAM da misurare | rispettata | Il più completo (OIDC, SAML, SPID via plugin di terzi da valutare); il più pesante in memoria, su una VPS da 16 GB |
| **C. Authentik o Zitadel** in un container | sulla VPS | licenze da verificare al momento della scelta | rispettata | Più leggeri di Keycloak; edizioni enterprise separate da valutare |
| **D. Link via email**, scritto in Limen | sulla VPS, tabella propria | solo l'invio delle email (SMTP già usato dal canale `email`) | rispettata | Il più piccolo; nessun OIDC per terzi; sessioni e revoca da scrivere e mantenere |

Pesano: dati in UE, costo per utente, la regola «niente cloud provider»
(`CLAUDE.md`, «Deployment context») e la memoria del server (la VPS prevista
ha 16 GB, [pubblicazione-vps.md](../pubblicazione-vps.md) §1).

**Chi decide:** curatore. **Da sapere prima:** RAM misurata di B o C sulla VPS;
listino e sede dei dati di A.

### 2. Tagli e servizi

Livelli proposti nell'epica: utente, sostenitore, professionista, ricercatore,
ente. Per ciascuno vanno fissati:

| Voce | Utente (senza account) | Sostenitore | Professionista | Ricercatore | Ente |
|---|---|---|---|---|---|
| Mappa, classi, allerte, CAP, situazione | sì | sì | sì | sì | sì |
| Quota API REST | quella di oggi | da decidere | da decidere | da decidere | da decidere |
| Quota MCP (`limen-ops`) | quella di oggi | da decidere | da decidere | da decidere | da decidere |
| Luoghi seguiti | — (Telegram per comune resta pubblico) | da decidere | da decidere | da decidere | da decidere |
| Export in blocco | no | da decidere | da decidere | sì (proposta) | da decidere |
| Archivio storico | no | no | da decidere | sì (proposta) | da decidere |
| Report di misura | pubblici in `docs/misure/` | — | — | da decidere | da decidere |

Regola: una cella della colonna «Utente» non diventa mai «no» per una cosa
che oggi è pubblica (principio 2).

**Chi decide:** curatore.

### 3. Soggetto che incassa

| Opzione | Che cos'è | Pro | Contro |
|---|---|---|---|
| **A. Open Collective Europe** come fiscal host | un ente che riceve i fondi per conto del progetto e ne pubblica i conti | niente soggetto da costituire; trasparenza dei conti già pronta | commissioni e condizioni da verificare; non dà il 5 per mille |
| **B. Associazione del Terzo Settore** iscritta al RUNTS | un ente italiano costituito per il progetto | accesso al 5 per mille e ai bandi per enti non profit (vedi `docs/analisi-costi-cloud.md` §5, punto 6) | costituzione, statuto, bilanci, organi: costi e tempo da stimare |

**Da verificare con un commercialista**, prima di scegliere: con servizi in
cambio il contributo diventa un **corrispettivo**, con IVA e fattura
elettronica; per un ETS cambia il regime delle attività commerciali.

**Chi decide:** curatore, dopo il parere del commercialista. Questa scelta
completa anche la sezione «Chi riceve i fondi» di
[finanziare-limen.md](../finanziare-limen.md) (#512).

### 4. Pagamenti

| Opzione | Note |
|---|---|
| **A. Stripe** | carta e SEPA; un processore di pagamento, non un cloud provider; i dati di pagamento restano a Stripe, Limen tiene solo lo stato dell'abbonamento |
| **B. La piattaforma del fiscal host** | solo con la decisione 3A; Limen legge lo stato del contributo dalla piattaforma |

In entrambi i casi la **fattura elettronica SdI** va prevista se il contributo
è un corrispettivo (decisione 3). Nessun dato di carta entra mai nel database
di Limen.

**Chi decide:** curatore, insieme alla decisione 3.

### 5. Licenze dei dati

I servizi riservati ai contributori sono **uso commerciale** delle fonti. Da
controllare fonte per fonte, prima di vendere qualcosa:

| Fonte | Licenza nota | Problema |
|---|---|---|
| API pubblica di Open-Meteo | solo uso non commerciale (ADR 0001) | Con `OPENMETEO__PROFILE=autonomous` previsione, archivio, portate e onde vengono dall'istanza propria (dati CC BY 4.0). Restano sull'API pubblica le corse passate e le previsioni storiche (`OPENMETEO__PREVIOUS_RUNS_URL`, `__HISTORICAL_FORECAST_URL`): per un servizio a pagamento serve il piano commerciale di Open-Meteo, oppure quei dati restano fuori dai servizi riservati |
| ISPRA (IFFI, PAI, mosaico idraulico) | CC BY-SA 4.0 | Lo share-alike vale anche per i derivati venduti |
| OpenStreetMap | ODbL 1.0 | Database derivati sotto ODbL |
| Carta geolitologica MASE | CC BY 4.0 per il servizio, ma «soli fini istituzionali» nelle note legali | Dubbio aperto (lettera in [lettere/2026-11-richiesta-licenza-mase.md](../lettere/2026-11-richiesta-licenza-mase.md)); oggi non si ridistribuisce |
| Radar DPC | CC BY-SA 4.0 | Share-alike |
| Copernicus (EMS, GloFAS, CLMS) | licenza Copernicus | Attribuzione obbligatoria, già presente |

**Chi decide:** curatore; per i casi dubbi, il titolare della fonte.

## Piano di costruzione, dopo le decisioni

Una PR per voce, ciascuna con «Parte di #618».

1. **Schema account e livelli**: una migrazione nuova (la prima libera al
   momento; oggi l'ultima è la 137). La `045_drop_auth.sql` non si tocca, come
   ogni migrazione applicata. Nomi di tabelle e colonne in inglese.
2. **Quote per livello** sulle API REST e sul server MCP. Oggi i limiti per IP
   esistono solo su contributi e registrazione dei sensori (`X-Real-IP` scritto
   dal proxy). Le quote si aggiungono **sopra** il comportamento senza
   account, mai al posto suo.
3. **Area personale nella SPA**: luoghi seguiti, chiavi API, download.
   Mantine e MapLibre esistenti, IT/EN.
4. **Servizi per ricercatori**: archivio storico (`risk_assessments` ha una
   retention a partizioni giornaliere, `fwi_state`, verifiche), export in
   blocco, report di misura.
5. **`CLAUDE.md`**: nella stessa PR del punto 1 si riscrivono le righe
   «Frontend = Vite (no Next.js), and no user auth» e «The install token is not
   a login», e la nota «Authentication is gone» della sezione «Phase boundary».
   Le righe sui token di servizio (`MCP_ADMIN_TOKEN`, `LAB__ADMIN_TOKEN`)
   restano: un account non è un token di amministrazione.
6. **Test di confine**: un test che chiama ogni endpoint pubblico di oggi senza
   credenziali e si aspetta la stessa risposta di prima (principio 1).

## Conseguenze

- Finché le cinque decisioni non sono prese, non si scrive codice per gli
  account.
- Le scelte 1 e 4 possono portare dati personali sulla VPS: servono
  un'informativa privacy e una retention, da scrivere prima del punto 1.
- L'istanza pubblica e un'installazione qualunque divergono solo per
  configurazione: un'istanza senza account resta un caso di prima classe.
- **Rollback:** una decisione documentale; non cambia niente in produzione.
