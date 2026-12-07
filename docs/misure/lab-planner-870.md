# Il planner del laboratorio, parte 2 (#870)

Data: 7/12/2026. Parte di #866. Segue la parte 1
([lab-supervisore-870.md](lab-supervisore-870.md): spazio tipizzato, broker,
`lab_proposte`).

**Decisione: GO per l'infrastruttura, in propose-only.** Il confronto con la
baseline senza AI non ha ancora un numero: lo daranno le prime sessioni reali,
dopo il deploy. Fino ad allora nessuna metrica è riportata.

## Cosa fa

`limen lab plan --hazard landslide|flood|wildfire` esegue una
sessione. Gira dove c'è il gateway LLM (`docker exec limen-worker …`): il
container del laboratorio resta senza chiavi, ma la rete verso il gateway ce
l'ha: lì `LAB__PLANNER_ALLOWED=false` (e il ruolo `limen_lab`, che non scrive
`spesa_llm`) fanno rifiutare il comando.

1. **Prove in sola lettura** (`core/lab_planner.evidence_of`).
   - Prende al più `evidence_limit` esperimenti finiti del pericolo, i più
     recenti prima.
   - Di ciascuno passa solo il tipo, il periodo, la regione, le manopole del
     planner e le **metriche numeriche**.
   - Nome, descrizione, report ed errore non arrivano mai al modello: sono
     testo libero e potrebbero portare istruzioni.
   - Una corsa che finisce oltre `last_day_before(sigillato)` non è una
     prova: lo stesso margine di due giorni del broker.
   - Solo chiavi di metriche `[a-z0-9_]`; una riga che non passa lo spazio
     (vecchia, o scritta a mano) non arriva al modello.
2. **Il modello**, ruolo `Planner` (`LLM__MODELS__PLANNER`).
   - Passa dalla fabbrica di Limen, quindi dal gateway e dal **tetto mensile**:
     ogni chiamata scrive `spesa_llm` con origine `Planner`.
   - Riceve lo scope del broker: fine due giorni prima del sigillato e solo
     le manopole `planner: true`.
3. **Supervisor e broker.**
   - `limen_agents.research.propose` accetta solo un piano che rispetta il
     contratto, con una sola riparazione, poi il piano vuoto.
   - Le richieste passano dal broker e da `lab_proposte`, come nella parte 1.
4. **Fallback.** Se il fornitore è giù, il budget è finito o l'output è fuori
   contratto, non entra nessuna misura nuova e il laboratorio segue il
   programma statico.
5. **Circuit breaker.** Dopo `breaker.failures` (3) sessioni consecutive
   fallite per la chiamata, il modello non viene chiamato per
   `breaker.cooldown_hours` (24). Le sessioni saltate sono registrate.
6. **Sessioni.** Ogni sessione è una riga di `lab_planner_sessions`
   (migrazione 114): `proposer` (`model`, `baseline`), `outcome` (`ok`,
   `fallback`, `call_error`, `skipped`), `attempts`, `errors`, `evidence`,
   `requests`, `registered`, `enqueued`, `rejected`, `duplicates`, `over_cap`.

`--baseline` fa la stessa cosa senza modello.
- Esplora un passo alla volta ogni manopola (basso, medio, alto) sull'ultimo
  anno intero dello scope, per ogni regione.
- Passa dallo stesso broker, con un **tetto giornaliero separato**: la
  baseline non toglie spazio al modello. Non mette **mai** in coda da sola,
  nemmeno con `LAB__PLANNER_ENQUEUE`: serve al confronto.

`--compare [--days N]` stampa, per proponente e pericolo:
- sessioni, errori della chiamata, sessioni fuori contratto e saltate;
- richieste, rifiutate dal broker, doppioni;
- proposte valide, accettate, rifiutate dall'operatore, finite e **utili**;
- a parte, la spesa del ruolo `Planner` da `spesa_llm`: una sola per tutti i
  pericoli, comprese le prove di `limen llm-check`. OpenAI, Ollama e Foundry
  Azure non scrivono `spesa_llm` (lacuna già esistente): con loro vale zero.

