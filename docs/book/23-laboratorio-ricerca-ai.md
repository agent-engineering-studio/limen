# 23. Limen Autonomous Research Lab

!!! abstract "In breve"
    Limen Lab separa la ricerca dal servizio operativo. Gli agenti formulano
    ipotesi, gli algoritmi numerici cercano configurazioni, il laboratorio
    misura e un validatore indipendente controlla i risultati. Non occorre
    addestrare un modello linguistico: si usano esclusivamente LLM già
    disponibili, con strumenti e risposte verificati. La previsione
    operativa rimane deterministica e le modifiche richiedono autorizzazione.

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
| limen-core | Scoring, evidenze, metriche e verifica scientifica | Dipendere da agenti o applicazione |
| Limen Lab | Coda, broker, manifest, risorse, isolamento, memoria e UI | Confondere ricerca e produzione |

Al momento della revisione i manifest dichiarano limen-ml 0.1.10 e
limen-agents 0.6.5; Limen le referenzia già. La prima contiene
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

Il ruolo Knowledge ha oggi una base deterministica: `limen lab libro`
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

Il wireframe è una proposta, non una schermata reale. La #880
prevede gate in dry-run e shadow, rollback e autorizzazione umana.
LAB__APPLICA resta disattivato secondo la policy di questa campagna.
Un'eventuale politica diversa richiederà revisione esplicita e
prove separate. Limen non emette allerte ufficiali.

## Gap e come chiuderli

| Gap | Intervento |
|---|---|
| Ottimizzazione dei parametri non ancora generalizzata | [limen-ml#12](https://github.com/agent-engineering-studio/limen-ml/issues/12) |
| Fold e metriche rigorosi | [limen-ml#13](https://github.com/agent-engineering-studio/limen-ml/issues/13), [#14](https://github.com/agent-engineering-studio/limen-ml/issues/14) |
| Capacità effettive dei LLM locali | [limen-agents#15](https://github.com/agent-engineering-studio/limen-agents/issues/15) |
| Contratti e valutazioni agentiche | [limen-agents#13](https://github.com/agent-engineering-studio/limen-agents/issues/13) |
| Isolamento e integrazione applicativa | [Limen #866](https://github.com/agent-engineering-studio/limen/issues/866), [#873](https://github.com/agent-engineering-studio/limen/issues/873) |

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
