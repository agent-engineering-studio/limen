# Limen 90 · Failure Intelligence (#832)

Stato al 7 dicembre 2026. Fa parte dell'epica #345. Lo strumento legge e basta:
nessuna tabella nuova, nessun cambio di punteggio o di soglia, nessun LLM.

## Cosa c'è

`limen failure-report` prende ogni evento del registro delle verifiche
(`verifiche_eventi`) e ogni comune-giorno con un'allerta spedita senza un
evento noto. Per ciascuno dice quale termine del breakdown ha tenuto il
punteggio sotto la classe che serviva, o sopra la soglia d'allerta. La causa
si calcola dai numeri salvati, con le stesse soglie degli YAML dei pericoli.

1. **Evidenza.** Per gli eventi si usa la misura congelata di `anticipo.sql`:
   le corse previsionali ≥ Moderato e il picco dello sweep orario, ognuno con
   i suoi `factors`. La diagnosi quindi regge anche quando la retention ha
   cancellato `risk_assessments`. Delle righe si prende la più alta fra quelle
   misurate; una riga non misurata vale solo il terreno e non deve nascondere
   una previsione misurata più bassa. Per le allerte si usa la riga dello sweep
   scritta per ultima prima dell'invio.
2. **Scomposizione.** La formula del pericolo si ricompone dai componenti
   salvati: frana `w_S·S + w_M·M + w_E·E + w_F·F + w_H·H`, con il cancello
   d'innesco; alluvione `suscettibilità × max(pluviale, fluviale)`, con la
   soglia minima; incendio `FWI_norm × (base + combustibile·f + pendenza·s)`,
   con il cancello «molto alto». Il punteggio ricostruito si confronta con
   quello salvato e uno scarto oltre 0,01 diventa il flag
   `reconstruction_mismatch`, non una causa. **In questa esecuzione non c'è
   nessuno scarto**: la formula ricomposta torna su tutte le 7.513 righe.
3. **Classe che serviva.** È una classe sopra il fondo del comune, e almeno
   Moderato: è la regola del §5 che separa un evento «anticipato» da un evento
   «mancato». Dalla formula si ricavano lo scarto dalla soglia e l'innesco che
   l'avrebbe raggiunta tenendo fermo il resto.
4. **Causa.** Si decide in quest'ordine:

| Causa | Quando |
|---|---|
| `history_missing` · `not_assessed` · `no_forecast_run` | evento non verificabile, con il motivo di `limen_core.verification.event_outcome`. È un problema della pipeline, non del modello |
| `unmeasured` | nessuna riga misurata: `measured()` falso, il caso «non misurato» |
| `no_evidence` | nessun breakdown da leggere |
| `late_signal` | la classe che serviva è stata raggiunta, ma solo nello sweep o troppo tardi |
| `background_ceiling` | anche con l'innesco al massimo, il terreno non arriva alla classe sopra il fondo. È un limite della scala e delle soglie |
| `static_unmapped` · `low_predisposition` | il terreno è troppo basso perché un innesco qualsiasi basti |
| `trigger_gate` | il cancello d'innesco della frana ha tagliato il punteggio |
| `trigger_below_threshold` | pioggia, portata o FWI sotto quello che serviva |
| `trigger_driven` · `predisposition_driven` · `other_component` | per le allerte e gli eventi colti: cosa ha spinto il punteggio. Per la frana, `predisposition_driven` vuol dire che il terreno fa almeno metà del punteggio |

I flag affiancano la causa senza sostituirla: `near_threshold` (scarto ≤ 0,05),
`imprecise_place` (P100), `imprecise_time` (T3), `missing_signals` (un segnale
del giorno non è arrivato), `unmapped`, `caine_fallback` (la frana ha usato
Caine mentre lo YAML vuole la cumulata relativa), `stale_factors` (il
breakdown dell'allerta viene da una riga di qualche ora prima, per via della
scrittura sparsa), `neighbour_above` (una cella entro 10 km, fuori dal comune,
aveva in previsione la classe che serviva).

