# Reale, previsto e bollettino — piano della #1054

> Esecuzione: `superpowers:executing-plans`, un compito alla volta. I passi usano `- [ ]`.

**Scopo:** dire, sulle frane del 2024, quante ne avrebbe viste Limen il giorno prima, quante il bollettino della Protezione Civile e quante nessuno dei due.

**Come:** il backtest esistente rigioca il motore V1 con la pioggia *prevista allora*; i bollettini dello stesso giorno si leggono dall'archivio pubblico; un confronto puro mette le due previsioni sulle stesse zone e sugli stessi giorni. Solo misura: nessun punteggio, soglia o allerta cambia.

**Fonte dei requisiti:** issue #1054 e tabella della #1053.

## Vincoli

- Finestra: giorni dal 5/2/2024 al 31/12/2024. L'archivio delle previsioni comincia il 1/2/2024 e le frane catalogate finiscono il 31/12/2024.
- È dentro il periodo di prova delle frane (`catalogo_verita.yaml`): non si tara niente su questi giorni.
- Il motore è quello di oggi, non quello del 2024. Il rapporto dice «come avrebbe previsto», mai «ha previsto».
- Mancante non è calmo: bollettino assente, pioggia assente e zona non misurata si contano a parte.
- Allagamenti fuori: zero eventi verificati.
- Richieste esterne solo tramite `_http`. File scaricati solo su CrucialHD. Nessuna scrittura nel database, nessuna migrazione.

## Regole fissate prima di guardare i risultati

| Cosa | Regola |
|---|---|
| Unità | zona di allerta per giorno italiano, con le zone disegnate nel bollettino di quel giorno |
| Evento | almeno una frana catalogata nella zona in quel giorno (precisione della data T1, T2 o T3) |
| Limen avvisa | almeno un comune della zona ha valore del giorno ≥ 0,35, cioè la regola in vigore (`alert_rule.yaml`) |
| Bollettino avvisa | livello **idrogeologico** almeno giallo per «domani» |
| Non misurato | nessuna cella misurata nella zona, oppure bollettino assente |
| Campione minimo | 30 eventi da 10 episodi, come in `benchmark.yaml`; sotto, INCONCLUSIVE |
| Incertezza | bootstrap per episodio, 2.000 repliche, seme 345 (`benchmark.yaml`) |

**Seconda lettura, a parità di allarmi.** Con una sola regola vince chi avvisa di più. Si riporta anche la quota di eventi colti da Limen quando avvisa lo stesso numero di zone-giorno del bollettino. È descrittiva: quella soglia non diventa un parametro.

**Niente informazioni dal futuro.** Il bollettino esce verso le 15 del giorno prima. `precipitation_previous_day1` è la previsione di 24 ore prima di *ciascuna ora*: per le ore serali sarebbe uscita dopo il bollettino. Quindi, per ogni ora valida:
- si usa `previous_day1` solo se l'ora meno 24 ore cade almeno 6 ore prima dell'emissione del bollettino (tempo perché la corsa del modello sia disponibile);
- altrimenti `previous_day2`;
- le ore già trascorse all'emissione restano della rianalisi, come gli antecedenti in esercizio;
- la rianalisi è più precisa delle osservazioni disponibili quel giorno: è un vantaggio per Limen e va scritto nel rapporto.

## Dati da scaricare

| Fonte | Quanto | Costo |
|---|---|---|
| Open-Meteo, archivio pubblico delle previsioni passate | 734 nodi, 11 mesi, 3 serie | stima 17.600 chiamate conteggiate (734 × 24 quindicine); il tetto gratuito è 10.000 al giorno, quindi 2–3 giorni a lotti di 6.000 |
| Protezione Civile, bollettini su GitHub | 340 file «domani» in TopoJSON, 312 MB | gratuito, CC BY 4.0 |

