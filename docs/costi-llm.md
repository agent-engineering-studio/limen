# Costi dei modelli linguistici — consumo, listini, scelte

> Redatta il 2026-12-12. Qui ci sono **token e listini pubblici**, mai la spesa
> effettiva in dollari: per `CLAUDE.md` i token sono pubblici, i dollari no.
> La spesa reale del mese si legge solo con `limen llm-spend` (e nei log), dalla
> tabella `spesa_llm`. I listini cambiano: ricontrollarli prima di decidere.

## 1. Dove gira l'AI su questo host

L'host è un Mac Intel (i9, 16 thread, 16 GB di RAM), con Docker limitato a
8 GB e 4 CPU e nessuna GPU. Un modello locale utile non ci sta accanto a
PostGIS, worker e laboratorio. Quindi:

- **ogni chiamata a un modello va a un'API cloud, diretta**: Claude
  (Anthropic) di default, OpenAI come alternativa con `LLM__PROVIDER=openai`;
- non girano né il gateway LiteLLM (`:8091`) né llama-swap (`:8083`). Il
  codice li supporta ancora, ma qui non sono il default;
- `core`, `api` e `mcp` restano senza modello (`LLM__PROVIDER=none`), solo
  `lab-agents` ne usa uno;
- ogni fornitore ha il **suo tetto mensile**, controllato prima di ogni
  chiamata: `LLM__ANTHROPIC_BUDGET_MENSILE_USD` e
  `LLM__OPENAI_BUDGET_MENSILE_USD`. A tetto superato, o se la spesa non si
  legge, la chiamata non parte e resta il testo deterministico.

**IRENE è spenta** (`LIMEN_IRENE=0`). Non è un modello linguistico: è la rete
neurale di FBK che estrapola le mappe radar per i 60 minuti successivi.
Riservava 7 GB degli 8 di Docker e in 24 ore non aveva ricevuto nessuna
richiesta. Un agente LLM non può sostituirla, perché non produce campi di
pioggia: li inventerebbe, contro la regola per cui l'AI non dà mai numeri. In
produzione resta il nowcast deterministico di `dpc-radar`. Per riaccenderla
basta `scripts/stack.sh compose --profile irene up -d irene`, togliendo
`LIMEN_IRENE=0`, su una macchina con memoria (o GPU) sufficiente.

## 2. Consumo misurato (30 giorni, 12/11 – 12/12/2026)

Dalla tabella `spesa_llm`: 1545 chiamate, **3,03 M token in ingresso e
1,83 M in uscita**.