Il **dossier** è il JSON accanto al report: un record per caso con `case`,
`hazard`, `kind`, `cause`, `flags`, `background`, `forecast_max`, `target`,
`gap`, `trigger_needed`, `note`, più l'evidenza (`source`, `at`, `cell`,
`score`, `class`, `horizon_h`) e la scomposizione (`reconstructed`,
`residual`, `trigger_name`, `trigger`, `predisposition`, `static_part`,
`trigger_part`, `other_part`, `ceiling`, `capped`, `trigger_fallback`,
`measured`, `mapped`, `missing_signals`, `signals` con i segnali grezzi:
innesco Caine/cumulata, API, umidità del suolo, mm e soglia, portata, FWI).

Per riprodurre:

```bash
LIMEN_FAILURE_AL=2026-12-06 uv run limen failure-report   # LIMEN_REPORTS_DIR per la cartella
```

Si è lanciato in sola lettura (`default_transaction_read_only=on`) sul
database di produzione, al commit `ede8c1b3`. Report e provenienza:
[`failure_report_2026-12-07.md`](failure_report_2026-12-07.md),
[`failure_report_2026-12-07.provenienza.json`](failure_report_2026-12-07.provenienza.json).
Il dossier JSON (11 MB, 7.513 record) non è nel repository: si rigenera con
lo stesso comando.

## I numeri

Registro dal 5/11 al 5/12/2026, 99 eventi. Allerte dal 6/11 al 6/12/2026.

### Eventi mancati (34)

| Causa | Frane | Alluvioni | Incendi | Totale |
|---|---|---|---|---|
| `trigger_below_threshold`: innesco sotto soglia | 26 | 2 | 1 | **29** |
| `background_ceiling`: fondo al tetto del terreno | 3 | 1 | 0 | **4** |
| `static_unmapped`: suscettibilità di ripiego | 0 | 1 | 0 | **1** |
| **Totale** | 29 | 4 | 1 | **34** |

**Frane (29).** Lo schema è sempre lo stesso.

- Il terreno fa la parte grande del punteggio. La quota mediana è il 63 %:
  `0,35·S` vale fra 0,26 e 0,33 sui versanti dove è successo l'evento. Per
  questo il fondo è già Moderato (20 eventi) o Alto (9).
- Per salire di una classe serviva un M fra 0,49 e 0,99. Quello previsto o
  visto stava fra 0,21 e 0,63.
- L'innesco vero e proprio, la componente Caine di M, ha mediana **0,09** ed è
  zero in 8 eventi su 29. M stava in piedi su API e umidità del suolo, non su
  una pioggia d'innesco prevista.
- Lo scarto mediano dalla soglia è 0,10. Solo due eventi stanno entro 0,05:
  Muggia (0,049) e Cortina d'Ampezzo (0,039).

I tre `background_ceiling` sono Carrara, Massa (23/11) e Benevento (5/12). Il
fondo era Alto, e `0,35·S + 0,40` resta sotto 0,75 per ogni S < 1: su quei
comuni il «Molto alto» non si raggiunge con la pioggia. È la scala, non il
dato.

**Alluvioni (4).**

- Castel Sant'Angelo (19/11), `background_ceiling`: fondo già Molto alto, con
  il ramo fluviale a 0,92 (portata 9,4 volte quella di riferimento). La
  previsione non poteva dire di più.
- Iglesias (25/11), `static_unmapped`: cella fuori dal mosaico ISPRA
  (suscettibilità 0,15), 3,1 mm di pioggia e nessuna portata.
- Fermignano (24/11): 15,6 mm contro una soglia di 40, nessuna portata (segnale
  `portata` mancante).
- Lodi (26/11): 42,9 mm, appena sopra la soglia di 40 ma lontano dalla
  saturazione di 120, quindi pluviale 0,05. La portata era a 1,44 volte il
  riferimento.

**Incendi (1).** Barga (5/12): FWI 4,7 (normalizzato 0,09), mentre per
Moderato ne serviva circa 0,28.