La stima di Open-Meteo si verifica su 10 nodi prima di partire. La cache è per nodo: un'interruzione non ripaga ciò che c'è già. L'API pubblica è gratuita per uso **non commerciale**.

## Compiti

### 1. Pioggia prevista senza informazioni dal futuro
**File:** `src/limen/cli/pioggia_emessa.py`, `src/limen/cli/backtest.py`, test unitari accanto a quelli esistenti.
**Produce:** `variabile_per_ora(ora: datetime, emissione: datetime) -> str | None` (`None` = rianalisi) e la modalità `LIMEN_BACKTEST_ANTICIPO=bollettino`.
- [ ] Test: emissione alle 14:00 UTC del giorno prima; ora valida 06:00 → `previous_day1`; 10:00 → `previous_day2`; 13:00 del giorno prima → `None`.
- [ ] Test: cambio dell'ora legale; il giorno resta quello italiano.
- [ ] Test: le modalità 24, 48 e 72 danno gli stessi numeri di oggi.
- [ ] Codice, test verdi, commit.

### 2. Bollettini storici
**File:** nuovo `src/limen/integrations/dpc/archivio_bollettini.py`, test con un file vero ridotto.
**Produce:** `async def bollettino_per(giorno: date, cartella: Path) -> Bollettino | None`, con emissione, zone e livello idrogeologico.
- [ ] Test: più bollettini nello stesso giorno → l'ultimo emesso entro la mezzanotte italiana.
- [ ] Test: giorno senza file → `None`, mai verde.
- [ ] Test: il secondo giro non scarica niente.
- [ ] Codice, test verdi, commit.

### 3. Il confronto, puro
**File:** nuovo `src/limen/core/reale_previsto.py`, test unitari.
**Consuma:** la serie comune-giorno del backtest, le zone e i livelli del compito 2, gli eventi di `build_catalogue`.
**Produce:** `confronta(...) -> Confronto` con i quattro casi, colti, mancati, falsi allarmi, tasso di base, anticipo in ore, non misurati e intervalli.
- [ ] Test: un esempio a mano per ciascuno dei quattro casi.
- [ ] Test: zona non misurata e bollettino assente fuori dai conti, nei loro contatori.
- [ ] Test: due frane nella stessa zona e giorno sono un evento.
- [ ] Test: sotto 30 eventi o 10 episodi → INCONCLUSIVE.
- [ ] Codice, test verdi, commit.

### 4. Comando e rapporto
**File:** nuovo `src/limen/cli/reale_previsto.py`, registrazione in `cli/main.py` e `core/command_names.py`, runbook.
**Produce:** `limen forecast-vs-bulletin`, che scrive il rapporto e un CSV dei disaccordi per la #1055.
- [ ] Prova su Liguria, un mese; confronto a mano di tre zone-giorno.
- [ ] Scaricamento a lotti, poi le 20 regioni **una alla volta**, a priorità bassa.
- [ ] Rapporto con la sezione dei limiti, archiviato con `limen archive-report`.
- [ ] Gate completo, `invariant-reviewer`, PR.

### 5. Incendi: reale contro Limen
Il bollettino non copre gli incendi.
- [ ] Riga nel rapporto con i risultati di `backtest-wildfire` già in `docs/misure/`, con periodo e tasso di base. Nessun calcolo nuovo.

## Limiti da scrivere nel rapporto
- «Nessuna frana catalogata» non vuol dire nessuna frana: i falsi allarmi sono sovrastimati, per entrambi.
- Il bollettino valuta anche altri effetti al suolo, non solo le frane.
- Undici mesi di un solo anno: i risultati per regione avranno intervalli larghi.
- I fattori statici sono di oggi; se una mappa di suscettibilità conosce già frane del 2024, Limen è avvantaggiato. Va controllata la data delle fonti.

## Quando si ferma
Se la stima delle chiamate supera 25.000, o se manca più del 5% delle ore di pioggia, ci si ferma e lo si dice.
