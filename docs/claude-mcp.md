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

Se invece Limen gira tutto in Docker, collega l'indirizzo locale. Su un Mac il
server lo accende già `scripts/mac.sh avvia`; su Linux serve `LIMEN_AGENTI=1`
nel `.env`, poi `make up`:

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

Gli strumenti sono 47: 33 sui dati di Limen (`tool_*`) e 14 sui dati aperti.
Trentanove leggono soltanto:

| Per sapere | Strumenti |
|---|---|
| la situazione di un Comune, una cella o una regione | `tool_situation`, `tool_comune_risk`, `tool_multi_hazard_summary` |
| le classifiche | `tool_top_comuni`, `tool_top_risk_cells`, `tool_risk_summary` |
| il perché di un punteggio | `tool_cell_breakdown` |
| le allerte di Limen e il quadro nazionale | `tool_recent_alerts`, `tool_national_report` |
| se i calcoli sono aggiornati | `tool_cycle_status` |
| gli eventi veri a confronto con la previsione e il bollettino | `tool_case_list`, `tool_case_check` |
| la pioggia dal radar e il bollettino ufficiale | `tool_radar_*` |
| le piogge prima delle frane | `tool_landslide_zone_rain`, `tool_rain_before_landslides` |
| i dati aperti intorno a un punto | `rain_at`, `landslides_near`, `flood_water`, `ground_motion`, `evidence`, … |

Otto strumenti scrivono o avviano calcoli: `tool_run_monitor`,
`tool_build_report`, `tool_forecast_history`, `tool_cycle_start`,
`tool_text_save`, `tool_export`, `tool_event_record` e
`tool_bulletin_archive`. Funzionano solo con
`MCP_ADMIN_TOKEN` nel `.env` e con lo stesso valore passato alla chiamata.
**Senza quella variabile sono spenti**, ed è l'impostazione consigliata.

`tool_cycle_start` porta i dati in pari e `tool_export` prepara la fotografia
del sito e la controlla: funzionano anche quando Claude è collegato al
container. **Nessuno strumento pubblica**: per mandare online l'ultima
fotografia controllata si lancia `scripts/refresh.sh --pubblica` sul computer.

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
