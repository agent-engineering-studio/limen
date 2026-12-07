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
  - ~~Multi-fidelità o successive halving~~: fatto nella parte 2, sotto.
  - Il confronto di tempo e qualità con la ricerca standard a pari budget:
    l'infrastruttura c'è (parte 2), la misura richiede le due campagne
    eseguite.
  - Prova prospettica in ombra sul sigillato, che serve all'attivazione di
    #880.
  - Budget di disco e token.

## Parte 2 — campagne a più fedeltà (limen-ml 0.4.0)

### Cosa fa

`limen lab campaign start --hazard landslide --note …`, lanciato dal worker,
confronta i nove
punti della griglia di `LIMEN_BACKTEST_RAIN_NODE_DEG` (0,1–0,5° a passo
0,05) con il successive halving di `limen_ml.fidelity` (limen-ml#15). La
libreria decide cosa misurare e perché ogni candidato si ferma. Limen tiene
il resto:

- la coda (stesso scheduler, stessa backpressure, una corsa alla volta);
- il broker del planner (regioni, finestra, sigillato ricontrollato a ogni
  gradino);
- il database, con lo stato della politica in `lab_campaigns` (migrazione
  115);
- il costo vero delle corse.

I gradini sono in `config/lab_campaigns.yaml`, tutti nel 2019, dentro il
periodo di calibrazione delle frane (1996 – 24/12/2019): mai la prova, mai il
sigillato.

| gradino | sottoinsiemi | costo stimato | candidati |
|---|---|---|---|
| screening | Liguria 2019 (369 frane, 2,5 h misurate) | 2,5 h | 9 |
| regions | + Piemonte 2019 (100 frane, ~10 h stimate) | 12,5 h | 3 |
| calibration | + Lombardia 2019 (115 frane, 9,4 h misurate) | 22 h | 1 |

Il piano costa 82 h di budget su 90. Con `--strategy random`, la ricerca
standard allo stesso budget, i candidati sono 4, scelti a caso con il seme e
tutti sul gradino pieno: 88 h.

### Le scelte che contano

- **La metrica.** È la recall a pari carico per comune
  (`per_comune.colti_carico / per_comune.eventi`, l'obiettivo di #345),
  presa sul sottoinsieme peggiore (`aggregate: worst`). Non conta come
  recall zero, perché non è misurato, un sottoinsieme che:
  - non ha eventi;
  - non ha una soglia sotto il carico, per troppi pari merito: lì il
    backtest scrive 0 colti.
- **Il costo.**
  - Il budget della politica paga il costo vero di ogni corsa del gradino:
    finite, fallite, e anche quelle riusate. La Liguria dello screening si ripaga quando il
    candidato sale. È il costo di misura che il modello a gradini assume, ed
    è uguale per le due strategie.
  - Le ore di laboratorio effettive contano solo le corse fatte girare
    (`lab campaign show`). Una corsa con la stessa identità (#871), finita,
    in coda o in corso, è riusata e non torna in coda.
- **Corse fallite.** Una corsa fallita o annullata fa fallire il candidato
  su quel gradino. Il candidato non occupa un posto di promozione; la
  campagna va avanti.
- **Il sigillato.** Un sottoinsieme fuori dalla calibrazione, o dopo
  l'ultimo giorno prima del sigillato, rende la scala invalida e la
  campagna non parte. Se un sigillato si apre dopo, il broker rifiuta le
  corse del gradino successivo e quei candidati falliscono con il motivo.
- **Configurazione cambiata.** Se lo YAML cambia mentre una campagna gira,
  la campagna smette di avanzare (`lab.campaign.config_changed`) invece di
  mescolare due configurazioni. L'operatore la ferma con `lab campaign
  cancel`.
- **Una campagna alla volta** per pericolo e strategia (indice unico).
- **Fermare una campagna** annulla le sue corse in coda, ma non quelle che
  un'altra campagna in corso ha riusato.
- **Il laboratorio fa avanzare le campagne a ogni giro**, anche a coda
  vuota. Così una valutazione fatta solo di corse riusate e già finite si
  chiude subito, e un annullamento a mano si vede.
- **Nessun doppione.** L'avanzamento prende lo stesso lock del programma, e
  fra il controllo dell'identità e l'inserimento nessun altro mette in coda
  la stessa misura.

### Risultati negativi e limiti

- **Il gradino economico vede una regione sola.** Su un problema
  sintetico, limen-ml#15 ha mostrato che uno screening che non contiene una
  regione può potare su quella che contiene. Qui lo screening è la Liguria:
  un candidato buono in Liguria e cattivo in Lombardia arriva al gradino
  pieno solo se è fra i primi tre in Liguria. `aggregate: worst` agisce dal
  gradino «regions».
- **Solo frane.** I backtest di alluvioni e incendi non scrivono ancora
  `per_comune` nelle metriche (#870): senza metrica non c'è campagna, e
  `campaign_for` lo dice.
- **Il costo del Piemonte è stimato.** Viene dalla superficie
  (25.400 km² contro i 23.900 della Lombardia). La prima corsa vera lo
  sostituisce nel budget.
- **Nessun GO sulla politica.** Il confronto halving contro random si
  misura facendo girare entrambe le campagne: 82 + 88 h di budget, meno in
  ore di laboratorio, perché la seconda riusa le corse della prima. Il
  confronto si legge sul budget della politica, uguale per le due, non sulle
  ore di laboratorio, che favoriscono chi parte per secondo. Avviarle è
  un'azione dell'operatore. Finché non c'è, il GO vale per
  l'infrastruttura (contratti, test, isolamento), non per il guadagno.

### Prove

- `tests/unit/test_lab_campaign.py` (17):
  - griglia, scala annidata e costi, piano 9/3/1 e random 4;
  - sottoinsieme fuori calibrazione o nel sigillato rifiutato;
  - scala serializzata andata e ritorno;
  - ogni richiesta passa il broker;
  - senza eventi non misurato;
  - manopola non del planner rifiutata;
  - il tipo di misura cercato nel broker, non dato per scontato.
- `tests/integration/test_lab_campaign.py` (11):
  - gradino per gradino con la Liguria riusata e il vincitore giusto;
  - corsa fallita;
  - random sul gradino pieno;
  - una campagna per pericolo e strategia;
  - sigillato aperto dopo;
  - stop con le corse in coda annullate;
  - YAML cambiato;
  - CLI `list` e `show`;
  - lo stop lascia in coda le corse riusate da un'altra campagna;
  - una valutazione di sole corse finite si chiude subito;
  - una corsa fallita costa il suo tempo.
- `tests/integration/test_lab_role.py`: il ruolo `limen_lab` blocca la
  riga, lega la corsa e salva lo stato. Non riscrive la scala e non crea
  campagne: quelle le crea l'operatore dal worker.

### Rollback

`limen lab campaign cancel ID` ferma la campagna e annulla le sue corse in
coda. Le corse già finite restano nel registro come ogni altra misura. La
migrazione 115 aggiunge solo tabelle nuove.
