# Research Supervisor e contratti agentici, parte 1 (#870)

Data: 7/12/2026. Parte di #866. Decisione: **GO per la parte 1**: spazio
tipizzato, broker e registro delle proposte, in modalità propose-only. Il
planner che chiama il modello, il circuit breaker e il confronto con una
baseline non AI sono la parte 2.

## Cosa c'era

- **Validazione delle corse.** `core/lab.valida` controllava i prefissi
  `LIMEN_*`, le variabili vietate e la regione unica. Una
  `LIMEN_BACKTEST_PLUVIOMETRI_KM=80`, una data illeggibile o un percorso
  `../../etc` passavano, e il comando li scopriva a metà corsa, o non se ne
  accorgeva.
- **Contratti in limen-agents.** limen-agents (#14, 0.7.x) ha già:
  - il contratto del piano (`parse_plan`, il Supervisor deterministico);
  - le `ExperimentRequest`;
  - il divieto di strumenti che scrivono o che prendono URL, SQL, shell o
    percorsi.

  Mancava, in Limen, chi le riceve.

## Cosa cambia

| Pezzo | Dove |
|---|---|
| Spazio dei parametri, versionato (impronta sha256) | `src/limen/config/lab_spazio.yaml`, `core/lab_spazio.py` |
| Validazione di ogni corsa contro lo spazio | `core/lab.valida` → `lab_spazio.controlla` |
| Policy del broker | `src/limen/config/lab_planner.yaml` |
| Broker puro | `core/lab_broker.py` (`scope_for`, `broker`) |
| Registro delle proposte | migrazione `113_lab_proposals.sql`, `data/repos/lab_proposte_repo.py` |
| Dal piano alla proposta | `cli/lab_proposte.submit` |
| Comandi dell'operatore | `limen lab proposte lista`, `accetta ID --nota …`, `rifiuta ID --nota …` |

- **Spazio.**
  - Ogni comando ha l'insieme **chiuso** delle sue variabili, ognuna con un
    tipo: data, regione, enum, int/float con intervallo, passo e unità,
    pattern, percorso sotto radici date.
  - Le regole fra variabili sono di tre forme: ordine (inizio prima della
    fine), `when/require`, `when/forbid`. Per esempio, `API_RIFERIMENTO=nodo`
    richiede `CLIMA` e vieta `ANTECEDENT=neutro`.
  - I valori non finiti (`nan`, `inf`) sono rifiutati, e così un intero
    scritto `60.0` o `1e2`, che il comando leggerebbe con `int()`.
  - Un valore vuoto passa dove il comando lo legge come «default».
  - Le date di `backtest-wildfire` sono solo date (`AAAA-MM-GG`): il comando
    le legge con `date.fromisoformat`, e una data-ora lo faceva ripartire in
    silenzio dagli ultimi 400 giorni, periodo sigillato compreso. Ora il
    comando esce con errore.
  - I percorsi sono ammessi sotto `/var/lib/limen/` o sotto `DATA_ROOT`, e
    in una lista ogni elemento è controllato.
  - Un test confronta le variabili che i sette comandi leggono con quelle
    dello spazio: una variabile nuova senza la sua riga fa fallire il test,
    non la corsa.
  - Le 27 righe di produzione fallite, annullate o in coda: passano tutte
    tranne 4 (17, 18, 20, 21, già fallite o annullate), che hanno
    `PIOGGIA='emessa -p LIMEN_BACKTEST_ANTICIPO=48'`, un valore che il
    comando non avrebbe mai letto. Ora sono rifiutate prima di partire.
- **Planner.**
  - Vede solo i parametri numerici marcati `planner: true`: uno per
    pericolo, la griglia dei nodi di pioggia per frane e alluvioni (da 0,1°
    in su: più fitta non entra nei 3 GB) e il cancello per gli incendi.
  - Restano dell'operatore le variabili del protocollo di misura (anticipo
    massimo, tolleranza sulla data): allargarle gonfia la recall senza
    cambiare il modello. Restano sue anche quelle che senza una sua scelta
    non fanno niente (i pluviometri senza `PIOGGIA=pluviometri`, la PGA
    senza `SISMICA=shakemap`).
  - Percorsi, pattern e scelte di sorgente restano dell'operatore, e lo
    schema rifiuta un percorso o un pattern marcato `planner: true`.
