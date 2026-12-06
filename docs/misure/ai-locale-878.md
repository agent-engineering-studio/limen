# AI locale e profilo solo locale — parte 1 (#878)

Data: 2026-12-06. Parte di #866, Master #884. Dipende da limen-agents#15
(rilasciata in limen-agents 0.7.0).

## Cosa cambia

| Pezzo | Comportamento |
|---|---|
| `LLM__LOCAL_ONLY=true` | Il resolver di limen-agents sceglie il motore locale anche con `ANTHROPIC_API_KEY`/`OPENAI_API_KEY`/Foundry nel `.env`. Default `false`: senza la variabile nulla cambia. |
| Contraddizioni di configurazione | Con il profilo attivo, un `LLM__PROVIDER` cloud, una `LLM__OLLAMA_API_KEY` (Ollama Cloud) o un ruolo / `LLM__LLAMACPP_MODEL` su un nome di `LLM__ANTHROPIC_MODELLI_GATEWAY` sono un `LlmFactoryError` all'avvio, come oggi una credenziale mancante. Non si risolvono mai andando al cloud. |
| Fallback del gateway verso il cloud | Il resolver non vede la configurazione di LiteLLM. Se il gateway risponde con un modello a pagamento (`x-litellm-model-name`: un alias di `LLM__ANTHROPIC_MODELLI_GATEWAY` o un id con prezzo, come `claude-haiku-5-5`), il client registra la spesa in `spesa_llm` (il tetto la vede), scarta la risposta, logga `llm.local_only.violato` e solleva: il chiamante ripiega sul testo deterministico. |
| Revisore di fedeltà e raccolta eventi | Vanno solo a Claude, fuori dal resolver: con il profilo restano `skipped` (`LLM__LOCAL_ONLY=true`). |
| `limen llm-check --capacita` | Per ogni modello locale dei ruoli: JSON mode e chiamata a uno strumento con due prompt sintetici (`limen_agents.llm.probe`), latenza, token, errori; una riga JSON per modello. I nomi a pagamento non si sondano. La spesa di ogni sonda va in `spesa_llm`, e un modello servito dal cloud fa fallire il comando. |
| Pin | `limen-agents ~=0.7.0` (era `~=0.6.5`). |

## Audit: dove Limen può raggiungere un cloud LLM

| Percorso | Prima | Con `LLM__LOCAL_ONLY=true` |
|---|---|---|
| Ruoli del workflow (RiskAnalyst, Briefing, …) via `resolve_llm_factory` | Una chiave cloud vince sul locale | Solo llama.cpp/Ollama locale |
| Gateway LiteLLM, nomi `fast-cloud`/`quality-cloud` | Budget mensile | Rifiutati all'avvio; un fallback a runtime viene scartato |
| Revisore di fedeltà (Message Batches, `anthropic` SDK) | Con chiave e modello dichiarato | Non parte |
| Raccolta eventi (estrattore Claude) | Con chiave e modello dichiarato | Non parte |
| Tool loop dell'analista (`EVIDENZE__STRUMENTI`) | Solo Anthropic/OpenAI/Foundry | Il provider è locale: ripiega sul piano della fase 1, come già oggi |
| Grounding KG, embedding | Sidecar locale | Invariato |

Nessun altro import di SDK cloud o URL di provider in `src/limen` (ricerca su
`anthropic`, `openai`, `api.anthropic.com`, `api.openai.com`).

## Inventario dei modelli locali dichiarati nel repository

Da `infra/inference/llama-swap.yaml`:

| Nome del gateway | File | Quantizzazione | Contesto |
|---|---|---|---|
| `chat-4b`, `extract-4b` | `Qwen3VL-4B-Instruct-Q4_K_M.gguf` | Q4_K_M | 32768 / 8192 |
| `chat-8b` | `Qwen3-8B-Q4_K_M.gguf` | Q4_K_M | 16384 |

**Risultato negativo:** nessuno dei due è fissato. Il repository non porta né
la revisione della sorgente né lo sha256 dei pesi. Con il controllo del
catalogo di limen-agents (`check_candidate`) non passerebbero come candidati,
perché manca una revisione fissa. Prima di usarli per il laboratorio vanno
annotati sull'host di inferenza: sorgente, revisione, sha256 del file e licenza
dei pesi letta dalla scheda del modello.

## Misure

**Nessun modello misurato.** Su questo host il gateway `:8091` non risponde.
`LLM__PROVIDER=anthropic` e la VM Docker da 8 GB è occupata dal laboratorio
(corse #826). Non ci sono latenze, validità JSON o tool calling da riportare,
e non ne invento. La misura si fa sull'host di inferenza (aes-inference-lab):

```bash
docker compose exec api limen llm-check --capacita
```

## GO / NO-GO

| Decisione | Esito | Perché |
|---|---|---|
| Profilo `LLM__LOCAL_ONLY` | **GO** (opt-in) | Test su resolver, gateway, lavori solo-Claude e CLI. Default spento. |
| Tool calling sul gateway locale | **NO-GO** finché `--capacita` non dà `tools_ok=true` su un modello fissato | Mai misurato |
| Un modello locale come planner del laboratorio (#870) | **Indeterminato** | Serve la suite di sviluppo annotata e la sonda sull'host di inferenza; finché manca, il programma YAML statico resta il ripiego |

## Rollback

`LLM__LOCAL_ONLY=false` (o assente) riporta la precedenza di prima. Il codice
non tocca lo scoring, le allerte né i dati: il revert della PR basta.

## Limiti

- Il profilo non legge la configurazione di LiteLLM. Un fallback del gateway
  verso il cloud costa la chiamata prima di essere scartato. Il rimedio vero è
  sul gateway: nessun `fallbacks` verso `*-cloud` nel profilo locale. Oggi
  `infra/inference/litellm.yaml` non ne ha.
- `--capacita` misura se il modello sa fare JSON e chiamare uno strumento, non
  se fa buone proposte. Quello lo dice la suite congelata di #870.