Negli errori di una sessione il tetto in dollari non resta mai: un budget
superato si conserva come «tetto mensile del budget LLM raggiunto».

«Utile» (`useful`) vuol dire una corsa finita che una persona ha deciso **GO**
(`limen lab decidi`): Limen non decide da solo che una misura è servita.

## Cosa non fa

- Non mette in coda niente da solo. `LAB__PLANNER_ENQUEUE` resta spento, e
  anche acceso vale entro 3 corse al giorno.
- Non ha strumenti: niente tool loop, shell, SQL, URL o percorsi. Le prove
  sono date prima della chiamata.
- Non ha un'esecuzione periodica: la sessione è a mano, come voluto
  dall'invariante delle tre cadenze.
- Non tocca punteggi, soglie, promozione o allerte.

## Prove

- `tests/unit/test_lab_planner.py`:
  - le prove contengono solo numeri e manopole: il testo dentro le metriche
    e i percorsi non passano;
  - escludono sigillato, altri pericoli e corse senza metriche;
  - la baseline passa dal broker, anche per gli incendi;
  - circuit breaker: soglia, raffreddamento, sessioni saltate, fallimenti di
    contratto che non contano;
  - classificazione dell'esito, budget compreso.
- `tests/integration/test_lab_plan.py`, con un modello finto:
  - una sessione valida propone senza mettere in coda;
  - il nome e la descrizione di un esperimento con un'iniezione non arrivano
    al modello;
  - un output malformato, poi una proposta con `LIMEN_BACKTEST_SFIDANTE`,
    finiscono nel fallback senza proposte;
  - una richiesta sul sigillato è rifiutata;
  - con il fornitore giù, dopo tre sessioni il breaker apre e il modello non
    viene più chiamato;
  - senza prove il modello non viene chiamato;
  - baseline con tetto separato e confronto.
- Locale:
  - unit 2465 passed: le 3 rosse di `test_radice_dati` mancano di mlflow e
    falliscono anche su main;
  - integrazione del laboratorio verde;
  - ruff e `mypy --strict` puliti.

## Limiti

- **Alluvioni e incendi: prove dalle corse nuove.**
  - Dal 7/12 anche `backtest-flood` e `backtest-wildfire` scrivono il
    `.metriche.json` accanto al report:
    - alluvioni: una voce per replica in `per_modalita`;
    - incendi: `per_cella`, con lift e carico.
  - Un tasso non misurabile vale `None`, non zero:
    - una replica senza dato;
    - nessuna cella allagata o nessun incendio;
    - nessun giorno verificabile;
    - il FAR degli incendi senza carico per cella.
  - Le corse finite prima non hanno metriche: il modello comincia ad avere
    prove su questi pericoli dalle prossime corse del programma.
  - Le campagne (#876) restano solo per le frane: per alluvioni e incendi
    manca una metrica a pari carico per comune.
- ~~Il modello registrato è quello chiesto~~: dal 7/12 sessione e proposte
  registrano il modello che ha risposto davvero
  (`LlamaCppChatClient.effective_model`, dall'intestazione del gateway). Dopo
  un fallback di `fast-cloud`, quindi, si legge `chat-8b` e non il nome
  chiesto.
- **`max_tokens`** resta il default della libreria (16000): un tetto basso
  tronca il piano di un modello che ragiona, e quella sessione conta come
  errore della chiamata.

- **Confronto da misurare.** Servono sessioni reali di entrambi i
  proponenti, e poi corse finite e decise. Primo controllo:
  `limen lab plan --compare` dopo una settimana di sessioni.
- **Una domanda fissa per pericolo** (`config/lab_planner.yaml`). Le manopole
  sono poche (griglia dei nodi, cancello incendi): lo spazio di ricerca del
  modello è stretto per scelta, e può crescere solo con una riga nello
  spazio e una revisione.
- **Ruolo `Planner` sul modello `chat` del gateway.** Un modello locale può
  rispondere spesso fuori contratto: il fallback lo assorbe, e il confronto
  lo dirà.
