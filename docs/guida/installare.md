# Installare e gestire Limen

**Questo sito mostra una fotografia dei dati. Per avere dati sempre nuovi, calcolati da te, installa Limen sul tuo computer o su un server.** È gratuito e aperto. Per partire non serve nessuna chiave.

> Limen non è un sistema di allerta ufficiale. Per le allerte valgono i bollettini della Protezione Civile e del tuo Comune.

## Sito pubblico o installazione?

| | Sito pubblico | Limen installato |
|---|---|---|
| A cosa serve | guardare la mappa e capire come funziona | lavorare con i dati ogni giorno |
| I dati | l'ultima fotografia pubblicata | ricalcolati ogni ora |
| Le regioni | quelle della fotografia | quelle che scegli |
| Interrogare i dati | no | sì, da API, da Claude o da QGIS |
| Le pagine | tutte: mappa, analisi, laboratorio, wiki, dati | mappa, stato dell'installazione, regioni; per il resto apre il sito pubblico |
| Avvisi | solo l'elenco | Telegram, email, MQTT, webhook |

## Cosa serve

- **Un computer con Linux o un Mac.** Su Linux serve Docker con Compose. Su un Mac basta Homebrew: Limen può usare una sua macchina virtuale, separata da Docker Desktop.
- **Spazio su disco.** Il controllo iniziale chiede almeno 80 GB liberi, anche per una sola regione: il modello del terreno è un file unico per tutta l'Italia e occupa circa 34 GB. Va bene un disco esterno.
- **Memoria.** Con meno di 16 GB conviene scegliere poche regioni.
- **Una connessione a Internet.** Il primo scaricamento dei dati è lungo.

## Installare su un Mac

Con i dati su un disco esterno, che deve essere in formato APFS:

```
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
./scripts/installa.sh --disco /Volumes/NOME --regioni puglia,basilicata --meteo autonomous
```

Scrivi `--disco interno` per tenere tutto sul disco del Mac. Limen non formatta mai un disco: se il formato non va bene, si ferma e lo dice.

Per accendere e spegnere:

- `scripts/mac.sh avvia` accende i servizi che calcolano, la mappa e il server per Claude. Alla fine scrive i due indirizzi da aprire.
- `scripts/mac.sh stato` mostra cosa è acceso e lo spazio rimasto.
- `scripts/mac.sh ferma` spegne tutto. Usalo sempre prima di scollegare il disco.

Se il disco non è collegato, Limen non parte: così non scrive dati nel posto sbagliato.

## Installare su un server Linux

```
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
./scripts/installa.sh --regioni puglia,basilicata --meteo autonomous
```

Aggiungi `--dominio limen.example.org` per pubblicarlo con un certificato HTTPS automatico. Il dominio deve già puntare al server e le porte 80 e 443 devono essere raggiungibili.

Le altre porte restano visibili solo dalla macchina stessa. È voluto: Docker scavalca il firewall `ufw`, quindi non aprirle a tutti per comodità.

## Aprire la mappa

Alla fine l'installazione stampa l'indirizzo. Senza un dominio è `https://localhost`; se quella porta è già usata da un altro programma ne sceglie una libera, per esempio `https://localhost:8443`.

La prima volta il browser avvisa che non conosce il certificato: è normale, lo ha creato Limen su questo computer. L'installazione stampa anche il comando per renderlo attendibile.

## Il file di configurazione

Le impostazioni stanno in un file di testo, `.env`. L'installazione lo crea da sola. Un `#` a inizio riga vuol dire che quella riga è spenta.

| Variabile | A cosa serve |
|---|---|
| `INSTALLAZIONE__REGIONI` | le regioni da calcolare; `tutte` per l'Italia intera |
| `DATA_ROOT` | la cartella di tutti i dati |
| `OPENMETEO__PROFILE` | `autonomous`, consigliato, usa un servizio meteo tuo; `public` quello pubblico, che ha un limite giornaliero e non dà la storia della pioggia: le frane segnalano di più, anche a cielo sereno |
| `COPERNICUS__EWDS_KEY` | la chiave gratuita per i dati dei fiumi |
| `FIRMS_MAP_KEY` | la chiave gratuita per i fuochi visti dai satelliti |
| `WEKEO__USERNAME`, `WEKEO__PASSWORD` | l'account gratuito [WEkEO](https://wekeo.copernicus.eu/register) per la mappa 2024 del suolo impermeabilizzato: la licenza dei dati va accettata sul loro sito. Senza, la pioggia non pesa di più sulle zone costruite |
| `LLM__PROVIDER` | `none`: Limen non chiama nessun modello AI |
| `MCP_ADMIN_TOKEN` | la parola segreta per i comandi che avviano calcoli; vuota, restano spenti |

