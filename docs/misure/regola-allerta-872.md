# Ricerca vincolata della regola d'allerta (#872)

## Cosa si cerca, e cosa no

La ricerca non tocca il motore né lo YAML del pericolo. Lavora sulle serie
comune-giorno che i backtest hanno già scritto (#826, #894) e cerca la **regola
d'allerta**: come il punteggio giornaliero di un comune diventa la grandezza
confrontata con la soglia. Lo spazio è chiuso, tipizzato e versionato
(`config/alert_rule_search.yaml`):

| parametro | valori | che cosa fa |
|---|---|---|
| `aggregation` | `day`, `max`, `mean`, `ewma` | `day` è la regola di oggi, il baseline |
| `window_days` | 1–5 | gli ultimi giorni letti da `max` e `mean` |
| `decay` | 0,1–0,9 | il peso del giorno nuovo in `ewma` |

Le regole sono **causali**: il giorno d legge solo d e i giorni prima. Un giorno
non misurato resta non misurato con ogni regola: nessuna riempie i buchi col
passato, e `ewma` riparte dopo ogni buco. Così gli eventi giudicabili e
l'anticipo sono quelli della serie grezza, e ogni candidato si confronta con la
regola di oggi sugli stessi eventi. I parametri che una regola non usa vengono
normalizzati, così due candidati uguali in sostanza si valutano una volta sola.

La soglia **non** è un parametro della ricerca. Per ogni regola la sceglie il
carico, al più il 10 % dei comuni-giorno di calibrazione (`soglia_calibrata`),
senza guardare gli eventi. Una soglia infinita, cioè nessuna allerta, è una
misura con recall zero, non una soglia mancante.

## Solo calibrazione

L'evaluator legge i giorni e gli eventi del periodo di calibrazione del
catalogo (#825). La CLI toglie anche i giorni dal periodo sigillato della #873
in poi. Il periodo di prova non si legge mai, quindi nessun risultato della
ricerca porta informazione dalla prova. Nel laboratorio il comando
`tune-alert-rule` registra la sua esposizione senza spendere tentativi finali.

## Obiettivi e vincoli

- **Obiettivo:** la recall con anticipo dimostrato sugli eventi di
  calibrazione.
- **Fronte di Pareto:** recall contro carico, senza scalarizzarli.
- **Vincoli**, controllati su ogni candidato:
  - carico ≤ 10 % (esatto);
  - campione di almeno `min_events` eventi giudicabili da `min_episodes`
    episodi, come il gate;
  - gli stessi comuni-giorno non misurati del baseline;
  - nessuna regione con almeno `min_subgroup_events` eventi che perde più di
    `subgroup_margin` rispetto alla regola di oggi.
- **Esiti** (`limen_ml.optimize`, limen-ml#12): ammissibile, fuori vincolo,
  non valutabile, fallita. Un campione piccolo o una soglia non calcolabile
  danno «non valutabile», mai zero e mai un passaggio.
- **Robustezza:** si riporta la recall della regola migliore e di quella di
  oggi su quattro fold di episodi. La soglia resta quella di tutta la
  calibrazione: i fold dicono se la regola regge su episodi diversi o vive di
  uno solo.

## ADR: Optuna (TPE) oppure grid e random

**Decisione:** TPE è il campionatore di default, ma ogni ricerca va confrontata
con grid e random allo stesso budget e sugli stessi semi (`LIMEN_TUNE_COMPARE=1`).
TPE resta solo se batte random sui dati di Limen.

**Su un problema sintetico** (limen-ml#22, 192 punti di griglia, budget 30,
20 semi), la mediana del migliore trovato è:

| campionatore | migliore |
|---|---|
| TPE | 0,564 |
| random | 0,553 |
| grid (permutazione) | 0,504 |

TPE ha un vantaggio piccolo, e nel seme peggiore fa meno di random. Random e
TPE battono anche la griglia esaustiva, perché l'ottimo è continuo. Il costo di
TPE (circa 50 ms a prova) è trascurabile rispetto a una valutazione.

## Esito

**Da misurare.** La corsa «#872 Regola d'allerta frane» è nel programma del
laboratorio a priorità -3: parte dopo le serie della #894 e il loro benchmark.
Il report entrerà qui con l'esito GO / NO-GO.

- GO alla #880 solo se la regola migliore batte quella di oggi in calibrazione,
  regge sui fold di episodi **e** poi passa il gate del benchmark sul periodo
  di prova.
- Nessuna applicazione automatica prima della #880.

## Limiti

- La ricerca è solo sulla regola d'allerta: pesi e soglie del motore
  richiedono un backtest per candidato e restano fuori.
- Gli eventi di calibrazione frane sono pochi, quindi il vincolo sul campione
  può rendere «non valutabile» un'intera ricerca. È un risultato, non un
  errore da aggirare.
