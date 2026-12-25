# Reale, previsto e bollettino — piano della #1054

> Esecuzione: `superpowers:executing-plans`. I passi usano `- [ ]`.

**Scopo:** dire, sulle frane e sugli allagamenti veri, quanti ne ha visti Limen il giorno prima, quanti il bollettino della Protezione Civile e quanti nessuno dei due.

**Come:** solo previsioni **salvate prima dell'evento**, dal 24/12/2026 in avanti. Nessuna API di terze parti e nessun ricalcolo del passato (deciso dall'utente il 25/12/2026). Il fact check quotidiano raccoglie gli eventi; un rapporto li confronta.

## Vincoli
- Fonti: il database di Limen e l'archivio ufficiale dei bollettini. Nient'altro.
- Mancante non è calmo: previsione assente, comune non misurato e bollettino assente si contano a parte.
- Solo misura: nessun punteggio, soglia o allerta cambia.
- Solo le informazioni uscite prima della mezzanotte che apre il giorno dell'evento.

## Regole fissate prima di guardare i risultati

| Cosa | Regola |
|---|---|
| Limen avvisa | riga a +24 ore di `comune_alerts` con `alert` vero per almeno un comune dell'evento |
| Bollettino avvisa | almeno giallo per il giorno dopo: rischio idrogeologico per le frane, il più alto fra idraulico e idrogeologico per gli allagamenti |
| Eventi | `verifiche_eventi`, tutti gli esiti |
| Evento confrontabile | tutti i suoi comuni hanno una previsione valida e una zona nel bollettino (fissato il 25/12/2026, con zero eventi nel registro) |
| Fine del periodo | quattro giorni fa: il fact check cerca gli eventi fino a tre giorni indietro |
| Campione minimo | 30 eventi confrontabili da 10 episodi per pericolo (`benchmark.yaml`); sotto, INCONCLUSIVE |
| Episodio | eventi a meno di 48 ore l'uno dall'altro (`catalogo_verita.yaml`) |
| Incertezza | bootstrap per episodio, 2.000 repliche, seme 345 |
| Falsi allarmi e tasso di base | per zona di allerta e giorno, uguali per Limen e bollettino |

## Compito 1 — Fact check con il bollettino (questa PR)
- [x] `limen bulletin-check ISTAT PERICOLO QUANDO`, sola lettura, con i quattro casi e «non confrontabile».
- [x] Il bollettino del giorno prima viene dall'archivio ufficiale: in `dpc_allerte` quello del giorno stesso lo sostituisce.
- [x] La skill registra il confronto dentro `misura.confronto` e ha il suo modo pianificato.
- [ ] Attività delle 11:00 creata dall'utente nell'app.

## Compito 2 — Il rapporto (questa PR; il rapporto si pubblica quando ci sono i casi)
**File:** `src/limen/cli/forecast_vs_bulletin.py`, parte pura accanto a `core/confronto_bollettino.py`.
- [x] `limen forecast-vs-bulletin`: quattro casi, colti, mancati, anticipo, tasso di base, intervalli, non confrontabili. Un file CSV dei disaccordi per la #1055.
- [x] Zone-giorno senza eventi: avvisi di Limen e del bollettino, per i falsi allarmi.
- [x] Sotto il campione minimo il titolo del rapporto è INCONCLUSIVE.
- [x] Incendi: solo reale contro Limen.

## Quando si chiude la #1054
Con il rapporto pubblicato. INCONCLUSIVE è ammesso dalla issue solo se i casi sono sotto il minimo: si dichiara, non si aggira.

## Limiti da scrivere nel rapporto
- Gli eventi vengono dalla stampa: quelli piccoli o in zone poco abitate mancano. I falsi allarmi sono sovrastimati per entrambi.
- L'ultima previsione di Limen può essere di qualche ora più recente del bollettino: si riportano le due ore.
- La riga a +24 ore guarda un'ora sola, quella dell'ultima corsa del giorno prima; il bollettino vale per tutto il giorno. Per una frana delle 3 di notte Limen parte svantaggiato.
- Una corsa finita dopo mezzanotte sostituisce la previsione valida: quei casi si contano come «scritta a giorno iniziato».
- Il rischio temporali del bollettino non conta come avviso, ma si registra: può gonfiare «solo Limen».
- Il motore può cambiare durante la raccolta: ogni riga porta la versione dei parametri con cui è nata.
