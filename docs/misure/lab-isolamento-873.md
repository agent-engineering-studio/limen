# Laboratorio: isolamento, credenziali ed esposizione dei periodi — parte 1 (#873)

Data: 2026-12-06. Parte di #866, Master #884, Fase 0. Audit sul deploy
sha-52c478f (migrazione 108). Nessuna promozione, nessun cambio di soglie.

## Cosa cambia in questa parte

| Pezzo | Comportamento |
|---|---|
| `credenziale_esclusa` / `CREDENZIALI_DI_MISURA` (`core/lab.py`) | Una variabile con `KEY`, `TOKEN`, `PASSWORD`, `SECRET` o `DSN` nel nome non entra in una corsa. Fanno eccezione il database delle misure (`DB__CONNECTION_STRING`) e le fonti dei dati (`COPERNICUS__`, `EGMS`, `FIRMS`, `OBJECT_STORE__`, `OPENMETEO__`, `MLFLOW_`). È un elenco di permessi, non di divieti: una credenziale nuova resta fuori finché non si dichiara. |
| `ambiente()` (`cli/lab.py`) | Il figlio perde, oltre alle variabili di misura della shell, le credenziali escluse. |
| Compose, servizio `lab` | Il runner stesso riceve vuote le chiavi dei modelli, il token d'installazione, la password della posta, quella dei sensori dei cittadini e quella delle tile. Le password dei ruoli le imposta solo l'API (`imposta_password_dei_ruoli`) e salta i valori vuoti. |

Ha effetto solo dopo un deploy: chi decide quando è l'utente.

## Audit (6/12/2026, container `limen-lab`)

### 1. Credenziali nel laboratorio — corretto qui

Nomi presenti nell'ambiente del container, valori mai letti:

