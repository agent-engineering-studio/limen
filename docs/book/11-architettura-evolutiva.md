# 11. Limen 90: architettura evolutiva e metodologia scientifica

!!! abstract "In breve"
    - Il traguardo è anticipare entro 72 ore il 90 % degli eventi veri, con al massimo il 10 % dei comuni-giorno in allerta. Sono due condizioni inseparabili, non una percentuale generica di accuratezza.
    - Limen cresce attraverso cinque fasi: fondamenta scientifiche, qualità degli ingressi, ricerca di nuovi modelli, calibrazione per pericolo e consolidamento operativo.
    - Il motore deterministico resta il titolare; i nuovi metodi sono sfidanti, provati su dati indipendenti prima di ogni eventuale promozione.
    - Il sistema che produce una previsione è separato dal sistema che la verifica. Un dato ignoto non è zero, un punteggio non è automaticamente una probabilità, una simulazione del passato non è una previsione emessa allora.
    - L'AI può aiutare a cercare prove, diagnosticare errori e spiegare risultati. Non può cambiare i punteggi. Una soglia nuova la può proporre, ma entra in servizio solo dopo l'esame sigillato e la prova in ombra, con un'autorizzazione e un ritorno automatico alla regola di prima se peggiora.
    - Dal dicembre 2026 il servizio ha **tre ruoli**: `limen-core` raccoglie e calcola senza AI, `limen-lab` misura, decide e corregge con l'AI, `limen` mostra.

## Un'architettura che impara dai propri errori

I [capitoli 2](02-le-librerie.md), [3](03-i-dati.md) e
[4](04-i-motori.md) descrivono i mattoni, le fonti e il calcolo del
punteggio. I [capitoli 5](05-misurare.md) e [6](06-ml-e-ai.md)
spiegano come si verifica quel calcolo e il ruolo dell'apprendimento
automatico. Qui colleghiamo queste parti in un disegno unitario: non
soltanto l'architettura che produce i colori della mappa, ma anche quella
che consente di migliorarli in modo controllato.

Immaginiamo una bilancia. Non basta aggiustarla ogni volta che sembra
sbagliare: occorrono pesi campione, un procedimento di prova ripetibile e
un registro delle modifiche. Lo stesso vale per Limen. Se cambiamo insieme
la pioggia, la soglia d'innesco e il modo di contare le frane, non possiamo
sapere quale modifica abbia prodotto un miglioramento.

Chiamiamo **Limen 90** il programma di ricerca che organizza questo
processo. È la strategia dell'[epica #345](https://github.com/agent-engineering-studio/limen/issues/345),
non un motore nuovo né un risultato già raggiunto. Le cinque fasi
descritte in questo capitolo sono un'architettura obiettivo: alcune parti
esistono già, altre sono da verificare o da implementare. L'ordine indica
le dipendenze logiche, non cinque rilasci obbligatori in successione.

## Il bersaglio: trovare gli eventi senza accendere tutta la mappa