**Localizzazione.** Per nessuno dei 34 una cella entro 10 km, fuori dal
comune, aveva in previsione la classe che serviva: il flag `neighbour_above`
non scatta mai. Le celle vicine stanno al fondo come quelle del comune. Su
questo campione, quindi, i mancati non vengono da un errore di
localizzazione.

### Un'ipotesi verificabile emersa: le previsioni per cella della frana non usano la cumulata

Tutti i 29 mancati di frana hanno l'innesco da Caine (`caine_fallback`), anche
i 13 dopo il passaggio a `limen-deterministic-v1.1` del 25/11. Le allerte dello
stesso periodo usano invece quasi sempre la cumulata relativa. Una query in
sola lettura su `risk_assessments` lo conferma:

| Righe frana | giorno | righe | con `cumulata_norm` |
|---|---|---|---|
| previsione (+24/48/72 h) | 26/11 | 992.033 | 1.662 |
| previsione | 27/11 | 106.526 | 3.172 |
| previsione | 4/12 | 321.288 | **0** |
| sweep | 26/11 | 531.001 | 292.601 |
| sweep | 4/12 | 272.827 | 272.488 |

Tutte le celle hanno `pioggia_riferimento_mm` (312.550 su 312.550). La
cumulata manca quindi perché, nella finestra delle 24 ore prima del momento
previsto, il motore non trova ore di pioggia lette. Senza cumulata
`innesco_atteso` è falso e il cancello resta aperto: per la frana la
previsione segue la regola v1.0 (Caine), mentre lo sweep segue la v1.1. È
un'ipotesi da verificare nel codice della previsione per cella. La lasciamo a
#712 e non la correggiamo qui. Dalla tabella si vede anche che dal 28/11 al
3/12 non c'è nessuna riga di previsione: il worker era fermo, ed è la causa
dei `no_forecast_run`.

Anche Benevento (5/12) va guardato: la sua corsa previsionale ha API e
umidità del suolo esattamente a 0,5, il valore neutro dei segnali mancanti.
Però la riga non registra i suoi `segnali`, e il flag `missing_signals` non
può accendersi.

### Eventi non verificabili (47)

| Causa | Frane | Alluvioni | Incendi | Totale |
|---|---|---|---|---|
| `history_missing` | 18 | 9 | 2 | **29** |
| `not_assessed` | 6 | 1 | 1 | **8** |
| `no_forecast_run` | 5 | 2 | 2 | **9** |
| `unmeasured` | 0 | 0 | 1 | **1** |

Nessuno di questi è un errore del modello. Ventinove eventi vengono da prima
dello storico, cioè dall'installazione del 4-6/11. Gli altri diciotto sono
buchi della pipeline: job fermi, il worker spento dal 28/11 al 3/12, il meteo
mancante a Roccaforte Mondovì.

### Eventi colti (18)

Diciassette sono `trigger_driven`: 11 alluvioni, 3 frane, 3 incendi. Uno solo,
Quincinetto (28/11, frana, colto in contemporanea), è `predisposition_driven`:
S vale 0,91 e M 0,53, e il terreno fa più di metà del punteggio.

### Allerte senza evento noto (7.414 comuni-giorno)

| Causa | Frane | Alluvioni | Incendi | Totale |
|---|---|---|---|---|
| `trigger_driven` | 1.324 | 4.682 | 223 | **6.229** |
| `predisposition_driven` | 1.170 | 0 | 0 | **1.170** |
| `unknown` (riga del 6/11 non rileggibile) | 13 | 0 | 0 | **13** |
| `unmeasured` | 2 | 0 | 0 | **2** |

- **Frane (2.509).** Prima del cancello v1.1 (fino al 24/11) l'allerta era
  `predisposition_driven` in 815 casi su 963, l'85 %. Dal 25/11 lo è in 355 su
  1.546, il 23 %. È l'effetto del cancello, misurato sulle allerte vere e non
  sul backtest. Il 64 % delle allerte (1.605) supera la soglia di Alto di meno
  di 0,05. Due allerte del 5/12 (Vico Equense, Positano) sono partite su righe
  **non misurate**, senza pioggia: lì l'allerta viene dal solo terreno, e il
  fatto va guardato insieme al gate `alerts.min_predisposition`.
