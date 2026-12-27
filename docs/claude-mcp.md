# Parla con Limen da Claude

Limen ha un server MCP, `limen-ops`: Claude lo usa per leggere i dati della
**tua** installazione e rispondere a domande in italiano. La
demo statica non ha un server: per questa guida serve Limen installato
([come si installa](./guida/installare.md)).

> **Non è un'allerta ufficiale.** Limen è uno strumento di studio. Per le
> allerte valgono i bollettini della Protezione Civile e del tuo Comune.

## Cosa serve

- Limen installato, con il database acceso e almeno una regione calcolata.
- [Claude Code](https://code.claude.com/docs/en/mcp) oppure Claude Desktop,
  sullo stesso computer.
- Nessuna chiave di modelli dentro Limen: il modello è quello del tuo Claude.

## Claude Code

Il modo più semplice è far avviare il server a Claude, dalla cartella del
progetto (`uv` è già richiesto dall'installazione per sviluppo):

```sh
claude mcp add --scope user --transport stdio limen -- \
  uv run --directory /percorso/di/limen limen mcp-serve
```

Il comando legge il `.env` di quella cartella, quindi si collega allo stesso
database di Limen.

Se invece Limen gira tutto in Docker, collega l'indirizzo locale. Il server
parte con il resto dello stack (`scripts/mac.sh avvia` su un Mac, `make up` su
Linux):

```sh
claude mcp add --scope user --transport http limen http://127.0.0.1:8766/mcp
```

Controlla con `claude mcp list` oppure, dentro una sessione, con `/mcp`. Per
togliere il collegamento: `claude mcp remove limen`.

## Claude Desktop

Claude Desktop avvia il server da sé. Il file di configurazione è
`~/Library/Application Support/Claude/claude_desktop_config.json` su macOS e
`%APPDATA%\Claude\claude_desktop_config.json` su Windows. Di solito si apre da
Impostazioni → Developer → Edit Config; le voci di menu possono cambiare con
la versione.

```json
{
  "mcpServers": {
    "limen": {
      "command": "/percorso/di/uv",
      "args": ["run", "--directory", "/percorso/di/limen", "limen", "mcp-serve"]
    }
  }
}
```

`/percorso/di/uv` è quello che stampa `which uv`: Claude Desktop non sempre
vede il `PATH` del terminale. Dopo la modifica chiudi del tutto Claude Desktop
e riaprilo.

I *connettori personalizzati* di Claude non vanno bene per questo: si collegano
dai server di Anthropic, che non raggiungono `127.0.0.1`
([documentazione](https://support.claude.com/en/articles/11175166-about-custom-connectors-using-remote-mcp)).
Non esporre la porta 8766 su Internet per aggirare il limite.

## Cosa può fare Claude

Gli strumenti sono 52: 38 sui dati di Limen (`tool_*`) e 14 sui dati aperti.
Quarantuno leggono soltanto:

| Per sapere | Strumenti |
|---|---|
| la situazione di un Comune, una cella o una regione | `tool_situation`, `tool_comune_risk`, `tool_multi_hazard_summary` |
| le classifiche | `tool_top_comuni`, `tool_top_risk_cells`, `tool_risk_summary` |
| il perché di un punteggio | `tool_cell_breakdown` |
| le allerte di Limen e il quadro nazionale | `tool_recent_alerts`, `tool_national_report` |
| se i calcoli sono aggiornati | `tool_cycle_status` |
| che cosa aspettano i controlli sulle previsioni | `tool_checks_status` |
| gli eventi veri a confronto con la previsione e il bollettino | `tool_case_list`, `tool_case_check` |
| la pioggia dal radar e il bollettino ufficiale | `tool_radar_*` |
| le foto dal satellite già salvate | `tool_satellite_images_status` |
| che cosa il modello ha visto dal satellite dopo un evento | `tool_satellite_status` |
| le piogge prima delle frane | `tool_landslide_zone_rain`, `tool_rain_before_landslides` |
| i dati aperti intorno a un punto | `rain_at`, `landslides_near`, `flood_water`, `ground_motion`, `evidence`, … |

Dieci strumenti scrivono o avviano calcoli: `tool_run_monitor`,
`tool_build_report`, `tool_forecast_history`, `tool_cycle_start`,
`tool_satellite_images_start`, `tool_satellite_start`, `tool_text_save`,
`tool_export`, `tool_event_record` e `tool_bulletin_archive`. Funzionano solo con
`MCP_ADMIN_TOKEN` nel `.env` e con lo stesso valore passato alla chiamata.
**Senza quella variabile sono spenti**, ed è l'impostazione consigliata.

`tool_cycle_start` porta i dati in pari e `tool_export` prepara la fotografia
del sito e la controlla: funzionano anche quando Claude è collegato al
container. **Nessuno strumento pubblica**: per mandare online l'ultima
fotografia controllata si lancia `scripts/refresh.sh --pubblica` sul computer.

`tool_satellite_images_start` chiede le foto Sentinel del territorio di un
Comune prima e dopo un evento: un'immagine ottica e una radar per momento,
su un quadrato di 20 km. Servono le credenziali gratuite del Copernicus Data
Space (`secrets/cdse.json`); una serie costa circa 50 delle 1.000 unità al mese
previste da `COPERNICUS__CDSE_PU_MENSILI`. Le foto compaiono sulla mappa, nel
pannello dei livelli. Non cambiano nessun calcolo, e a 10 metri per punto una
frana o un allagamento piccoli possono non vedersi. Se la foto «dopo» non c'è
ancora, la stessa richiesta fra qualche giorno scarica solo quella.

La stessa richiesta cerca anche l'acqua vista da Copernicus GFM dopo l'evento,
senza consumare unità. In `water`, `flood_km2` è un minimo e vale solo per la
parte dell'area che il satellite ha potuto giudicare (`observable_pct`). Con
`not_observable`, `no_pass`, `not_yet` o `failed` non si sa: Claude non deve
raccontarlo come «nessun allagamento». Non è un'allerta ufficiale.

### L'analisi delle immagini satellitari

`tool_satellite_start` fa stimare a un modello (TerraMind, di IBM ed ESA) i
chilometri quadrati allagati o bruciati nel territorio di un Comune, dalle
immagini radar e ottiche prima e dopo l'evento. L'esito, che si legge con
`tool_satellite_status`, è uno di tre:

| Esito | Vuol dire |
|---|---|
| `observed` | il satellite ha visto l'area; `event_km2` è una stima, con la quota visibile e l'avvertenza |
| `not_observed` | nubi, o nessun passaggio utile: non si sa |
| `not_run` | servizio spento, tempo scaduto, tetto delle unità: non si sa |

Zero km² non prova che non sia successo niente: gli eventi piccoli spesso
sfuggono al modello. Per le frane non c'è un modello. Il risultato non cambia
un punteggio o un'allerta e non va sul sito pubblico.

I modelli stanno in un servizio a parte, **spento di base**. Per accenderlo
servono le credenziali del Copernicus Data Space, 1,4 GB di disco per i pesi e
fino a 8 GB di memoria durante un'analisi:

1. costruisci il servizio, `scripts/stack.sh compose --profile satellite build satellite`;
2. scarica i pesi, alla versione fissata e controllati con la loro impronta:

   ```bash
   mkdir -p DATI/satellite/pesi DATI/satellite/analisi
   docker run --rm -v DATI/satellite/pesi:/weights limen/satellite:0.1 \
     python -m limen_satellite.weights /weights
   ```

   `DATI` è il valore di `DATA_ROOT` nel `.env`;
3. scrivi `LIMEN_SATELLITE=1` nel `.env` e riavvia lo stack.

Per spegnerlo togli la riga e lancia
`scripts/stack.sh compose --profile satellite stop satellite`.

Un'analisi usa decine o centinaia delle unità mensili, secondo l'area; quelle
massime si prenotano prima di partire. Un Comune oltre 400 km² si rifiuta.

Claude non può cambiare un punteggio, una classe o un'allerta: li calcola il
motore di Limen, e Claude li legge.

## Tre domande per cominciare

- «Quali pericoli controlla Limen, e com'è la situazione a Potenza?»
- «Quali sono i dieci Comuni con l'attenzione più alta in Basilicata, e perché?»
- «Quanto è rara una pioggia di 80 mm in 24 ore a Bari?»

## Come leggere le risposte

- **«Non misurato» non vuol dire «nessun pericolo».** Vuol dire che mancava un
  dato e Limen non ha potuto calcolare. Un valore vuoto (`null`) o una risposta
  vuota va letto così, mai come zero.
- **Una classifica può essere corta.** `tool_top_comuni` elenca solo i Comuni
  da Moderato in su: in una giornata calma possono essere due, o nessuno.
- **Una segnalazione non è un messaggio inviato.** Limen registra le celle sopra
  soglia anche con le notifiche spente.
- **Guarda la data.** Le risposte riguardano l'ultimo calcolo della tua
  installazione. Se il computer era spento, possono essere vecchie: chiedi a
  Claude a quando risalgono i dati.
- **Le previsioni sono previsioni.** Quanto ci prendono è scritto in
  [«Does it work?»](./manual.md#does-it-work-what-we-measured).

## Se non funziona

| Cosa vedi | Causa probabile |
|---|---|
| il server si chiude appena parte | il database è spento o il `.env` punta altrove: prova `uv run limen data-status` |
| `mutating tools are disabled` | manca `MCP_ADMIN_TOKEN`: è voluto |
| risposte vuote | la regione non è ancora stata calcolata |
| `Not checked (folder not trusted…)` in `claude mcp list` | apri una volta `claude` in quella cartella e conferma |

I messaggi del server finiscono nei registri di Claude (su macOS
`~/Library/Logs/Claude/`), non nella conversazione.