Il *recall*, o quota di eventi intercettati, è il rapporto fra eventi
anticipati ed eventi verificabili. Nel protocollo della #345 un evento
è anticipato se il suo comune supera la classe Moderato (o è in Moderato)
nelle 72 ore precedenti, distinguendosi dal proprio sfondo secondo
`verifications-report`. Nel codice di `limen_core.verification.event_outcome`,
il preavviso minimo predefinito per il verdetto `ahead` è 6 ore;
il chiamante seleziona le corse pertinenti. Non si può attribuire un
anticipo certo a un evento conosciuto soltanto al giorno: l'uso del
fine giornata fornisce un limite superiore al preavviso, non l'ora
dell'evento. La correzione metodologica è tracciata in
[limen-core#63](https://github.com/agent-engineering-studio/limen-core/issues/63). Il *carico* è la quota di comuni-giorno almeno
Moderato nello stesso periodo rappresentativo. Se dieci comuni sono
monitorati per dieci giorni, il denominatore del carico è cento
comuni-giorno; dieci di questi in allerta significano il 10 %.

Per esempio, in una prova **ipotetica**, anticipare 90 eventi su 100 e
accendere 100 comuni-giorno su 1.000 soddisfa i due bersagli. Anticipare
95 eventi accendendone 500 non li soddisfa. Non si può dichiarare migliore
il secondo motore guardando soltanto il recall.

Il 90 % non è una probabilità da attribuire a una singola cella né una
misura di accuratezza complessiva. Un evento può interessare più celle o
comuni; le celle dello stesso episodio non sono osservazioni indipendenti.
Le epiche per pericolo usano anche misure per cella, superficie e
comune-evento: si conservano separatamente, senza confrontare direttamente
denominatori diversi.

Il rapporto fra recall e carico aiuta a leggere una prova, ma non
sostituisce precisione, falsi allarmi, preavviso e incertezza. I confronti
vanno fatti anche allo stesso carico e sullo stesso insieme di eventi.
Un intervallo di confidenza, stimato raggruppando episodi e territori,
dice quanto sia incerta la misura. Il bersaglio resta un'ipotesi da
verificare per ogni pericolo e orizzonte, non una garanzia.

## Due percorsi, una sola evidenza

L'architettura mantiene separati il percorso operativo e il percorso
sperimentale. Il primo riceve i dati disponibili, li trasforma in fattori,
calcola un punteggio con la versione approvata del motore e lo pubblica.
Il secondo conserva ciò che era noto al momento della previsione,
raccoglie eventi osservati successivamente, rigioca il passato e verifica
gli sfidanti. I dati successivi servono a misurare, non a migliorare
retroattivamente una previsione.

```mermaid
flowchart TD
    F["Fonti: territorio, meteo, sensori"] --> I["Librerie e integrazioni"]
    I --> Q["Qualità, provenienza, tempo di disponibilità"]
    Q --> X["Fattori disponibili all'istante di previsione"]
    X --> V["V1: motore titolare"]
    V --> P["Mappa, API e storico operativo"]
    X --> R["Archivio point-in-time / snapshot di ricerca"]
    E["Eventi veri e osservazioni indipendenti"] --> G["Ground Truth verificato"]
    G --> B["Benchmark riproducibile"]
    R --> B
    R --> C["Sfidanti e ablation"]
    C --> B
    V -. "baseline versionata" .-> B
    B --> O["Osservatorio e diagnosi degli errori"]
    O --> H["Revisione umana: GO / NO-GO"]
    H -. "solo modifica approvata e testata" .-> V
    O --> D["Evidenze per OpenDecision"]
```

Le librerie conservano responsabilità specializzate; Limen orchestra e
decide come gestire fallback e qualità. Non serve un nuovo database o
un servizio per ogni riquadro del diagramma: i riquadri rappresentano
responsabilità logiche, da mappare sul codice esistente dopo l'audit.
Il documento tecnico `docs/architecture.md` descrive la forma del sistema;
questo capitolo spiega il suo processo di evoluzione.

## Tre ruoli: chi raccoglie, chi misura e decide, chi mostra

Il disegno a due percorsi ha preso una forma concreta l'8 dicembre 2026
([#884](https://github.com/agent-engineering-studio/limen/issues/884)).
Prima il laboratorio era un ospite: misurava, ma quello che decideva non
arrivava agli avvisi, e le misure erano sparse fra l'ufficio calcoli, i
comandi a mano e il laboratorio. Ora i servizi sono tre, con confini netti.

```mermaid
flowchart LR
    subgraph C["limen-core: raccoglie e calcola"]
        C1["Dati da tutte le fonti"] --> C2["Motori deterministici e previsioni"]
        C2 --> C3["Stato d'allerta per comune e avvisi"]
        C2 --> C4["Machine learning in ombra"]
    end
    subgraph L["limen-lab: misura, decide, corregge"]
        L1["Misure periodiche in coda"]
        L2["AI: spiegazioni, cronaca, revisore, pianificatore"]
        L3["Proposte di regola, prova in ombra, rollback"]
    end
    subgraph M["limen: mostra"]
        M1["Mappa e API in sola lettura"]
    end
    DB[("Un solo archivio")]
    C --> DB
    L --> DB
    DB --> M
    L3 -. "versione approvata della regola" .-> C3
    P(["Una persona: terminale o MCP"]) --> L
```

*I tre servizi. Solo `limen-core` scrive punteggi e manda avvisi; solo
`limen-lab` usa l'AI; `limen` legge. L'unico filo fra laboratorio e avvisi è
una versione della regola per comune, approvata e registrata.*

- **`limen-core`** raccoglie i dati, fa girare i motori deterministici, le
  previsioni, lo stato d'allerta per comune, gli avvisi e il machine
  learning (anche lo sfidante in ombra e il controllo della deriva, che
  decide il riaddestramento). Possiede l'archivio. **Non ha AI**: se i modelli
  linguistici sono giù, nessun avviso rallenta.
- **`limen-lab`** ha tutta l'intelligenza artificiale: le spiegazioni, la
  lettura della cronaca, il revisore dei testi, il riepilogo della qualità
  dei dati, il pianificatore delle prove. Esegue le misure periodiche
  (verifiche, sfidante, benchmark, prova in ombra) e propone correzioni. Non
  scrive mai un punteggio, una classe o un avviso.
- **`limen`** è la mappa con la sua API: legge e basta.

Un test che gira a ogni modifica del codice fallisce se un ruolo esce dal
suo perimetro, per esempio se l'ufficio calcoli o l'API importano un modello
linguistico, o se il laboratorio importa la spedizione degli avvisi.

**L'AI corregge, ma lascia traccia.** Il laboratorio corregge in tre modi, e
nessuno tocca un punteggio:

1. **i parametri**: propone una versione della regola d'allerta per comune;
   la versione deve superare l'esame sul periodo sigillato e una **prova in
   ombra** sui giorni nuovi, e si attiva solo con un'autorizzazione. Dopo
   l'attivazione il laboratorio la riguarda ogni giorno e, se peggiora,
   **torna da solo alla regola di prima** ([capitolo 23](23-laboratorio-ricerca-ai.md));
2. **i fatti**: corregge il catalogo degli eventi veri (un doppione, il
   comune o la data sbagliati, una fonte non indipendente) aggiungendo una
   riga a un registro delle correzioni, mai riscrivendo l'originale. Le
   misure si rifanno sul catalogo corretto;
3. **i testi**: il revisore segnala una spiegazione non fedele ai numeri.

Il laboratorio, poi, **non scrive la verità con cui si misura**: le schede
degli eventi le scrive un ruolo separato dell'archivio (quello della lettura
dei giornali), e chi misura e decide può solo aggiungere correzioni al
registro. Un esperimento non può riscrivere il proprio metro.

??? note "Per chi sviluppa"
    - Servizi e container: `core` (`limen-core`), `lab` (`limen-lab`),
      `lab-agents` (`limen-lab-agents`), `lab-api` (`limen-lab-api`), `api`
      (`limen-api`); compose `docker-compose.backend.yml` e
      `docker-compose.frontend.yml`, inclusi da `docker-compose.demo.yml`.
    - Confini: `tests/unit/test_service_boundaries.py`. Ruoli del database:
      `limen_lab` (`lab`, `lab-api`) e `limen_lab_agents` (`lab-agents`,
      migrazione 125), che scrive le tabelle della verità; `limen_lab` può
      solo inserire in `event_corrections` (migrazione 128).
    - L'ADR «Il livello d'allerta per comune» in `docs/architecture.md`
      spiega la decisione, le guardie e l'attivazione nel database
      (migrazione 129).

## Fase 1. Fondamenta scientifiche

### La verità indipendente

Un evento non è vero perché Limen lo ha segnalato. Per misurare gli errori
serve un catalogo indipendente, chiamato *Ground Truth* (verità di
riferimento). Per le frane si parte da e-ITALICA, FraneItalia e inventari
regionali; per le alluvioni da Copernicus EMS, osservazioni e registri
degli enti; per gli incendi da EFFIS, catasti comunali e rilevazioni
FIRMS verificate. La cronaca aggiunge episodi piccoli e datati, purché
la fonte sia verificata e non selezionata soltanto in base alle segnalazioni
di Limen.

Ogni episodio conserva tempo, luogo, precisione, tipo, fonti, licenza,
stato della verifica e identificatore di deduplicazione. Un articolo
ripreso da più giornali non diventa più eventi indipendenti. Una zona non
osservata da un satellite non diventa una zona senza allagamento.
La maschera di osservazione specifica dove e quando possiamo valutare
anche le mancate segnalazioni.

### Il banco di prova

Il Benchmark Framework estende gli strumenti già descritti nel capitolo 5.
Una previsione è identificata dall'ora di emissione, dall'orizzonte e dalla
versione del motore. Ogni ingresso deve essere stato disponibile a
quell'ora: questo è il significato di *point-in-time*. Una rianalisi
meteorologica o un dato satellitare pubblicato dopo l'evento può aiutare
a diagnosticare un errore, ma non va spacciato per previsione originale.

Si distinguono i dati per addestrare un modello, quelli per scegliere le
soglie e quelli per l'esame finale. L'esame separa territori, periodi ed
episodi; una frana non può comparire nel training in una cella e nel test
in quella accanto. Il registro di ogni prova conserva fonti, versioni,
configurazione, identificatori dei dati, partizioni, comandi e risultati,
comprese le prove negative.

### Preparare l'apprendimento automatico

La verifica della pipeline ML (*readiness*) controlla che i dati di
addestramento, il feature store, il registro MLflow e gli artefatti
siano realmente disponibili e riproducibili. Le caratteristiche
(*feature*) calcolate per imparare devono avere lo stesso significato
di quelle calcolate quando il modello lavora. Un modello in ombra
(*shadow*) produce risultati sperimentali senza cambiare la mappa.
L'esecuzione stabile in ombra non è ancora una prova di superiorità.

??? note "Per chi sviluppa"
    - Riusare `verifiche_eventi`, `verifications-report`, i backtest di
      Limen, `limen_core.backtest` e la pipeline ML/MLflow.
    - Le attività sono l'audit #345, Ground Truth #825, Benchmark
      Framework #826 e ML Readiness #833.
    - L'uscita della fase è un contratto di dati e misure condiviso,
      con baseline verificata e limiti dichiarati, non una modifica
      dello scoring.

## Fase 2. Ottimizzazione delle fonti

### Il tempo previsto e il tempo osservato

La pioggia è un ingresso fondamentale per frane e alluvioni. Una
formula non può recuperare un temporale che nessuna previsione ha
localizzato. Nel caso della frana discusso nella #712, la diagnosi
su cinque finestre ha associato 61 dei 62 mancati eventi a un
cancello pluviometrico chiuso. È un'indicazione per quella prova,
non una legge valida per ogni frana italiana.

L'intelligenza meteorologica multimodello valuta più previsioni,
quando archivi, licenze e risoluzioni lo consentono. Un *ensemble*
è un insieme di scenari che esprime l'incertezza del tempo futuro.
La quota di membri sopra una soglia può essere calibrata rispetto
alle osservazioni. EFI (Extreme Forecast Index) e SOT (Shift of
Tails), se disponibili, aiutano a riconoscere scenari insoliti
rispetto alla climatologia: non indicano da soli il luogo o
la probabilità di una frana.

Il radar e i pluviometri controllano ciò che accade vicino al
suolo. Il *nowcasting* stima l'evoluzione immediata della pioggia,
a partire dalle osservazioni più recenti. IRENE è un candidato
per la prima ora: non va accreditato di un miglioramento a tre
giorni. La qualità del radar, la copertura, la latenza e gli errori
dei pluviometri vanno misurati prima della fusione delle fonti.

### La previsione fluviale

Per i fiumi, GloFAS fornisce scenari di portata. La *skill* misura
quanto una previsione migliora rispetto a un riferimento, a un
certo orizzonte. Un grande fiume e un piccolo bacino che si allaga
in poche ore non sono lo stesso problema. Le issue #807 e #808
prevedono prima la verifica dei file di reforecast, poi la misura
di skill per orizzonte e dimensione del bacino. Una verifica
contro la rianalisi di GloFAS non basta a dimostrare la capacità
di anticipare alluvioni osservate sul terreno.

### La diagnosi degli errori

Failure Intelligence propone un dossier riproducibile per ogni
errore: previsione emessa, fattori, soglie, osservazioni indipendenti,
dati mancanti, ipotesi e causa accertata. Si studiano anche i
falsi positivi e i veri positivi, non soltanto i mancati allarmi.
Un agente linguistico può suggerire una spiegazione citando i
dati, ma non decide se una causa è dimostrata e non modifica il motore.

??? note "Per chi sviluppa"
    - #807 precede #808; #827 coordina le previsioni multimodello,
      #643 le osservazioni radar e #832 la diagnosi.
    - La skill meteorologica si misura contro osservazioni; il valore
      per Limen si misura poi sul recall, sul carico e sul preavviso
      dei pericoli. Sono due esperimenti distinti.
    - La fase si conclude con ingressi documentati per orizzonte e
      regione e con un registro degli errori utilizzabile nei benchmark.

## Fase 3. Ricerca scientifica avanzata

Una volta stabilita la prova, possiamo cambiare un ingrediente alla
volta. La *ablation* è il confronto fra due versioni identiche salvo
un fattore o un gruppo di fattori. Serve a capire il contributo
incrementale di una novità, non soltanto il risultato finale.

### Suscettibilità quando l'inventario è incompleto

La suscettibilità descrive quanto un territorio è predisposto a un
fenomeno, indipendentemente da quando accadrà. IFFI registra frane
censite: una bassa densità può significare poche frane oppure un
inventario incompleto. La ricerca #815 confronta il punteggio S
con un modello a rapporti di frequenza (FR) che usa pendenza, TWI
(indice topografico di umidità) e litologia, senza densità IFFI.
La #824 rende il confronto ispezionabile dalla UI, con fonti,
strati ignoti e affidabilità dell'inventario.

La prova riportata nella #815 sull'Appennino bolognese ha dato
AUC 0,726 per FR e 0,669 per la S semplificata; nella Daunia,
con inventario scarso, FR ha ottenuto 0,676 contro 0,762 della
S di benchmark. Sono misure di discriminazione della suscettibilità,
non recall di previsione a 72 ore, e il riferimento non è ancora
la S completa di produzione. Le etichette derivate da IFFI e la
densità IFFI possono essere dipendenti. Perciò il risultato non
giustifica una sostituzione di S e richiede verità indipendente.
La UI sperimentale può esporre i risultati anche quando la decisione
scientifica è NO-GO.

### Osservazione terrestre e modelli preaddestrati

Un satellite radar può riconoscere acqua sulla superficie anche
quando le nuvole ostacolano le immagini ottiche. Un *foundation
model* è un modello preaddestrato su grandi quantità di dati,
che può essere adattato a un compito più specifico. La #830
valuta TerraMind (e alternative motivate) partendo dalle immagini
Sentinel-1 già disponibili nella ricerca Copernicus EMS.

L'uscita è anzitutto una mappa dell'acqua osservata, da controllare
contro etichette indipendenti. Non è una previsione di dove l'acqua
arriverà. Solo una caratteristica effettivamente disponibile prima
dell'evento può essere candidata come ingresso del motore.
Prima di pagare risoluzioni più fini o addestramenti più costosi
si confronta il modello con le soglie semplici sulla stessa prova.

### Il territorio come grafo

Una griglia non rappresenta esplicitamente il collegamento fra
una cella a monte e una a valle. Un grafo diretto può rappresentare
questa relazione: i nodi sono celle o tratti del reticolo, gli archi
seguono il drenaggio. La #831 parte da DEM, reticolo, area contribuente
e quota sopra il drenaggio (HAND), misurando prima caratteristiche
fisiche semplici. Una rete neurale su grafo (GNN) è uno sfidante
eventuale, non un prerequisito. Il test separa bacini ed episodi
per evitare che la stessa piena compaia nel training e nel test.

### Memoria degli eventi analoghi

La #829 esplora una domanda: quando la situazione attuale assomiglia
a una situazione passata, quella somiglianza aggiunge informazione
alla previsione? Un metodo semplice recupera i K vicini più simili
(k-nearest neighbours) secondo caratteristiche disponibili all'istante
di previsione. I precedenti devono essere realmente anteriori e
non appartenere allo stesso episodio. L'analogia può essere una
feature dello sfidante, oppure una spiegazione con fonte e distanza;
non dimostra da sola una relazione causale.

### Adattare senza imparare a memoria

Il territorio italiano non è omogeneo. La #828 confronta un motore
nazionale con varianti per aree fisicamente motivate o qualità
dei dati, senza assumere che venti modelli regionali siano migliori.
Il *partial pooling* condivide informazione fra gruppi: una regione
con pochi eventi eredita in parte il comportamento generale, invece
di stimare pesi instabili da pochi esempi. Si misura la generalizzazione
su regioni e anni non visti, con fallback dichiarato quando mancano dati.
Non si cambiano automaticamente le soglie sulla base di un singolo
evento o di una spiegazione generata da un LLM.

??? note "Per chi sviluppa"
    - #815 è il gate scientifico, #824 il laboratorio; non sono due
      implementazioni concorrenti dello stesso motore.
    - #830 coordina copernicus-ems#32; #831 parte da feature topologiche
      prima di GNN; #829 riusa il feature store; #828 usa i risultati
      già validati delle fonti e della suscettibilità.
    - Gli esperimenti possono partire in parallelo su worktree
      distinti, ma il confronto finale usa dataset e benchmark
      congelati e una baseline comune.

## Fase 4. Calibrare i tre pericoli

La calibrazione non è la ricerca del numero che fa apparire migliore
una tabella. È la scelta motivata di parametri e soglie su un campione
di calibrazione, verificata su un esame indipendente. Se il punteggio
vuole essere una probabilità, occorre dimostrarne l'affidabilità
probabilistica: per esempio verificare con diagrammi di affidabilità
e Brier score che gli eventi siano compatibili con le frequenze
previste. Il punteggio V1 da 0 a 1 non è automaticamente una
probabilità.

Per la frana (#712) la priorità è migliorare l'innesco meteorologico
senza far suonare più spesso l'allarme. Il benchmark citato nell'epica
riporta il 74 % dei comuni colpiti e il 9,7 % di carico per il cancello
0,6; il cancello 0,5 porta rispettivamente all'83 % e al 13,1 %.
Il secondo non rispetta il limite del 10 %. Il primo traguardo
dell'epica è l'80 % con carico in produzione entro il 10 %, da
verificare con lo storico reale; il 90 % resta l'obiettivo generale.

Per l'alluvione (#713) vanno distinti allagamento pluviale,
alluvione fluviale e piena improvvisa. I due rami del motore
devono essere misurati insieme e separatamente; un dato di portata
su un grande fiume non risolve un nubifragio urbano. Il gate
intermedio dell'epica è hit rate almeno 70 %, falsi allarmi
non oltre il 30 % e preavviso almeno 12 ore. Prima di attivare
i correttivi del terreno serve evidenza indipendente in Calabria.

Per l'incendio (#714) è utile distinguere la possibilità di innesco
dalle condizioni di propagazione. Il FWI descrive il tempo favorevole
all'incendio, ma non rappresenta da solo tutte le cause di innesco.
Combustibile, fenologia, fulmini e attività umana sono ipotesi
da misurare separatamente. La prima tappa dell'epica è il 75 %
delle celle bruciate con il 10 % di territorio in allerta;
questa unità non va confusa con quella della #345.

Il motore V1 resta il titolare (*champion*) finché uno sfidante
(*challenger*) non dimostra un vantaggio indipendente. La scelta
di promozione ha criteri stabiliti prima della prova: miglioramento
al carico consentito, intervallo d'incertezza, stabilità nei gruppi
critici, disponibilità e latenza dei dati, costo, possibilità
di ripristino. Si documenta anche il NO-GO. La modifica di una
soglia pubblica non è mai un suggerimento autonomo di un agente:
la regola per comune cambia solo attraverso una versione registrata,
con l'esame sigillato, la prova in ombra, un'autorizzazione e il
ritorno automatico alla versione di prima se peggiora.

## La previsione si precisa avvicinandosi all'evento

A 72 ore le previsioni possono segnalare uno scenario su un'area
estesa senza localizzare un singolo temporale. Avvicinandosi
all'evento, dati locali e osservazioni possono rendere più utile
la localizzazione. Il disegno prevede verifiche per orizzonti
distinti, non un artificio per accreditare alla previsione
l'informazione del radar arrivata dopo.

| Orizzonte | Informazione candidata | Limite da verificare |
|---|---|---|
| 48–72 ore | Ensemble, anomalie climatiche e scenari fluviali | Localizzazione dei fenomeni convettivi |
| 12–48 ore | Meteo aggiornato, stato antecedente, portate | Errore di posizione e intensità |
| 2–12 ore | Previsioni locali, osservazioni e sensori disponibili | Copertura e latenza |
| 0–2 ore | Radar, pluviometri, nowcasting | Nascita di nuovi temporali, picchi e durata utile |

La tabella è una proposta di ricerca. Non descrive precisioni
geografiche garantite né autorizza ad ampliare le aree in allerta
oltre il limite per migliorare il recall apparente.

## Fase 5. Consolidamento della piattaforma

### Rendere le prove visibili

Scientific Observatory (#834) riusa la diagnostica e il laboratorio
#824 per mostrare risultati reali per regione, stagione, pericolo,
orizzonte e versione. Ogni misura ha il proprio denominatore,
periodo, soglia e provenienza. Le verifiche live, i replay, i
backtest e i modelli in ombra sono riconoscibili. Una misura mancante
si mostra come non misurata, non con una percentuale inventata.
L'osservatorio non è la mappa pubblica del pericolo e non ne
cambia il calcolo.

### Rendere il servizio riproducibile e resistente ai guasti

La qualità di un algoritmo non basta se il servizio non riceve
dati aggiornati o perde lo storico. L'epica #618 comprende
monitoraggio dei job, provenienza, sicurezza, backup esterno e
prova di ripristino. Questi lavori possono iniziare prima della
quinta fase: sono prerequisiti operativi trasversali. La ricerca
usa copie, snapshot e ambienti isolati; non compete per risorse
con un servizio critico senza una decisione esplicita.

### Rendere le evidenze utilizzabili nelle decisioni

La #768 collega Limen a OpenDecision come situation room. Gli
strumenti MCP forniscono fatti datati, fonti, incertezze e
limiti; l'operatore resta responsabile della decisione e della
firma. L'integrazione non trasforma gli avvisi di Limen in
allerte ufficiali e non attribuisce al modello linguistico
autorità sulla sicurezza.

## Organizzare il lavoro: dipendenze, non una lista di desideri

La tabella raccoglie la sequenza operativa concordata al 5 dicembre
2026. È un indice del programma, non lo stato corrente delle
issue: quello si verifica su GitHub.

| Fase | Sequenza consigliata | Condizione di uscita |
|---|---|---|
| 1 | [#345](https://github.com/agent-engineering-studio/limen/issues/345) → [#825](https://github.com/agent-engineering-studio/limen/issues/825) → [#826](https://github.com/agent-engineering-studio/limen/issues/826) → [#833](https://github.com/agent-engineering-studio/limen/issues/833) | Contratti, dati e baseline riproducibili |
| 2 | [#807](https://github.com/agent-engineering-studio/limen/issues/807) → [#808](https://github.com/agent-engineering-studio/limen/issues/808) → [#827](https://github.com/agent-engineering-studio/limen/issues/827) → [#643](https://github.com/agent-engineering-studio/limen/issues/643) → [#832](https://github.com/agent-engineering-studio/limen/issues/832) | Skill delle fonti e diagnosi documentate |
| 3 | [#815](https://github.com/agent-engineering-studio/limen/issues/815) → [#824](https://github.com/agent-engineering-studio/limen/issues/824) → [#830](https://github.com/agent-engineering-studio/limen/issues/830) → [#831](https://github.com/agent-engineering-studio/limen/issues/831) → [#829](https://github.com/agent-engineering-studio/limen/issues/829) → [#828](https://github.com/agent-engineering-studio/limen/issues/828) | Contributi incrementali misurati, decisioni GO/NO-GO |
| 4 | [#712](https://github.com/agent-engineering-studio/limen/issues/712) → [#713](https://github.com/agent-engineering-studio/limen/issues/713) → [#714](https://github.com/agent-engineering-studio/limen/issues/714) | Calibrazioni indipendenti, eventuale promozione revisionata |
| 5 | [#834](https://github.com/agent-engineering-studio/limen/issues/834) → [#618](https://github.com/agent-engineering-studio/limen/issues/618) → [#768](https://github.com/agent-engineering-studio/limen/issues/768) | Evidenze consultabili, servizio verificato, decisione umana |

La #807 può partire subito, mentre la #808 ne attende la prova.
La #824 può procedere accanto alla #815, senza dipendere da un
risultato positivo. #825 e #826 concordano il contratto dati;
gli audit #833, #827 e #832 possono iniziare in parallelo, ma
la validazione finale richiede baseline congelate. Le epiche
#345, #712, #713, #714 e #618 coordinano più lavori: non si
chiudono al termine di un singolo esperimento. Ogni modifica
mantiene la propria issue, il proprio ramo e la propria PR,
secondo le convenzioni del progetto. Il libro spiega la teoria;
le issue conservano il dettaglio esecutivo e lo stato.

## Gap e come chiuderli

| Gap | Che cosa serve | Riferimenti |
|---|---|---|
| Verità osservata incompleta e non uniforme | Registri datati, licenze, precisione, copertura e deduplicazione | #825, #826 |
| Riproducibilità ML e dei benchmark da verificare | Snapshot, versioni, artefatti e test in ombra | #833, #826 |
| Limiti di pioggia, portate e localizzazione | Archivi di forecast realmente emessi, pluviometri e idrometri | #807, #808, #827, #643 |
| Nuovi modelli senza evidenza indipendente sufficiente | Prove con e senza feature, territori ed eventi non visti | #815, #824, #828–#831 |
| Diagnosi e visibilità degli errori | Dossier verificabili e osservatorio con provenienza | #832, #834 |
| Promozione e continuità operative | Test, rollback, revisione umana, ripristino | #712–#714, #618, #768 |

La disponibilità dei provider resta un vincolo. Nelle evidenze
del programma EEA HRL ha risposto 503, l'accesso CLMS per EGMS
ha risposto 403 e GloFAS richiede verifica di accesso/licenza EWDS.
Sono blocchi da ricontrollare, non affermazioni che i servizi
siano indisponibili oggi. Nessuno di questi autorizza a inventare
dati o a considerare conclusa una misura non eseguita.

## Per approfondire

- [Capitolo 5: misurare prima di cambiare](05-misurare.md).
- [Capitolo 6: machine learning e AI](06-ml-e-ai.md).
- [Capitolo 9: dati e standard mancanti](09-cosa-manca.md).
- [Capitolo 10: partecipare e roadmap](10-partecipare.md).
- [Registro dei gap](appendice-d-gap.md) e [bibliografia](appendice-b-bibliografia.md).
- [Epica #345, protocollo e programma di ricerca](https://github.com/agent-engineering-studio/limen/issues/345).
- [Architettura tecnica del repository](https://github.com/agent-engineering-studio/limen/blob/main/docs/architecture.md).
- [Ricerca sulla suscettibilità #815](https://github.com/agent-engineering-studio/limen/issues/815) e [Copernicus EMS #32](https://github.com/agent-engineering-studio/copernicus-ems/issues/32), fonti per le prove e ipotesi citate.

## Dalla teoria alle discipline

I capitoli [12](12-scienza-fenomeni.md), [13](13-matematica.md), [14](14-meteorologia.md), [15](15-geointelligence.md) e [16](16-incertezza.md) approfondiscono i fondamenti fisici, matematici e osservativi. I capitoli [17](17-ai-memoria.md), [18](18-atlante-eventi.md), [19](19-architettura-agentica.md) e [20](20-comuni.md) collegano gli sfidanti alle evidenze e all'uso responsabile. Il [laboratorio](21-laboratorio-didattico.md) presenta esempi ipotetici, separati dal motore operativo.

## Il laboratorio come infrastruttura della ricerca

Il [capitolo 23](23-laboratorio-ricerca-ai.md) approfondisce il ciclo sperimentale di limen-lab, la memoria scientifica, i contratti delle librerie, l'ottimizzazione vincolata e il test finale isolato, e racconta come il laboratorio decide, applica e torna indietro. Il programma #866 riusa limen-ml e limen-agents e non richiede addestramento di LLM. Le decisioni operative restano soggette ai gate, all'autorizzazione e alla supervisione di una persona, dal terminale o dall'MCP del laboratorio.