- **Alluvioni (4.682).** Per costruzione sono tutte `trigger_driven`: la
  suscettibilità moltiplica e non spinge mai da sola. Il ramo pluviale ne spinge
  3.118, il fluviale 1.564. In 1.526 manca il segnale `portata`, 136 celle sono
  fuori dal mosaico e 1.233 allerte stanno entro 0,05 dalla soglia.
- **Incendi (223).** Tutte `trigger_driven` (FWI). 142 sono del 23/11, il
  giorno di Quartu Sant'Elena, e 112 stanno entro 0,05 dalla soglia.

## Limiti

- **«Senza evento noto» non vuol dire «falso allarme».** Per novembre 2026 le
  fonti sono solo la cronaca (99 eventi) e otto perimetri EFFIS. Le 7.414
  allerte sono candidati falsi allarmi, un limite superiore. Il catalogo del
  #825 non ha ancora fonti indipendenti per il 2026.
- **La cella è quella del picco, non quella dell'evento.** Gli eventi sono
  localizzati al comune (P10), e l'evidenza è la cella con il punteggio più
  alto del comune. Se l'evento è caduto altrove nel comune, il suo innesco può
  essere stato diverso.
- **Sotto Moderato le previsioni non si salvano.** Per 4 frane del 19/11 e per
  tutti i mancati di alluvione e incendio l'evidenza è lo sweep orario, quindi
  il «presente» e non la previsione dei giorni prima.
- **Scrittura sparsa.** Il breakdown di un'allerta può essere di qualche ora
  prima dell'allerta, se la classe non è cambiata (`stale_factors`: 265 frane,
  567 alluvioni, 7 incendi). Lo scarto di punteggio medio è sotto 0,004.
- **Soglie di oggi su righe di ieri.** La diagnosi usa gli YAML correnti
  (`limen-deterministic-v1.1`, `flood-v1.4.0`, `wildfire-v1.1.1`) anche su
  righe precedenti. Il controllo della ricostruzione non trova scarti, ma le
  classi che servivano sono lette con i tagli di oggi.
- **Bias delle etichette.** 30 dei 34 mancati hanno l'ora a precisione T3
  (giornata) e due il luogo a P100. Che l'evento sia caduto proprio nelle ore
  previste non è verificabile.
- **Numeri piccoli.** 34 mancati, 18 colti. Sono aneddoti ordinati per causa,
  non una stima con intervallo, e molti cadono nelle stesse perturbazioni.

## Cosa resta del piano di #832

- Fatti:
  - l'audit e il riuso di `verifiche_eventi`, `anticipo.sql`, `event_outcome`
    e della forma del catalogo;
  - la tassonomia deterministica, con l'errore di localizzazione misurato via
    `neighbour_peaks`;
  - il dossier per caso, con forecast, osservazioni, fonte, versioni, soglie,
    scarti e dati mancanti;
  - il campione di veri positivi e di falsi positivi candidati.
- **Non fatto:** l'agente che propone cause e analoghi citando il dossier,
  con lo stato ipotesi/confermato. La sua valutazione sui revisori (accuratezza
  delle cause, fedeltà delle citazioni, ipotesi poi validate) richiede un
  campione annotato da persone, che non c'è.
- **Anti-leakage.** La diagnosi è post-evento: legge previsioni già emesse, non
  produce feature e non tocca l'holdout del laboratorio. Nessun suo numero
  deve entrare in un addestramento.

## Decisione

**GO** per il report deterministico come strumento di diagnosi: è
riproducibile, si ricostruisce senza scarti, non usa LLM e non scrive niente.
**Nessuna decisione** sul resto del criterio di #832, cioè cause e citazioni
validate su un campione annotato: lo decide una persona, dopo l'annotazione.
Le due ipotesi nuove vanno verificate prima di cambiare qualsiasi soglia:

1. la previsione per cella della frana senza cumulata (→ #712);
2. il tetto di scala per i comuni con fondo Alto (→ #712 e #345).
