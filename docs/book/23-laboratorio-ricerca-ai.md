# 23. Limen Autonomous Research Lab

!!! abstract "In breve"
    Limen Lab separa la ricerca dal servizio operativo. Gli agenti formulano
    ipotesi, gli algoritmi numerici cercano configurazioni, il laboratorio
    misura e un validatore indipendente controlla i risultati. Non occorre
    addestrare un modello linguistico: si usano esclusivamente LLM già
    disponibili, con strumenti e risposte verificati. La previsione
    operativa rimane deterministica e le modifiche richiedono autorizzazione.

    Dall'8 dicembre 2026 il laboratorio è uno dei tre ruoli di Limen,
    `limen-lab`: tiene **tutta l'AI**, esegue da solo le misure periodiche,
    propone e applica le correzioni della regola d'allerta per comune, e
    torna indietro da solo se una correzione peggiora. Una persona lo guida
    dal terminale o dall'MCP del laboratorio, e può metterlo in pausa.

## Perché un laboratorio separato

Un esperimento scientifico non è una modifica al programma di produzione.
Se una soglia pluviometrica sembra troppo alta, occorre formulare
un'ipotesi, fissare il campione e il metro di giudizio, provare una
configurazione candidata e conservare anche il risultato negativo.
Il laboratorio rende ripetibile questo ciclo senza obbligare a eseguire
ogni calcolo in una sessione di sviluppo.

