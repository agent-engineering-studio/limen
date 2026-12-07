# Pianificazione delle corse del laboratorio, parte 1 (#876)

Data: 7/12/2026. Parte di #866. Decisione: **GO per la parte 1**: interruzioni,
scheduler, prerequisiti, backpressure. Multi-fidelità (limen-ml#15), confronto
con la ricerca standard a pari budget e prova prospettica in ombra per #880
sono parti successive.

## Il problema misurato

Dal registro (`esperimenti_tentativi`, 7/12/2026 ore 12):

| Tentativi | Quanti | Ore fra inizio e chiusura |
|---|---|---|
| Finiti | 3 | 12,0 |
| Persi per interruzione (deploy, riavvio, Mac in sospensione) | 3 | 15,3 |

Il controllo del lease girava solo fra una corsa e l'altra. Dopo un deploy
il battito della corsa persa ha meno di 300 s, il runner nuovo non la vede e
ne prende un'altra. La corsa persa resta «in corso» per tutta la durata della
successiva: il 30, tentativo 2, è rimasto così dalle 09:49 alle 12:11. Poi
diventava `fallito`, e rimetterla in coda era un `lab riprova` a mano.

## Cosa cambia

| Pezzo | Dove |
|---|---|
| Policy: aging, alternanza fra pericoli, riprese, memoria | `src/limen/config/lab_scheduler.yaml` |
| Scelta pura e riproducibile | `src/limen/core/lab_scheduler.py` (`choose`, `admit`, `blocked_reason`) |
| Prerequisiti per nome | migrazione `112_lab_prerequisites.sql`, `Corsa.dopo` nel programma, `limen lab aggiungi --dopo NOME` |
| Presa con compare-and-swap | `esperimenti_repo.prendi` (`WHERE id = $2 AND stato = 'in_coda'`) |
| Corse perse riprese da sole | `esperimenti_repo.interrotti(..., max_ripresi)`, chiamato anche dal battito durante una corsa |
| Backpressure sulla memoria | `cli/lab.py::_memoria_insufficiente`: VM (`/proc/meminfo`) e tetto del container (cgroup v2) |

- **Priorità effettiva.** È `priorita + 1·giorni in coda − 2·quota del
  pericolo nel calcolo delle ultime 48 h`. A pari valore vince la corsa più
  vecchia, poi l'id più basso. Una corsa a -3 passa davanti a una nuova a 0
  dopo tre giorni, quindi nessuna corsa resta ferma per sempre.
- **Prerequisiti.**
  - Una corsa parte solo quando tutte quelle elencate sono `finito`. Il
    motivo dell'attesa va nel log `lab.coda.bloccata`.
  - Un prerequisito fallito o annullato blocca la corsa finché non si
    riprova.
  - Il programma rifiuta i nomi ignoti e i cicli.
  - La #894 benchmark e la #872 ricerca dipendono ora dalle sei corse #894
    che scrivono le serie: prima partivano anche senza serie.
- **Riprese.** Una corsa persa per interruzione torna in coda al più 2 volte.
  Una corsa il cui comando fallisce (codice d'uscita, memoria finita) **non**
  si riprova da sola: lo stesso errore tornerebbe.
- **Backpressure.**
  - **Calcolo della memoria.** La corsa chiede il picco più alto dei
    tentativi passati della stessa misura (identità di #871), oppure 1 GB se
    non ha storia, più 0,5 GB di margine.
  - **Quando aspetta.** Se la memoria non c'è, il laboratorio aspetta 120 s
    e riguarda. Non salta a una corsa più piccola: la scelta resta quella
    dello scheduler.
  - **Fallback.** Una lettura che non riesce non blocca: si parte come prima.
- **Concorrenza.** Resta seriale: una corsa alla volta, niente esecuzione
  parallela automatica.

## Correzioni dopo la revisione

- **Programma e migrazioni.** Il programma va in coda solo dopo l'attesa
  delle migrazioni. Prima, un laboratorio aggiornato dal `lab-updater` prima
  che l'API applicasse la 112 andava in crash-loop sulla colonna mancante.
- **Testa della coda.**
  - Con la backpressure il runner prende la prima corsa pronta **che ci sta**,
    nell'ordine dello scheduler: una corsa grande non ferma quelle piccole.
  - La richiesta non supera mai il tetto del container meno il margine.
  - Lo spazio libero nel container non conta la cache dei file
    (`inactive_file` di `memory.stat`, come `docker stats`).
- **Picchi che contano.** Contano il picco dell'ultimo tentativo riuscito e
  quelli dei tentativi persi dopo. Il battito scrive il picco della corsa
  mentre gira, così una corsa che ha fatto cadere la VM non riparte col
  default.
- **Attesa e riprese.**
  - L'attesa conta da `in_coda_da`, impostato all'inserimento, alla ripresa
    e da `riprova`, non dalla creazione.
  - Il tetto delle riprese automatiche (`ripresi_auto`) riparte da zero con
    `riprova`.
- **Prerequisiti.**
  - Una corsa con lo stesso nome che gira di nuovo vince su una finita: chi
    dipende aspetta i file nuovi.
  - `--dopo` rifiuta i nomi che non sono nel registro.
- **Battito.** Un errore del database nel battito non fa più fallire una
  misura di ore già fatta.

## Prove

- `tests/unit/test_lab_scheduler.py`:
  - ordine riproducibile, anche invertendo l'ingresso;
  - aging contro starvation;
  - alternanza, che non scavalca una priorità più alta del suo peso;
  - prerequisiti con i motivi;
  - stato per nome;
  - memoria dal picco e fallback;
  - letture di `/proc/meminfo` e del cgroup;
  - riprese limitate;
  - programma con cicli o nomi ignoti rifiutato.
- `tests/integration/test_esperimenti_repo.py`:
  - una corsa persa torna in coda due volte e la terza è fallita, con tre
    tentativi registrati;
  - durante una corsa il controllo prende la corsa del runner morto e non la
    propria;
  - prerequisiti e compare-and-swap: due runner non prendono la stessa riga;
  - il programma aggiorna i prerequisiti di una riga già in coda.
- Locale: unit 2408 passed (3 rosse di `test_radice_dati` perché manca
  mlflow, falliscono anche su main), integrazione del laboratorio 29/29,
  `ruff` e `mypy --strict` puliti.

## Limiti e risultati negativi

- **Pesi dello scheduler.** I valori di aging e di alternanza (1 e 2) sono
  scelti, non misurati. Il loro effetto sul tempo d'attesa si leggerà dal
  registro dopo qualche settimana.
- **Picchi di memoria.** Le corse di prima della #871 non hanno picchi
  registrati e partono col default di 1 GB. La Lombardia ne usa ~1,1–1,4:
  il margine di 0,5 GB copre la differenza.
- **Prerequisito fallito.** Blocca il dipendente finché non lo riprova un
  operatore. È voluto: una serie mancante darebbe una misura parziale.
- **Ancora da fare.**
  - Multi-fidelità o successive halving su sottoinsiemi di calibrazione:
    la logica va in limen-ml (#15).
  - Confronto di tempo e qualità con la ricerca standard a pari budget.
  - Prova prospettica in ombra sul sigillato, che serve all'attivazione di
    #880.
  - Budget di disco e token.