| Ruolo | Modello | Chiamate | Token in | Token out | Modalità |
|---|---|---:|---:|---:|---|
| Briefing regionale | `claude-haiku-5-5` | 997 | 1,88 M | 1,39 M | sincrona |
| RiskAnalyst | `claude-haiku-5-5` | 492 | 614 k | 281 k | sincrona |
| Raccolta eventi dalla stampa | `claude-sonnet-5-5` | 28 | 397 k | 106 k | Message Batch |
| Revisore di fedeltà | `claude-sonnet-5-5` | 12 | 110 k | 29 k | Message Batch |
| LiveEval (limen-agents #24) | `claude-haiku-5-5` | 15 | 23 k | 16 k | sincrona, settimanale |
| Planner del laboratorio | `claude-sonnet-5-5` | 1 | 7 k | 2 k | sincrona |

Il briefing fa due terzi dei token, ma gira su Haiku: il grosso del costo
viene dalla raccolta eventi su Sonnet. Il decisore del laboratorio
(`Decider`) dal 12/12 ha `LLM__MODELS__DECIDER=claude-sonnet-5-5` nel `.env`
di produzione. Prima chiedeva un modello `chat` che esiste solo dietro al
gateway, quindi ripiegava sempre sulle decisioni deterministiche: i suoi token
non compaiono ancora in tabella.

**Stima mensile:** circa 3 M token in ingresso e 2 M in uscita, lo stesso
ordine di grandezza da una settimana all'altra. I costi si calcolano dalla
formula del §4.

## 3. Listini (per milione di token)

### Claude (Anthropic, API diretta)

| Modello | Ingresso | Uscita | Batch |
|---|---:|---:|---|
| `claude-haiku-5-5` | 0,10 $ | 0,50 $ | metà prezzo |
| `claude-sonnet-5-5` | 2,00 $ | 10,00 $ | metà prezzo |
| `claude-opus-5-5` | 4,00 $ | 20,00 $ | metà prezzo |

Haiku 5.5 costa 0,50 $ in ingresso e 2,50 $ in uscita oltre i 100 k token di
prompt. Limen non ci arriva mai.

### OpenAI (fonte: developers.openai.com/api/docs/pricing)

| Modello | Ingresso | Ingresso in cache | Uscita | Batch |
|---|---:|---:|---:|---|
| `gpt-6-luna` | 0,10 $ | 0,01 $ | 0,50 $ | metà prezzo |
| `gpt-6.1-terra` | 1,00 $ | 0,05 $ | 5,00 $ | metà prezzo |
| `gpt-6.2-sol` | 2,00 $ | 0,10 $ | 10,00 $ | metà prezzo |
| `gpt-6.1-sol` | 2,00 $ | 0,10 $ | 10,00 $ | metà prezzo |
| `gpt-6-sol` | 2,00 $ | 0,20 $ | 10,00 $ | metà prezzo |
| `gpt-6.2-astra` | 8,00 $ | 0,40 $ | 40,00 $ | metà prezzo |
| `gpt-6.3-astra` | 8,00 $ | 0,40 $ | 40,00 $ | metà prezzo |
| `gpt-6-astra` | 10,00 $ | 1,00 $ | 50,00 $ | metà prezzo |

Sopra i 272 k token di prompt i prezzi salgono; Limen non ci arriva. Il
listino in `LLM__OPENAI_PREZZI_USD_MTOK` conta l'ingresso in cache a prezzo
pieno, quindi sbaglia per eccesso.

### Corrispondenza tra i ruoli

| Fascia | Claude | OpenAI (default) | Ruoli |
|---|---|---|---|
| Veloce, economica | `claude-haiku-5-5` | `gpt-6-luna` | Briefing, RiskAnalyst, Summarizer, Orchestrator, Scorer, LiveEval (e traduttore, qualità dei dati) |
| Ragionamento | `claude-sonnet-5-5` | `gpt-6.2-sol` | Planner, Decider, Extractor (raccolta eventi) |

Le due fasce hanno lo stesso prezzo da un fornitore all'altro: a parità di
token, passare a OpenAI non cambia la spesa. Restano su Claude in ogni caso:

- **il revisore di fedeltà**, che è un Message Batch Claude per invariante e
  deve usare un modello diverso da chi scrive il briefing. Con OpenAI senza
  chiave Anthropic viene saltato: il verdetto è `null`, mai «fedele»;
- **la raccolta eventi in modalità `batch`**. Su OpenAI serve
  `LLM__EVENTS_EXTRACTOR=chat`, che usa il ruolo Extractor (`gpt-6.2-sol`),
  in modo sincrono e quindi senza lo sconto batch.

## 4. Come si calcola il costo

```
costo = Σ_ruoli (token_in × prezzo_in + token_out × prezzo_out) / 1 000 000
        × (0,5 se la chiamata è un batch)
```

È quello che Limen fa a ogni chiamata (`agents/llm_factory/budget.py`),
scrivendo la riga di `spesa_llm`. Un modello OpenAI che non è nel listino
viene **rifiutato prima della chiamata** (`llm.budget.modello_senza_prezzo`),
così nessun costo sfugge al tetto.

Le leve, in ordine di effetto:

1. **la raccolta eventi su Sonnet** pesa più di tutto il resto. Tenerla in
   batch dimezza il prezzo; spostarla su una fascia più economica va prima
   misurata sulla qualità dell'estrazione;
2. **il briefing** ha volume alto ma prezzo basso. Rinarra una regione solo
   se cambia la classe o dopo `LLM__BRIEFING_MIN_HOURS`: alzare quella soglia
   riduce le chiamate in proporzione;
3. **i modelli di punta** (`claude-opus-5-5`, `gpt-6.x-astra`) costano 4–5
   volte la fascia di ragionamento. Nessun ruolo di Limen li usa, e non
   servono.

## 5. Modelli locali: perché no, su questo host

| Opzione | Memoria | Esito |
|---|---|---|
| llama.cpp con un modello 4–8B quantizzato | 5–8 GB | Occupa tutti gli 8 GB di Docker. Su CPU dà pochi token al secondo, e il briefing regionale arriverebbe in minuti |
| IRENE (nowcast radar, PyTorch) | 7 GB riservati | Spenta: zero richieste e dpc-radar già in produzione |
| API cloud con tetto mensile | ~0 | **Scelta**: qualità migliore, spesa misurata a ogni chiamata, nessuna memoria occupata |

Un modello locale torna a valere la pena solo su una macchina con GPU o con
32 GB e più. Il codice è pronto: `LLM__PROVIDER=llamacpp` e il profilo
`inference` (vedi [`inference.md`](./inference.md)).
