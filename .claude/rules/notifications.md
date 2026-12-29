---
paths:
  - "src/limen/notifications/**"
  - "src/limen/agents/executors/alert_dispatch.py"
  - "src/limen/api/jobs/forecast_monitoring.py"
  - "src/limen/api/jobs/daily_report.py"
  - "src/limen/api/jobs/alert_digest.py"
  - "src/limen/data/repos/telegram_subscriptions_repo.py"
  - "src/limen/data/repos/comune_alerts_repo.py"
  - "src/limen/api/jobs/nowcast_monitoring.py"
  - "src/limen/api/jobs/firms_monitoring.py"
  - "src/limen/api/jobs/forecast_history.py"
  - "src/limen/cli/monitor_once.py"
  - "src/limen/mcp/tools.py"
---

# Notifiche: operatori e iscritti al bot

## Gli iscritti per comune non passano dal dispatcher (#838)

Il canale operatori (Telegram con `chat_id` fisso, MQTT, email, webhook) passa
da `NotificationDispatcher`, con la dedup per cella e per comune
(`alert_dispatches`, `alert_aggregates`) e il tetto orario con il digest.
Quelle regole proteggono l'attenzione di **chi riceve tutto**.

Gli iscritti al bot ricevono solo i loro comuni. Applicate a loro, le stesse
regole facevano perdere proprio ciò che conta (misurato nelle revisioni della
PR #914):

- la dedup per comune non guarda la classe: Bari a «Moderato» alle 10 (spedito
  agli operatori, scartato per l'iscritto con soglia «alto») zittiva Bari ad
  «Alto» alle 11 per tutta la finestra;
- il tetto orario metteva in coda le allerte, e il digest che le svuota è
  nazionale, senza comuni;
- spedire nel giro dello sweep, chat per chat, con un Telegram lento teneva
  fermo il ciclo orario.

Per questo:

- il passo d'allerta (`AlertDispatchExecutor._enqueue_subscribers`), il job
  delle previsioni e il report giornaliero **scrivono righe** in
  `telegram_outbox`; nessuna rete nello sweep;
- la dedup degli iscritti è per (chat, comune, pericolo, tipo) in
  `telegram_deliveries`, dentro una transazione con la chat bloccata: la
  stessa classe non si ripete nella finestra, una più alta sì; un messaggio
  morto (tentativi o età) non conta come detto;
- il bot nel worker spedisce la coda: `sendMessage` senza retry
  (`max_attempts=1`: un POST ripetuto è un messaggio doppio), `retry_after`
  rispettato, 429/5xx/rete senza consumare tentativi, ≥ 1 s fra due messaggi
  alla stessa chat, 403 e «chat not found» cancellano la chat;
- la pulizia dei messaggi vecchi è nel passo `retention` del notturno.

Non riportare gli iscritti dentro il dispatcher o dietro
`cells_dispatched_within`: è il bug che questo disegno toglie.

## Privacy

Si tiene il `chat_id`, i codici ISTAT e le preferenze. **Mai le coordinate**:
una posizione condivisa serve solo a `comune_at`. `/stop` cancella la chat e,
a cascata, tutto il resto. Niente `chat_id` nei log; nessun GRANT a
`limen_lab` o `limen_tiles`. Il token del bot sta nell'URL: ogni errore passa
da `BotApi.redact`.

## L'allerta per comune (`ALERT__LEVEL=comune`, #884)

- **Soglia.** Un comune è in allerta quando il valore della regola in vigore
  raggiunge il suo `cutoff` (`comune_alerts.alert`). `ALERT__MIN_LEVEL` e
  `FORECAST__MIN_LEVEL` valgono solo per le celle; il `cutoff` non scende mai
  sotto il limite inferiore di Moderato del pericolo
  (`parameter_promotion.cutoff_floor`, letto dallo YAML del pericolo).
- **Ripetizione per classe.** Un comune riparte nello stesso giorno italiano
  (osservato) o per lo stesso giorno di destinazione e orizzonte, dentro
  `FORECAST__DEDUP_WINDOW_HOURS` (previsto), solo se la sua **classe**
  (`level_of` sui tagli del pericolo) sale oltre quella già spedita. Un
  valore più alto nella stessa classe non riparte: a ogni sweep ne
  partirebbe uno.
  Un comune uscito col digest conta col punteggio spedito
  (`comuni_max_score_within`), come una spedizione diretta: riparte se la
  classe sale. Gli iscritti Telegram si accodano **prima** di questa dedup
  (vedi sopra), con la loro dedup per chat su tutto il giorno italiano (per
  la previsione la finestra della previsione): un invio fallito o un iscritto
  nuovo ripartono al giro dopo, e la stessa classe non torna ogni tre ore. Una previsione fallita su
  tutti i canali non si registra in `forecast_dispatches`.
- **Previsione.** `dispatch_comune_forecast` rispetta `FORECAST__ENABLED`.
- **Chi spedisce.** Lo sweep orario e le corse fuori orario (radar,
  FIRMS: `comune_alerts_after_trigger`) ricalcolano `comune_alerts` e poi
  spediscono; la dedup assorbe le ripetizioni. L'executor per cella a
  `level=comune` spedisce solo le celle in `hard_escalation`.
- **«Non misurato adesso».** Una riga calma con `measured_now = false` esce
  dall'API come `alert: null`; non parte mai e non si mostra mai calma.
- **Ordine e conteggio.** Le righe di `alert_dispatches` del comune si
  riservano **prima** dell'invio (`reserve_comune_dispatches`), canali e
  aggregato dopo: un errore del database dopo l'invio non fa ripartire il
  comune a ogni sweep. L'aggregato porta `cells_count = cells_measured` (≥ 1,
  vincolo della 039) e `comune_rule = true`; la dedup del comune legge solo
  quelli, così una cella in escalation spedita per cella non lo zittisce.
- **Un solo calcolo alla volta.** `comune_lock` (in-process, il worker è a
  una replica) mette in fila calcolo e spedizione dello sweep orario e delle
  corse del radar e di FIRMS.
- **Regione ferma.** `measured_now` è falso anche quando l'ultima ora misurata
  del comune è più vecchia, oltre un'ora di scarto, dell'ultima ora di sweep
  del pericolo nel giorno: la regione il cui sweep è fallito non resta calma.
  L'ora di scarto copre lo sweep a cavallo dell'ora.
- **Invio fallito ovunque.** Se tutti i canali rispondono `false`, le righe
  riservate si tolgono (`delete_dispatches`) e il comune riparte allo sweep
  dopo; un successo parziale o nessun canale (`{}`) contano come spedito.
  Lo stesso per il digest (`run_alert_digest`): le voci restano `queued` e
  ripartono al giro dopo, finché `digest_max_age_minutes` non le scade o una
  spedizione diretta consegnata, di classe non inferiore, non le supera
  (`expire_superseded`: la spedizione diretta non guarda la coda).
  E lo stesso per l'invio per cella (`AlertDispatchExecutor`) e la previsione
  per AOI (`run_forecast_monitoring`): nessuna riga in `alert_dispatches`,
  `alert_aggregates` o `forecast_dispatches` per un messaggio mai consegnato.
- **Sweep a mano.** `limen monitor-once` e `tool_run_monitor` costruiscono il
  workflow senza dispatcher: il passo d'allerta non spedisce, non accoda gli
  iscritti e non scrive registri, o la dedup zittirebbe l'allerta vera dello
  sweep orario (#1144). Un dispatcher **senza canali** è un'altra cosa: è
  `limen-core` su un'installazione che non notifica, e lì l'allerta si
  registra (`{}`) una volta per finestra. Non dare un dispatcher ai due comandi.
- **Orologio.** `comune_alerts.last_measured_at` (orizzonte 0) è l'ultima
  lettura misurata del comune. Chi legge oggi (API e spedizione, via
  `fetch_alerts`) tratta come non misurata adesso una riga più vecchia di
  `max_staleness_hours` del pericolo (`config/alert_rule.yaml`, non lo YAML
  del pericolo: quello lo valida lo schema rigido di limen-core). Copre lo
  sweep nazionale fallito e il worker fermo.