- `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `LLM__FEDELTA_ANTHROPIC_API_KEY`,
  `LLM__LLAMACPP_API_KEY`, `LLM__OLLAMA_API_KEY`;
- `INSTALLAZIONE__TOKEN`, `NOTIFICATIONS__EMAIL__USERNAME`/`PASSWORD`;
- `IOT__CITTADINI__DB_PASSWORD`, `DB__TILES_PASSWORD`,
  `GEOSERVER_SOURCE__DB_DSN`;
- di misura: `DB__CONNECTION_STRING`, `COPERNICUS__EWDS_KEY`,
  `EGMS_SERVICE_KEY(_FILE)`, `FIRMS_MAP_KEY`.

Fino a oggi ogni corsa ereditava tutto, tranne i prefissi di misura. Un
planner (#870) o un report che legge l'ambiente avrebbe visto le chiavi di
Claude e il token d'installazione. Con questa parte vede solo quelle di misura.

### 2. Ruolo del database — aperto

Il laboratorio e le sue corse si collegano come `limen`, che è **superuser**
(`rolsuper = t`). Esistono `limen_tiles` e `limen_ingestore`, ristretti, ma non
un ruolo del laboratorio. Una corsa può quindi scrivere su `risk_assessments`,
sugli esiti degli esperimenti di altre corse e sui ruoli.

**Parte 2:** un ruolo `limen_lab`, con lettura sui dati e scrittura solo su
`esperimenti*`. Per il validatore, un ruolo separato che legga il periodo
sigillato. Serve una migrazione e un cambio di compose.

### 3. Cartelle comuni — aperto, con un difetto trovato e corretto a parte

Tutte le corse scrivono sotto lo stesso volume (`reports/lab`). Il benchmark
legge le serie con un glob che attraversa le cartelle di tutte le corse. Con
la 108 le corse scrivono in `<id>/<tentativo>/`, e il glob `lab/*/` del
programma **non vedeva più** le serie di prova 2024: il benchmark 34 avrebbe
letto solo la calibrazione 2019. Corretto in PR #889; al deploy va annullata
la riga 34. Resta il problema di fondo: un glob non dice quali corse entrano
in una misura.

**Parte 2:** il benchmark riceve le serie per identificativo di esperimento e
tentativo finito (DAG di #871), non per glob. Il validatore deve avere un
volume suo, che il planner non monta.

### 4. Esposizione dei periodi congelati — nessun periodo di prova è vergine

Periodi del catalogo della verità (`catalogo_verita_2026-12-05.md`) confrontati
con quanto il laboratorio e i report in `docs/misure` hanno già letto:

| Pericolo | Prova (catalogo) | Già consultato | Stato |
|---|---|---|---|
| Frane | 2020-01-01 → 2024-12-31 | Backtest 2024 di Liguria, Lombardia e Piemonte (#826, corse 31–33, in corso o in coda) | Esposto dal benchmark #826, che è la misura prevista: va registrato come **un tentativo consumato** |
| Alluvioni | 2024-07-01 → 2026-06-30 | Backtest-flood Emilia-Romagna 2023-04→2024-10 e Lombardia 2024-04→2025-09 (righe finite) | **Esposto** |
| Incendi | 2021-01-01 → 2025-12-31 | Backtest-wildfire 2024 e 2025 su otto regioni del Nord (`docs/misure`), 2025 Liguria e Lombardia nel laboratorio. La tabella `fuel` di `wildfire.yaml` è calibrata sui backtest 2024-2026 (CLAUDE.md) | **Esposto, e usato per calibrare** |
| Incendi | esercizio 2026-01-01 → | Backtest-wildfire 2026-01-01→2026-11-25 su otto regioni | **Esposto anche l'esercizio** |

Conseguenza: oggi una prova finale su incendi e alluvioni non è una prova
sigillata. Il GO/NO-GO che ne uscisse è **indeterminato**, non un PASS.

Campioni di prova (catalogo del 5/12, da ricontrollare al momento della
misura): frane 1788 episodi, alluvioni 11, incendi 291. Per le alluvioni
mancano 289 episodi all'obiettivo di 300.

**Parte 2:**

- un registro di esposizione versionato: periodo, pericolo, regione,
  esperimento e tentativo;
- un periodo sigillato nuovo, prospettico, che parte dalla data di
  congelamento;
- un budget di tentativi finali dichiarato prima.

### 5. Gate statistici stretti — bloccato

`strict_cutoff`, `recall_cutoff` ed `eligibility()` stanno in limen-core
(core#70/#71, unite) ma **la 0.17 non è rilasciata**. limen-ml 0.2.0 (metriche
strette, split espliciti) è rilasciata, ma il gate deterministico di #873 ha
bisogno di tutte e due. Si integra dopo il rilascio di limen-core 0.17 e il
bump di `limen-core<0.17` in limen-ml e limen-agents.

## GO / NO-GO

| Decisione | Esito |
|---|---|
| Credenziali escluse dalle corse | **GO**: allow-list, test sui nomi reali del container |
| Planner con accesso al laboratorio (#870) | **NO-GO** finché restano aperti i punti 2 (superuser) e 3 (volume comune) |
| Prova finale sigillata per incendi e alluvioni | **Indeterminato**: i periodi di prova sono già esposti |

## Rollback

Revert della PR. Le corse tornano a ereditare l'ambiente intero, e il compose
torna a passare le credenziali al laboratorio. Nessuna migrazione.

## Parte 2: holdout sigillato e budget dei tentativi finali (migrazione 109)

- **Congelamento.** Dal 7/12/2026 ogni pericolo ha un periodo sigillato aperto
  (`lab_holdouts`), con tre tentativi finali. Il periodo inizia quel giorno:
  oggi nessun periodo passato è vergine (vedi sopra), quindi la prova intatta
  sono gli eventi da qui in avanti.
- **Registro delle esposizioni.** Prima di partire, ogni corsa scrive in
  `lab_exposures` la finestra di date che legge. Un comando senza finestra,
  come un report o il catalogo, legge fino a oggi. Una finestra senza fine
  conta fino a oggi.
- **Budget.** Un backtest la cui finestra tocca il periodo sigillato del suo
  pericolo è un tentativo finale. Quando il budget è finito il runner chiude
  la corsa come fallita senza farla partire. Una corsa caduta e ripetuta
  conta una volta sola, perché il conteggio è per esperimento.
- **Rotazione.** Quando un periodo è speso (`spent_at`) entra nella
  calibrazione e se ne apre uno nuovo. La scrive #880, insieme
  all'applicazione automatica.
- **Gate.** Il verdetto GO / NO_GO / INDETERMINATE dello sfidante è nella PR
  del benchmark (#903).
- **Ruolo `limen_lab` (migrazione 110).** Legge le tabelle che ci sono oggi in
  `public` e in `sorgenti`, tranne i dati dei sensori dei cittadini. Una
  tabella nuova non gli è concessa finché una migrazione non lo dice, e un
  test fallisce se il ruolo legge una colonna personale o una chiave.
  Scrive solo `esperimenti`, `esperimenti_tentativi` e `lab_exposures`.
  `lab_holdouts` la legge e basta, quindi il laboratorio non può allargarsi il
  budget. Si attiva con `DB__LAB_PASSWORD` nel `.env`: `nuovo_host.sh` la
  genera, l'API la imposta sul ruolo all'avvio e la compose collega `lab` e
  `lab-api` come `limen_lab`. Vuota, restano `limen`.
