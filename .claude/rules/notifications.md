---
paths:
  - "src/limen/notifications/**"
  - "src/limen/agents/executors/alert_dispatch.py"
  - "src/limen/api/jobs/forecast_monitoring.py"
  - "src/limen/api/jobs/daily_report.py"
  - "src/limen/data/repos/telegram_subscriptions_repo.py"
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
