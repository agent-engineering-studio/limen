# Promozione controllata dei parametri del laboratorio (#880)

Data: 7/12/2026. Parte di #866. Decisione: **GO per il meccanismo in prova**
(`LAB__APPLY=false`). L'attivazione resta di fatto bloccata finché manca la
prova prospettica (#876).

## Cosa c'è

| Pezzo | Dove |
|---|---|
| Policy (limiti tipizzati, cadenza, prova prospettica, rollback) | `src/limen/config/parameter_promotion.yaml` |
| Decisione pura, deterministica | `src/limen/core/parameter_promotion.py` (`decide`, `rollback_reasons`) |
| Registro versionato e audit | migrazione `111_lab_parameters.sql`, `data/repos/lab_parameters_repo.py` |
| Proposta a fine ricerca | `cli/lab_params.consider_experiment`, chiamata dal runner di `limen-lab` |
| Gate sulla prova della regola proposta | `core/alert_rule_search.gate_on_test` → `gate_on_test` nelle metriche di `tune-alert-rule` |
| Comandi dell'operatore | `limen lab params list`, `approve ID --note …`, `rollback --hazard H --reason …` |
| Lettura | `GET /api/lab/applicazioni`, MCP `lab_applicazioni`, pagina `#/laboratorio` |

## Ruoli

1. **Proposta.** Una ricerca finita registra la regola migliore e il gate
   del benchmark sui giorni di prova. Anche la prova si ferma prima del
   periodo sigillato, che la ricerca non vede mai.
2. **Validazione.** `decide` restituisce `reject`, `hold` o `activate` con i
   motivi:

   | Esito | Quando |
   |---|---|
   | `reject` | Fuori dai limiti, tipo non ammesso, uguale alla versione attiva, gate NO_GO, prova prospettica peggiore |
   | `hold` | Gate INDETERMINATE (campione piccolo, frequente per le alluvioni), meno di 7 giorni dall'ultima modifica, prova prospettica assente, troppo vecchia o con meno di 30 eventi / 10 episodi |
   | `activate` | Tutti i controlli sono `True` |
3. **Autorizzazione.** `LAB__APPLY` oppure l'approvazione dell'operatore.
   Nessun YAML, tag MLflow o accesso al worker la sostituisce.

## Prove

- `tests/unit/test_parameter_promotion.py`: ogni ramo della policy, i limiti
  tipizzati (bool non è int, chiavi in più o in meno), la cadenza, il campione
  prospettico per episodi, il rollback su carico (sempre) e su recall (solo
  con campione).
- `tests/unit/test_alert_rule_search.py`: il gate sulla prova è appaiato. La
  regola di oggi contro sé stessa dà differenza 0 e `improvement` False.
- `tests/integration/test_lab_parameters_repo.py`:
  - la proposta è idempotente;
  - il compare-and-swap rifiuta una versione attiva cambiata;
  - di due attivazioni concorrenti ne vince una sola;
  - l'indice impedisce due versioni attive anche con un UPDATE fatto a mano;
  - un crash prima dell'audit annulla anche lo scambio, senza scritture
    parziali;
  - il rollback rimette la versione precedente, poi nessuna;
  - una decisione in prova non conta per la cadenza.
- `tests/integration/test_lab_role.py`: `limen_lab` scrive solo coda,
  esposizioni e registro.

## Limiti e risultati negativi

- **Nessuna attivazione possibile oggi.** Senza l'ombra prospettica (#876)
  `prospective` è sempre `None`, quindi ogni proposta resta in `hold`. È
  voluto: il gate sulla prova è retrospettivo, e la prova è già stata vista
  dal benchmark.
- **Allerte pubbliche.** Una versione attiva non le cambia. Collegarla alle
  allerte pubbliche è un ADR separato (`docs/architecture.md`), perché
  sposterebbe il V1 champion senza backtest §2.5.
- **Holdout esauriti.** La rotazione degli holdout spesi non è in questa
  issue: con il budget a 3 tentativi per pericolo resta un'operazione
  manuale, con una migrazione nuova.
- **Notifica.** Un'attivazione o un rollback scrivono `lab.params.activated`
  nei log e una riga nell'audit, visibile nella pagina. Il canale Telegram o
  email non è collegato.