Le opzioni avanzate sono divise per argomento nella [cartella `env`](https://github.com/agent-engineering-studio/limen/tree/main/env): notifiche, meteo, backup, sensori e altro. Copia solo i file che ti servono. Se una variabile è in due file, vince `.env`.

Le chiavi sono segrete: tienile solo in questi file, mai in una chat o in un repository. La pagina [Fonti](#/fonti) spiega come ottenere ogni dato e ogni chiave.

## Caricare i dati

L'installazione prepara già tutto da sola, la prima volta, in quest'ordine:

1. crea le tabelle del database;
2. divide le regioni in celle di un chilometro;
3. scarica terreno, uso del suolo, geologia e mappe di pericolosità;
4. porta questi dati nelle celle, le collega ai comuni e carica le frane del passato (le alluvioni arrivano la notte dopo);
5. calibra i calcoli e ricostruisce la storia della pioggia e degli incendi, se usi `--meteo autonomous`.

I primi due passi durano pochi minuti. Gli altri proseguono in sottofondo, anche per molte ore, quasi tutte per il modello del terreno; fino ad allora le frane sono grigie, «non misurato». A che punto sono lo dice la pagina che l'installazione ti indica alla fine.

Per rifare un caricamento o aggiungere dati a mano serve anche [uv](https://docs.astral.sh/uv/), il programma che avvia Python:

```
scripts/init_data.sh
```

Se si è fermato solo il calcolo sui dati già scaricati, basta `docker exec limen-core limen data process`.

Puoi fermarlo e rilanciarlo: salta ciò che è già fatto. Se una fonte non risponde, prosegue con le altre. Per vedere cosa è stato caricato e cosa manca:

```
docker exec limen-core limen data-status
```

Su un Mac scrivi prima `eval "$(scripts/mac.sh ambiente)"`, così `docker` parla con la macchina di Limen.

> Un dato mancante non vuol dire «nessun pericolo». Le celle che non si possono calcolare sono grigie sulla mappa: «non misurato».

Per aggiungere una regione dopo, cambia `INSTALLAZIONE__REGIONI` e rilancia il comando.

## Cosa si aggiorna da solo

| Quando | Cosa succede |
|---|---|
| ogni ora | nuovo calcolo per frane, allagamenti e incendi |
| quattro volte al giorno | previsione a 24, 48 e 72 ore |
| ogni notte | manutenzione, controlli e backup |

Il laboratorio di ricerca, che misura quanto ci prendono i modelli, su Linux è già acceso. Su un Mac è spento perché usa fino a 3 GB di memoria in più: per accenderlo scrivi `LIMEN_LAB=1` nel `.env` e rilancia `scripts/mac.sh avvia`.

Il computer deve restare acceso. Se è spento la mappa mostra l'ultimo calcolo, con la sua data.

La parte sugli incendi ha bisogno di storia: l'installazione ricostruisce i giorni passati, e per rifarlo c'è `docker exec limen-core limen fwi-backfill`. Senza, i suoi indici impiegano circa un mese ad assestarsi.

## Usare i dati

- **Dalla mappa.** Clicca una cella o cerca un comune.
- **Da un programma.** L'API è pubblica e di sola lettura; l'elenco completo è su `/docs` della tua installazione. Gli esempi sono in [Integrazioni](#/integrazioni).
- **Da Claude.** Limen ha un server MCP, cioè un collegamento per gli assistenti AI. Claude legge i dati e risponde in italiano, senza chiavi dentro Limen. Non può cambiare un punteggio. La [guida per collegarlo](https://github.com/agent-engineering-studio/limen/blob/main/docs/claude-mcp.md) ha i comandi pronti.

## Pubblicare una copia statica

Su un Mac con i dati su un disco esterno puoi pubblicare la tua fotografia dei dati su GitHub Pages, come fa il sito pubblico:

- `scripts/refresh.sh` fa tutto: backup, dati in pari, fotografia, controlli, pubblicazione.
- `scripts/refresh.sh --prova` prepara e controlla la fotografia senza pubblicarla. Può farlo anche Claude, con lo strumento `tool_export`.
- `scripts/refresh.sh --pubblica` pubblica l'ultima fotografia che ha superato i controlli, se ha meno di 24 ore.

Si pubblica solo dal computer, mai da un container: lì dentro non c'è il token di GitHub.

## Backup e ripristino

Quasi tutti i dati si possono riscaricare o ricalcolare. Il backup salva il resto: eventi verificati, storia degli incendi, avvisi, dati dei sensori.

Se non indichi un archivio esterno, l'installazione ne crea uno sulla stessa macchina. **Protegge dagli errori, non dalla rottura del disco:** imposta `LIMEN_BACKUP_DIR` su un disco diverso, oppure un archivio esterno con le variabili `BACKUP__`.

```
docker exec limen-core limen backup
docker exec limen-core limen backup list
```

Il primo comando fa un backup adesso, il secondo mostra quelli completi. Su un Mac scrivi prima `eval "$(scripts/mac.sh ambiente)"`, così `docker` parla con la macchina di Limen.

Il ripristino sostituisce i dati attuali, quindi va prima fermato tutto. I passaggi sono nel [runbook](https://github.com/agent-engineering-studio/limen/blob/main/docs/runbook.md).

## Se qualcosa non va

| Cosa vedi | Cosa controllare |
|---|---|
| Limen non parte su un Mac | il disco esterno è collegato? `scripts/mac.sh stato` |
| la mappa è vuota | la prima mappa arriva dopo il primo calcolo, entro un'ora; poi guarda `docker exec limen-core limen data-status` |
| molte celle grigie | manca un dato, spesso il meteo: `scripts/openmeteo_sync.sh --check` |
| gli allagamenti sono uguali ovunque | mancano le mappe di pericolosità idraulica: rilancia `scripts/load_static_data.sh` |
| un servizio si riavvia | leggi i suoi messaggi: `scripts/stack.sh compose logs -f core` |

Non hai trovato la risposta? Apri una [segnalazione su GitHub](https://github.com/agent-engineering-studio/limen/issues), senza incollare chiavi o password.

## Per approfondire

- [Come funziona](#/come-funziona) e [Gli algoritmi](#/algoritmi)
- [Installazione su un server, nei dettagli](https://github.com/agent-engineering-studio/limen/blob/main/docs/deployment.md)
- [Pubblicare un sito come questo](https://github.com/agent-engineering-studio/limen/blob/main/docs/demo.md)
- [Il codice](https://github.com/agent-engineering-studio/limen), con licenza EUPL-1.2