- **Broker.** Prende la richiesta del modello e la rifiuta con tutti i
  motivi se:
  - il tipo di misura non è nella policy;
  - il pericolo non coincide con quello del comando;
  - la regione non è ammessa;
  - la finestra cade prima del 2014, oltre 366 giorni, nel futuro o sul
    **periodo sigillato**;
  - c'è un parametro non proponibile (per esempio `LIMEN_BACKTEST_SFIDANTE`,
    `CLIMA`).

  Poi aggiunge le variabili obbligatorie del comando (le alluvioni vogliono
  `FLOOD_PORTATE=ewds` e `FLOOD_MODE=observed`), scrive la finestra nel
  formato che il comando legge, e rivalida la corsa intera contro lo spazio.
  Lo scope dato al modello finisce **due** giorni prima del sigillato: una
  fine «23:00Z» d'inverno è già la mezzanotte italiana del giorno dopo, dove
  il catalogo mette gli eventi senza ora.
- **Propose-only.**
  - La proposta valida va in `lab_proposte` con l'ipotesi, il criterio di
    falsificazione, le prove citate, l'impronta dello spazio e il modello.
  - Una misura già in coda o già proposta è un doppione.
  - Le richieste rifiutate restano registrate con i motivi: servono al
    confronto della parte 2.
  - L'accettazione è una transazione: due accettazioni concorrenti fanno una
    corsa sola. Al momento dell'accettazione si ricontrollano lo spazio e i
    periodi sigillati aperti: una proposta registrata prima che un periodo
    venisse sigillato, e che lo tocca, si chiude rifiutata invece di
    spendere un tentativo finale.
  - Tetti giornalieri: 10 proposte e 3 corse in coda, queste ultime solo con
    `LAB__PLANNER_ENQUEUE=true`, che legge solo `submit`: nessun chiamante
    sceglie. Il tetto delle 3 conta le sole accettazioni del planner;
    l'operatore non ha tetti. Le corse del planner hanno priorità -5, sotto
    il programma.
- **Ruolo `limen_lab`.** Inserisce senza scegliere lo stato e aggiorna solo
  stato, motivi e decisione.

## Prove

- `tests/unit/test_lab_spazio.py`: la corsa valida passa. Sono rifiutati:
  - una variabile ignota;
  - valori fuori intervallo, fuori passo, `nan`, `inf`, testo;
  - un enum sbagliato;
  - una regione con iniezione di comandi;
  - una data illeggibile;
  - un percorso con `..` o fuori radice;
  - un formato composto sbagliato;
  - l'ordine rovesciato e le combinazioni vietate.
- `tests/unit/test_lab_broker.py`: dodici richieste fuori regola, ognuna
  rifiutata con il suo motivo, tra cui sigillato, futuro, parametri vietati
  e passo. Lo scope esclude il sigillato.
- `tests/integration/test_lab_proposte_repo.py`:
  - in propose-only niente entra in coda;
  - doppioni;
  - due accettazioni concorrenti, ne vince una;
  - tetto delle proposte e tetto della coda con l'interruttore;
  - rifiuto dell'operatore.
- `tests/integration/test_lab_role.py`: colonne di `lab_proposte`.
- Locale:
  - unit 2441 passed: le 3 rosse di `test_radice_dati` mancano di mlflow e
    falliscono anche su main;
  - integrazione 26/26;
  - ruff e `mypy --strict` puliti.

## Limiti

- **Intervalli dei parametri del planner.** Sono scelti per stare dove i
  comandi hanno senso, non misurati: 1–25 km per i pluviometri, 24–240 h di
  anticipo massimo. Allargarli è una riga dello YAML, con revisione.
- **Variabili di sorgente.** Le variabili che scelgono una sorgente
  (`RAIN_MODEL`, `MODELLO_EMESSO`) hanno un pattern, non un elenco: Limen
  non conosce l'elenco dei modelli della sorgente.
- **Parte 2, che manca:**
  - il planner (`limen lab pianifica`) con le prove in sola lettura dagli
    esperimenti finiti, attraverso il gateway LLM e il budget mensile;
  - il circuit breaker sui fallimenti del fornitore e il fallback al
    programma statico;
  - il confronto planner contro una baseline non AI: proposte valide, utili,
    costo.