Le PR [#864](https://github.com/agent-engineering-studio/limen/pull/864)
e [#865](https://github.com/agent-engineering-studio/limen/pull/865)
hanno introdotto il laboratorio e il catalogo della verità di riferimento.
Al 6 dicembre 2026 la coda, il runner separato e la pagina laboratorio
costituiscono la base; gli agenti scientifici e i gate estesi descritti
qui sono il programma di evoluzione della
[#866](https://github.com/agent-engineering-studio/limen/issues/866),
non prestazioni già dimostrate.

Con la [#884](https://github.com/agent-engineering-studio/limen/issues/884)
il laboratorio è diventato un servizio a sé, `limen-lab`, accanto a
`limen-core` (dati, motori, previsioni, avvisi, machine learning, senza AI) e
a `limen` (la mappa, in sola lettura). La sezione
[«Il laboratorio che decide»](#laboratorio-che-decide) racconta che cosa
può fare e con quali freni.

Il [capitolo 11](11-architettura-evolutiva.md) definisce l'obiettivo:
intercettare il 90 % degli eventi verificabili con preavviso entro
l'orizzonte di 72 ore e carico dei comuni-giorno almeno Moderato non
superiore al 10 %. Il minimo anticipo e le regole di conteggio sono
quelli del protocollo versionato; la percentuale non è l'accuracy
di un classificatore né una probabilità per singola cella.

## Tre intelligenze, una sola applicazione

La separazione delle responsabilità è importante quanto gli algoritmi.

| Componente | Responsabilità | Non deve fare |
|---|---|---|
| limen-agents | Modelli linguistici, ipotesi, lettura evidenze, critica e bozze | Calcolare o modificare punteggi, accedere al test sigillato |
| limen-ml | Ottimizzazione numerica, fold, calibrazione, spiegabilità, drift | Gestire DB, coda o promozione |
| limen-core (la libreria) | Scoring, evidenze, metriche e verifica scientifica | Dipendere da agenti o applicazione |
| Limen Lab | Coda, broker, manifest, risorse, isolamento, memoria e UI | Confondere ricerca e produzione |

Al momento della revisione `pyproject.toml` fissa limen-ml `~=0.4.0` e
limen-agents `~=0.7.1`; Limen le referenzia già. La prima contiene
Optuna, LightGBM, regressione logistica, validazione spaziale, SHAP e
strumenti di calibrazione e drift. La seconda contiene provider, budget,
grounding, controlli numerici e un ciclo di strumenti in sola lettura
con limiti di durata e chiamate. Non si introduce un secondo framework
di agenti o di ottimizzazione.

```mermaid
flowchart TD
    L["Limen Lab: orchestratore e broker"] --> A["limen-agents: ipotesi e revisione"]
    L --> M["limen-ml: ottimizzazione e split"]
    L --> C["limen-core: verifica e scoring"]
    A --> C
    M --> C
    C --> D["Librerie scientifiche di dominio"]
    D --> S["limen-common: contratti condivisi"]
    L --> R["PostgreSQL / MLflow: registro"]
    L --> V["Validatore isolato"]
    V --> H["Autorizzazione umana"]
```

Attenzione ai nomi: qui *limen-core* è la **libreria** dei motori puri,
pubblicata su PyPI. Il **servizio** `limen-core` è un'altra cosa: il
container che raccoglie i dati e calcola (il [capitolo 2](02-le-librerie.md)
spiega la differenza).

Le frecce rappresentano responsabilità e uso delle librerie, non
l'obbligo di creare nuovi processi. limen-agents e limen-ml non devono
dipendere l'una dall'altra. Il callback di misura e la persistenza sono
iniettati da Limen; il modello linguistico non riceve accesso al database.

## Un LLM già disponibile, non un modello da addestrare

Un modello linguistico preaddestrato può leggere un dossier e proporre
un'ipotesi. Non deve imparare nuovamente la lingua, la meteorologia o
la statistica attraverso training sui nostri server.

Il vincolo del progetto è esplicito: **nessun addestramento, fine-tuning,
LoRA, QLoRA o distillazione di LLM**. Si usano modelli già preaddestrati, non necessariamente già installati:
modelli open-weight reperibili su Hugging Face o registri equivalenti,
serviti in container vLLM, llama.cpp o Ollama, oppure modelli commerciali
come Claude attraverso API autorizzate e LiteLLM. Non è previsto un acquisto
obbligatorio di GPU o servizi AI. Il profilo local-only deve impedire
il passaggio silenzioso a un servizio cloud, anche quando una chiave
commerciale è configurata. Il cloud è soltanto un'opzione esplicita.

Questo non vieta l'ottimizzazione di coefficienti numerici o il training
di piccoli classificatori come LightGBM o regressione logistica,
se eseguibili entro il budget CPU e memoria. Le reti neurali già
supportate da limen-ml restano opzionali: nessun training deep learning
è prerequisito del laboratorio.

### Come migliorare l'AI senza modificare i pesi

- Prompt versionati: definire ruolo, schema, limiti ed esempi verificati.
- Retrieval: fornire soltanto dossier pertinenti e fonti identificabili.
  Il retrieval è lettura di informazioni, non addestramento.
- Tool calling: se il modello lo supporta realmente, leggere strumenti
  autorizzati con limiti di tempo, chiamate e dimensione.
- Structured output: richiedere una proposta JSON, validarla con codice,
  ammettere al massimo una riparazione limitata e poi usare il fallback.
- Evaluations: misurare validità dello schema, fondatezza delle affermazioni,
  errori metodologici, latenza e risorse rispetto a regole deterministiche.

Non basta che un modello dichiari di saper usare strumenti: occorre una
prova sulle route effettivamente disponibili. Il README di limen-agents
documenta un fallback per provider che non supportano tool calling.
Il laboratorio deve mantenere questa proprietà e non simulare capacità
mancanti. Il catalogo dei candidati include modello e revisione, licenza dei pesi,
formato, quantizzazione, RAM/VRAM, runtime, contesto e capacità misurate.
Sono ammessi nuovi download di modelli preaddestrati dopo verifica di
licenza, risorse e provenienza. Preferire safetensors/GGUF da fonti fidate,
revisioni e immagini fissate; evitare codice remoto non revisionato.
Claude è opzionale, con budget e minimizzazione dei dati trasmessi.
Non dichiarare un modello operativo senza prova di inferenza.

```mermaid
flowchart TD
    Q["Compito scientifico"] --> P["Regole e contesto autorizzato"]
    P --> C{"Capability probe del modello disponibile"}
    C -->|Tools e JSON supportati| T["Ciclo read-only limitato"]
    C -->|Solo testo / JSON| J["Contesto fornito e proposta JSON"]
    T --> V["Validazione schema, evidenze e policy"]
    J --> V
    V -->|Valida| B["Broker applicativo"]
    V -->|Invalida / timeout| F["Fallback deterministico"]
    F --> B
    B --> E["Esperimento consentito o rifiuto motivato"]
```

### Distribuzione dei modelli preaddestrati

```mermaid
flowchart TD
    HF["Hugging Face: pesi preaddestrati"] --> R["Container vLLM / llama.cpp / Ollama"]
    R --> G["Gateway LiteLLM"]
    CL["Claude API: opt-in"] --> G
    G --> A["limen-agents: capability e routing"]
    A --> L["Limen Lab"]
    F["Regole deterministiche"] --> L
```

Il modello è sostituibile senza cambiare la metodologia del laboratorio.
Confrontare i candidati sulla stessa suite di sviluppo annotata, misurando
validità JSON, grounding, capacità di critica, latenza e risorse. Non
utilizzare il holdout scientifico per selezionare il modello linguistico.
La licenza open-weight non implica necessariamente software open source.

## Il ruolo degli agenti scientifici

I ruoli sono funzioni logiche: non occorrono sette modelli distinti
né sette chiamate per ogni prova. Un supervisore deterministico può
scegliere quando invocare un LLM, e quando bastano regole.

| Ruolo | Compito | Evidenza in uscita |
|---|---|---|
| Supervisor | Priorità, risorse e selezione del prossimo compito | Piano consentito |
| Scientist | Ipotesi falsificabile | Parametri candidati e criterio di prova |
| Data | Estrarre eventi e lacune da fonti autorizzate | Schede candidate con citazioni |
| Experiment | Tradurre l'ipotesi nello spazio ammesso | Proposta strutturata |
| Failure | Studiare errori e spiegazioni alternative | Ipotesi e ablation |
| Reviewer | Contestare metodo e conclusioni | Critica con riferimenti |
| Knowledge | Redigere bozze dal registro | Testo da revisionare |

L'agente non accoda direttamente un comando arbitrario. Il broker
applicativo verifica tipo, intervallo, unità, finitezza, dipendenze,
dataset consentito e budget. Una risposta linguistica non autorizza
SQL, shell, URL arbitrari o accesso alle credenziali.

### Il registro della ricerca

Il ruolo Knowledge ha oggi una base deterministica: `limen lab book`
legge il registro degli esperimenti e scrive l'appendice
[F. Registro della ricerca](registro/index.md). Per ogni esperimento
deciso riporta l'ipotesi, il comando con i parametri, l'impronta, il
commit, l'istantanea dei dati, le metriche con la frequenza di base e gli
intervalli quando la misura li ha scritti, la decisione GO o NO-GO con la
sua nota e il report archiviato in `docs/misure`. Un dato che manca è
scritto come mancante, non omesso. Gli stessi record producono gli stessi
byte, quindi un diff del libro mostra solo decisioni nuove. Una sintesi in
prosa da un modello è facoltativa (`LAB__BOOK_SUMMARY`, spenta), passa dal
tetto mensile e viene scartata se cita un numero che la pagina non contiene.

## Ottimizzazione numerica: ipotesi e ricerca

Optuna è già usato da limen-ml per gli iperparametri LightGBM.
La ricerca dei coefficienti del motore deterministico è un compito
diverso: deve utilizzare un valutatore fornito da Limen e metriche
autorevoli di limen-core. Non si deve riusare l'obiettivo AUC-PR come
se fosse il recall operativo a carico vincolato.

Per una configurazione candidata si massimizza il recall, mantenendo
il carico entro il 10 %, la copertura non peggiore del riferimento e
rispettando i margini preregistrati per sottogruppi. Una misura assente
rende la prova non valutabile, non equivale a zero o a PASS.

La frontiera di Pareto raccoglie candidati per cui non esiste un'altra
configurazione almeno altrettanto buona su tutti gli obiettivi e
migliore su almeno uno. Esempio esclusivamente didattico:

| Candidato | Recall | Carico | Interpretazione |
|---|---:|---:|---|
| A | 75 % | 8 % | Ammissibile rispetto al carico |
| B | 82 % | 9 % | Ammissibile rispetto al carico |
| C | 91 % | 15 % | Non ammissibile |
| D | 78 % | 9 % | Dominato da B per queste due misure |

Non sono risultati reali. B non è necessariamente promuovibile:
mancano incertezza, numerosità, copertura e confronto indipendente.
La ricerca TPE o multi-obiettivo va confrontata con grid/random
search a pari budget prima di preferirla.

### Multi-fidelity e memoria

Una prova piccola può scartare candidati deboli prima di una prova
costosa. I sottoinsiemi devono essere fissati e rappresentativi:
una sola regione potrebbe scartare una configurazione utile altrove.
Si misura la stabilità del ranking e si confronta il tempo totale
con la ricerca standard. Lo scheduler appartiene a Limen, le strategie
pure eventualmente a limen-ml.

Ogni esperimento conserva identità del dataset e dello split,
configurazione, commit, versioni, seed, ipotesi, tentativo, artefatti,
metriche, risorse, evidenze e conclusione. I tentativi non cancellano
le prove precedenti. Il riuso di esperimenti negativi evita ripetizioni,
ma soltanto tra campagne effettivamente comparabili.

## Validazione annidata e protezione del test

La scelta degli iperparametri e la valutazione sugli stessi fold
possono produrre una stima ottimistica. La validazione annidata
separa fold esterni di sviluppo e fold interni di tuning. Per Limen
i gruppi devono inoltre rispettare episodi, territorio e tempo.
Un periodo già consultato non è un holdout vergine.

```mermaid
flowchart TD
    D["Dati di sviluppo"] --> O["Fold esterno di sviluppo"]
    O --> I["Fold interni: tuning e scelta parametri"]
    I --> E["Valutazione sul fold esterno escluso"]
    E --> C["Candidato congelato"]
    C --> V["Validatore finale isolato"]
    H["Holdout mai consultato dal planner"] --> V
    V --> G["Gate deterministico"]
    G --> S["Shadow prospettico e revisione umana"]
```

Il validatore finale dispone di ruoli e volumi separati. Anche un
risultato GO/NO-GO ripetuto può trasmettere informazione sul test;
occorre limitare i tentativi e non restituire dettagli al planner.
I criteri comprendono carico rigoroso, copertura, intervalli appaiati
per episodi, lead con incertezza temporale e margini per sottogruppi.
La calibrazione probabilistica deve avvenire su dati separati dalla
valutazione. Una previsione mancante non è un falso valore zero.

## Dati e diagnosi prima dei parametri

La verità di riferimento può essere sbilanciata tra territori e
pericoli. Il catalogo del 5 dicembre 2026 riportava 1.788 episodi
di prova per frane, 291 per incendi e 11 per alluvioni; sono
fotografie del report, non conteggi attuali né garanzie di
rappresentatività. Prima di ottimizzare un pericolo scarsamente
rappresentato conviene ampliare i dati indipendenti.

La raccolta di cronaca per misurare il recall deve essere indipendente
dalle previsioni, con campionamento preregistrato. La ricerca mirata
di un evento mancato è utile per diagnosi, ma va mantenuta separata.
L'estrattore linguistico produce candidati con evidenze, non eventi
automaticamente verificati. L'assenza di una notizia non dimostra
l'assenza di un evento. Il Failure Agent propone cause falsificabili
e non sostituisce le verifiche di radar, inventari e portate.

Un esempio è il suolo coperto da cemento ([capitolo 5](05-misurare.md)): sulle
frane di cronaca sembrava utile, sull'inventario ufficiale no. Un dato si prova
su due verità raccolte in modo diverso, e con meno casi del minimo fissato prima
l'esito è «inconcludente».

## Adozione, UI e governo

```mermaid
flowchart LR
    A["Ipotesi"] --> B["Calibrazione"]
    B --> C["Misura"]
    C --> D["Registro"]
    D --> A
    C --> E["Candidato congelato"]
    E --> F["Gate isolato"]
    F --> G["Shadow / dry-run / canary"]
    G --> H["Autorizzazione umana"]
```

La UI del laboratorio deve mostrare campagna, pericolo, periodo,
split, numero di episodi, recall/carico con denominatori, candidati
comparabili, risorse, code, errori, evidenze e motivi di rifiuto.
Non deve pubblicare dettagli del holdout mentre è sigillato.

```text
LIMEN LAB | modalità proposta | modello disponibile | budget
Pericolo / regione / campagna / split
Recall [—] Carico [—] Episodi [—] Copertura [—] IC [—]
Pareto e confronto baseline | Coda e risorse
Ipotesi / esperimenti / esiti negativi / evidenze
Ground Truth / Reviewer / Gate / Shadow
Promozione operativa disattivata | Decisioni autorizzate
```

Il wireframe è una proposta, non una schermata reale. La pagina
`#/laboratorio` della mappa esiste e resta in sola lettura: mostra la
coda, le misure, lo stato di pausa, le attivazioni e i ritorni indietro.
La #880 prevede gate in dry-run e shadow, rollback e autorizzazione
umana; `LAB__APPLY` resta disattivato per default. Limen non emette
allerte ufficiali.

## Il laboratorio che decide {#laboratorio-che-decide}

Fino a dicembre 2026 il laboratorio misurava, ma quello che decideva non
arrivava agli avvisi. Con la #884 il filo esiste, ed è uno solo: la
**regola d'allerta per comune**. La regola dice come si riassumono i
punteggi di un comune negli ultimi giorni (il massimo, la media, una media
che pesa di più i giorni recenti) e quale soglia lo mette in allerta. La
cerca il laboratorio, la applica `limen-core` dopo ogni calcolo dell'ora e
ogni previsione, con la stessa funzione: una sola implementazione per prova
e produzione. I punteggi delle celle non cambiano: la regola lavora dopo,
sui punteggi salvati.

### Dalla proposta alla regola in servizio

```mermaid
flowchart LR
    P["Proposta del laboratorio:<br/>regola e soglia"] --> L["Limiti scritti:<br/>tipi e intervalli"]
    L --> G["Esame sul periodo sigillato:<br/>GO"]
    G --> S["Prova in ombra<br/>sui giorni nuovi"]
    S --> A["Autorizzazione:<br/>l'interruttore e il decisore AI"]
    A --> V["Versione attiva:<br/>stato del comune"]
    V --> H["Controllo ogni giorno"]
    H -->|"peggiora"| R["Ritorno automatico<br/>alla regola di prima"]
```

*Il percorso di una versione della regola. Ogni passo scrive una riga in un
registro, con chi l'ha fatto e perché.*

Una proposta diventa attiva solo se passa tutti i controlli:

- **i limiti scritti**: ogni parametro ha un tipo e un intervallo fissati
  in un file di configurazione. La soglia, per esempio, non scende mai
  sotto il limite inferiore di «Moderato» del pericolo;
- **l'esame sul periodo sigillato**: un GO sul periodo che il pianificatore
  non ha mai visto;
- **un cambio a settimana** al massimo per pericolo;
- **la prova in ombra**: ogni settimana il laboratorio applica la regola
  proposta ai giorni nuovi, accanto a quella in vigore, senza mandare niente.
  Servono almeno 30 eventi da almeno 10 episodi diversi, e la proposta deve
  mostrare un **guadagno vero**: più eventi anticipati, oppure gli stessi con
  meno allerte, a un carico che non supera di oltre il 10 % quello della
  regola in vigore;
- **l'autorizzazione**: un interruttore generale, spento per default.
  Spento, ogni decisione è solo registrata come prova a secco. Acceso, una
  proposta che ha passato tutto il resto la attiva il decisore AI (qui
  sotto); una persona può comunque approvarla dal terminale.

**L'attivazione sta nel database.** L'ultimo controllo non lo fa il
programma del laboratorio ma l'archivio stesso: il ruolo con cui il
laboratorio entra nell'archivio non può cambiare lo stato di una versione.
Lo fanno tre funzioni dell'archivio (attiva, torna indietro, rifiuta), e
quella che attiva ricontrolla l'esame, la prova in ombra contro la versione
in vigore *in quel momento* e che nessun altro abbia cambiato la regola nel
frattempo. Se
la versione in vigore non si legge o esce dai limiti, `limen-core` usa la
regola di base e lo scrive nel registro: il calcolo dell'ora non aspetta mai
il laboratorio.

**Il ritorno automatico.** Ogni giorno il laboratorio misura la versione
attiva sulle sue righe e la regola precedente, in ombra, sugli stessi
giorni. Per i primi 7 giorni misurati non decide. Dopo, se gli eventi
anticipati calano di oltre 5 punti, o se il carico supera il tetto **ed** è
peggiore di quello della regola di prima, torna da solo alla versione
precedente, anche con l'interruttore generale spento: tornare indietro è la
direzione sicura. Un temporale che sovraccarica tutte e due le regole non
basta. La versione ripristinata riparte da zero, così non viene giudicata
sui giorni vecchi e non rimbalza avanti e indietro.

### Chi decide, quando non c'è nessuno

La mappa non ha utenti, e quindi nemmeno qualcuno a cui chiedere «accetti
questa proposta?», «è un GO?», «attiviamo questa regola?». Dall'8 dicembre
2026 queste decisioni le prende il **decisore AI** del laboratorio, un
lavoro che gira ogni ora accanto al pianificatore. Ma decide solo dentro i
controlli che già esistono, e sempre in quest'ordine:

1. **prima il controllo deterministico**: per una proposta, che i parametri
   siano ancora validi, che non tocchi il periodo sigillato e che il tetto
   giornaliero non sia pieno; per un esperimento che dichiara un esame, la
   revisione scientifica con la decisione GO (una misura senza esame non
   chiede né GO né NO-GO); per una regola, la stessa politica di prima e
   l'interruttore generale. Se il controllo dice no, il decisore rifiuta da
   solo, con il controllo come motivo, **senza chiamare il modello**. Per un
   esperimento «no» vuol dire due cose diverse, e il decisore non le
   confonde: un esame che dimostra una violazione è un **NO-GO**; un esame
   che non si può fare per mancanza di evidenza (pochi eventi, giorni
   misurati sotto il minimo, una versione dei dati non accertata, una
   provenienza che manca) è **INCONCLUSIVE**. Un criterio violato resta
   NO-GO anche se un altro non si può misurare. INCONCLUSIVE chiude la corsa
   ma non il caso: la misura successiva, su dati nuovi, lo rivaluta, e
   intanto non autorizza niente in servizio. Il modello non lo vede, e
   quindi non può trasformarlo in un GO;

   La verifica di produzione delle frane mostra perché serve il terzo esito.
   Conta i comuni, non gli eventi, e ogni comune è giudicato sulle sue celle:
   una frana su due comuni può essere presa in uno e mancata nell'altro, e un
   comune con due frane discordi è *ambiguo*. La quota si confronta con
   l'80 % sui conti esatti, insieme all'intervallo che va da «ambigui tutti
   mancati» ad «ambigui tutti presi». Se la soglia cade dentro l'intervallo,
   sono gli ambigui a decidere, e l'esito onesto è INCONCLUSIVE;
2. **poi il modello**, solo dove il controllo passa: sceglie fra le due
   strade ammesse e scrive il perché in italiano. Se è poco sicuro, non
   rifiuta: **aspetta** (non cambia niente, e ci ripensa fra qualche
   giorno). Non vede chi ha proposto la misura, così il confronto fra il
   pianificatore AI e quello senza AI resta onesto;
3. **infine l'esecuzione**, con gli stessi comandi che usava una persona,
   firmata `ai-decider` con il nome del modello che ha risposto davvero. Se
   nel frattempo una persona ha deciso, il decisore non tocca niente.

Il modello non tocca mai i punteggi né gli avvisi, e la regola di base
resta il ripiego. Ogni decisione resta in un registro con il suo perché e,
più tardi, con il suo **esito**: confermata se la regola attivata regge tre
settimane o se la misura accettata finisce con un GO (o, se non ha un
esame, semplicemente finisce), smentita se torna indietro o se l'esame
dichiarato dice NO-GO. Una misura fallita per un guasto non insegna niente
sulla scelta, e resta in attesa. Un GO, un NO-GO o un INCONCLUSIVE del decisore è smentito se
una persona poi decide diversamente; se nessuno lo contraddice per due
settimane è confermato, ma con un segno: è un esito che il decisore dà a sé
stesso, e pesa meno. Nello stesso registro finiscono anche le decisioni
automatiche del laboratorio sulle regole, prese senza modello. Nel prompt della decisione successiva il
modello rilegge le decisioni più simili (stesso tipo, pericolo, regione) e
le ultime con un esito noto: è così che ricorda e impara, senza addestrare
niente. Una persona può sempre intervenire dal terminale.

### Correggere i fatti senza riscriverli

Il metro con cui si misura è il catalogo degli eventi veri. Anche lì l'AI
del laboratorio trova errori: due notizie dello stesso evento, il comune o
il giorno sbagliati, una fonte che in realtà riprende un'altra. La
correzione **non riscrive l'evento**: aggiunge una riga a un registro delle
correzioni, con chi l'ha fatta e perché. Quando si costruisce il catalogo,
per ogni evento e per ogni campo vale l'ultima correzione; annullarla è una
correzione nuova. Gli originali restano intatti e il catalogo dice quante
correzioni ha applicato, quante sono state superate, quante non hanno avuto
effetto e quante non trovano più il loro evento.

C'è una regola in più: **un esperimento non può riscrivere il proprio
metro**. Dentro il laboratorio, le schede degli eventi le scrive solo il
ruolo che legge i giornali; il ruolo con cui il laboratorio misura e decide
può soltanto aggiungere correzioni al registro.

### Una persona al timone: terminale e MCP

Il laboratorio sceglie da solo cosa misurare e quando, ma una persona può
intervenire in ogni momento, in due modi: dal terminale del server, con i
comandi `limen lab`, o da un assistente collegato al server MCP del
laboratorio, i cui strumenti di scrittura chiedono una parola d'ordine
dedicata. Le azioni sono le stesse:

- aggiungere, annullare o rifare una misura, e decidere GO o NO-GO al
  posto del decisore AI;
- approvare una versione della regola, o **tornare a quella di prima** con
  un comando: è l'interruttore d'emergenza;
- correggere un evento del catalogo;
- **mettere in pausa** il laboratorio e riprenderlo. La pausa è una riga
  nell'archivio, quindi vale subito senza riavviare niente: non parte
  nessuna misura nuova e il pianificatore non propone, mentre quella in corso
  finisce. Le spiegazioni delle regioni e la lettura dei giornali
  continuano, perché sono un servizio al pubblico e non una decisione.

Ogni azione, anche quella rifiutata, scrive una riga nel registro delle
azioni del laboratorio, con chi l'ha fatta.

### Quando arriva agli avvisi

Lo stato d'allerta per comune si calcola già e si vede nella lista dei
comuni della mappa, ma **gli avvisi restano per cella** finché un confronto
di tre giorni, in sola lettura, non avrà mostrato che il carico per comune
resta sotto il tetto del 10 %. Solo allora gli avvisi diventano per comune,
e una versione attivata dal laboratorio arriva davvero alle notifiche. Il
[capitolo 7](07-come-gira.md#allerta-per-comune) racconta il calcolo e il
caso del comune «non misurato adesso».

??? note "Per chi sviluppa"
    - Versioni: `lab_parameter_versions` (migrazione 111), validazione in
      `core/parameter_promotion.decide` con `config/parameter_promotion.yaml`
      (`prospective.min_events` 30, `min_episodes` 10, `load_tolerance`
      0,10; `rollback.lead_recall_drop` 0,05, `min_days` 7); audit in
      `lab_parameter_audit`. Interruttore: `LAB__APPLY` (default `false`) o
      `limen lab params approve`.
    - Attivazione: funzioni `SECURITY DEFINER` `lab_params_activate`,
      `lab_params_rollback`, `lab_params_reject` (migrazioni 129 e 130, di
      `limen`); `limen_lab` non ha `UPDATE` sulle versioni. Dalla 130
      l'attivazione rifiuta una `alert_rule` che non aggrega con `day`, e il
      rifiuto scrive da sé la sua riga di audit.
    - Prova in ombra: comando `prospective-shadow` (settimanale) con
      `lab_prospective_evidence` (migrazione 126); conferma: `active-health`
      (giornaliero), attore `lab:active-health`. Tutte e due sono voci
      `every:` di `config/lab_programma.yaml`.
    - Correzioni: `event_corrections` (migrazione 128, solo INSERT),
      applicate da `build_catalogue`; `limen lab correct-event` o
      `lab_correct_event`. `limen backtest` e il gate ML leggono ancora le
      tabelle originali.
    - Pausa: `limen lab pause` / `resume`, tabella `lab_control`
      (migrazione 127). Strumenti MCP di scrittura di `limen-lab`
      (`lab_add`, `lab_cancel`, `lab_retry`, `lab_decide`,
      `lab_params_approve`, `lab_params_rollback`, `lab_pause`,
      `lab_resume`, `lab_correct_event`) dietro `LAB__ADMIN_TOKEN`, mai
      `MCP_ADMIN_TOKEN`; ogni azione è una riga di `lab_actions`.
    - Decisore AI: job `limen-lab-decider` (`limen.lab_agents.decider`,
      ogni `LAB__DECIDER_INTERVAL_MINUTES`), parte pura in
      `core/lab_decider.py` con `config/lab_decider.yaml` (prompt, tetto di
      chiamate, confidenza minima, memoria, finestra di conferma 21 giorni);
      ruolo LLM `Decider` (`LLM__MODELS__DECIDER`), dentro il tetto mensile.
      Registro `lab_ai_decisions` (migrazione 131), letto da
      `GET /api/lab/ai-decisions`, dallo strumento MCP `lab_ai_decisions` e
      da `limen lab decisions`.
    - Container: `limen-lab` (coda, `limen lab run`), `limen-lab-agents`
      (i lavori con un modello e il pianificatore, `limen lab agents`, unico
      con le chiavi dei modelli), `limen-lab-api` (REST `/api/lab/*` e MCP,
      porta 8770 sul loopback).

## Gap e come chiuderli

| Gap | Intervento |
|---|---|
| Ottimizzazione dei parametri non ancora generalizzata | [limen-ml#12](https://github.com/agent-engineering-studio/limen-ml/issues/12) |
| Fold e metriche rigorosi | [limen-ml#13](https://github.com/agent-engineering-studio/limen-ml/issues/13), [#14](https://github.com/agent-engineering-studio/limen-ml/issues/14) |
| Capacità effettive dei LLM locali | [limen-agents#15](https://github.com/agent-engineering-studio/limen-agents/issues/15) |
| Contratti e valutazioni agentiche | [limen-agents#13](https://github.com/agent-engineering-studio/limen-agents/issues/13) |
| Isolamento e integrazione applicativa | [Limen #866](https://github.com/agent-engineering-studio/limen/issues/866), [#873](https://github.com/agent-engineering-studio/limen/issues/873) |
| Gli avvisi pubblici sono ancora per cella: la regola del laboratorio arriva alle notifiche solo dopo il confronto di tre giorni | [#884](https://github.com/agent-engineering-studio/limen/issues/884) |
| I backtest e l'esame del modello ML leggono ancora il catalogo senza correzioni | [#884](https://github.com/agent-engineering-studio/limen/issues/884) |

??? note "Per chi sviluppa"
    Le epiche di libreria sono limen-ml#11 e limen-agents#13.
    Le issue applicative #870–#881 adottano API e release compatibili
    dopo i test, senza copiare algoritmi. Il libro usa il numero 23
    perché il 22 è il [capitolo sul meteo](22-meteo-autonomo.md) (#863).
    Verificare sempre lo stato reale delle issue e del lockfile.

## Per approfondire

- [limen-ml: README e codice](https://github.com/agent-engineering-studio/limen-ml).
- [limen-agents: README e codice](https://github.com/agent-engineering-studio/limen-agents).
- [Optuna: documentazione](https://optuna.readthedocs.io/).
- [Capitolo 5](05-misurare.md), [capitolo 6](06-ml-e-ai.md),
  [capitolo 16](16-incertezza.md), [capitolo 17](17-ai-memoria.md).
- [Report Ground Truth del progetto](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/limen90-ground-truth.md).
