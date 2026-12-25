# Cronoprogramma delle issue aperte (25/12/2026)

Obiettivo: nessuna issue aperta, con la nuova architettura: calcoli sul Mac e dati su CrucialHD, sito pubblico statico, UI installata per gli operatori, Claude collegato via MCP, nessuna chiave di modelli dentro Limen, nessuna GPU.

Una issue si chiude in tre modi: **fatta**; **misurata**, anche con esito NO-GO o INCONCLUSIVE quando i suoi criteri lo ammettono; **superata** dalla nuova architettura. Non si abbassa un criterio per chiuderla. Ogni chiusura richiede il sì dell'utente.

## Le 24 issue

| Issue | Cosa chiede | Proposta | Perché |
|---|---|---|---|
| #1047, #1049–#1052 | nodo GPU | **riscrivere** | un framework di agenti, con LLM dedicati su GPU, che usa lo stesso server MCP di Claude |
| #1048, #1053–#1058 | Nemotron come secondo parere sul laboratorio | **riscrivere** | l'analisi del pericolo reale contro quello previsto, con i bollettini ufficiali |
| #1072 | TerraMind Tiny sul Mac | **tenere** | primo candidato a compito dedicato (#1050) |
| #1071 | copertura GFM su 2–3 eventi | **fare**, solo metadati | nessuna GPU, nessun download massivo |
| #1070 | Limen sul Mac | **finire** | manca l'estensione all'Italia, e la prova finale delle voci |
| #1044 | canary GloFAS v5 | **finire** | la #1067 ha messo la protezione; mancano lettore del formato v5 e prova vera |
| #1060 | acquisire il suolo 2024 | **finire** | la #1065 ha l'importazione; manca il dato reale |
| #1062 | suolo e allagamenti | **misurare** | la #1064 ha il confronto; dipende da #1060 e dagli eventi |
| #1061 | suolo e frane | **misurare** | la #1063 ha il confronto; dipende da #1060 |
| #1059 | epica suolo | chiude con le tre sopra | |
| #1074 | audit delle stazioni Isarco | **fare** | sola lettura, poche richieste |
| #1075 | snapshot e prova offline | **fare** | dopo #1074 |
| #1073 | epica Open Data Hub | chiude con le due sopra | la pagina è online con la #1076 |
| #1066 | collaudo della prima versione | **riscrivere e fare per ultima** | va riferito a Mac più sito pubblico |

## L'AI nella nuova architettura (correzione dell'utente, 25/12/2026)

- **Limen** calcola i punteggi e offre i dati e i comandi dal server MCP. Dentro non ha modelli né chiavi.
- **Claude** si collega al server MCP con la skill `limen-refresh`: aggiorna i dati, scrive i testi, prepara la pubblicazione.
- **Skill programmate**: `limen-refresh` (una volta al giorno, alle 10:00) aggiorna prima i dati reali dell'installazione, poi i dati statici del sito; `limen-fact-check` (ogni mattina) verifica gli eventi, li confronta con previsione e bollettino e registra ogni esito, anche i mancati. Se il calcolo fallisce il sito non si ripubblica.
- **Gli agenti dedicati** sono un secondo client dello **stesso** server MCP: un framework di agenti con LLM propri, su GPU, per compiti specifici. Spenti, Limen funziona come prima.
- Per tutti vale la stessa regola: leggono e propongono, non cambiano un punteggio, una classe o un'allerta. Gli strumenti che scrivono chiedono il token.

### GPU: #1047, #1049–#1052

| Issue | Nuovo contenuto |
|---|---|
| #1049 | ADR: quale framework, dove gira, come si collega al server MCP, quali strumenti può usare ogni agente, cosa succede se è spento |
| #1050 | elenco dei compiti dedicati e misura: qualità contro Claude e contro il testo deterministico sugli stessi casi |
| #1051 | GPU e modelli scelti sui compiti che superano la misura |
| #1052 | avvio e spegnimento, salute, prova con la GPU spenta |

Prima prova sul Mac con un solo compito e un modello piccolo, poi l'hardware. Il framework non si dà per scelto: si decide nell'ADR.

### Reale, previsto, bollettino: #1048, #1053–#1058

Il bollettino della Protezione Civile è a sua volta una previsione, non la realtà. Il confronto ha quindi tre colonne: **cosa è successo**, **cosa prevedeva Limen**, **cosa prevedeva il bollettino**.

| Issue | Nuovo contenuto |
|---|---|
| #1053 | contare i casi: giorni e zone con bollettino, eventi datati, previsioni di Limen fatte prima |
| #1054 | confronto deterministico: colti, mancati e falsi allarmi di Limen e del bollettino, sugli stessi giorni e zone, con il tasso di base |
| #1058 | gli strumenti MCP di sola lettura che danno i casi agli agenti |
| #1055 | un modello di decisione classifica i disaccordi (dato mancante, soglia, luogo, evento non registrato), in ombra, contro etichette verificate a mano |
| #1056 | cosa fare del risultato: solo proposte, che passano dai controlli già esistenti |
| #1057 | più eventi reali: raccolta dalla cronaca con prefiltro, recall ≥ 0,99 come già scritto |

Cosa c'è già: l'import dell'ultimo bollettino (`dpc_allerte`, 374 righe), un primo confronto (#629: 9 giorni, 1.683 zone-giorno), 15.055 frane in `landslide_events`. Nell'archivio pubblico della Protezione Civile ci sono bollettini JSON dal 1/1/2020 (elenco letto il 25/12/2026).

Limiti da scrivere nelle issue:

- Il bollettino copre frane e alluvioni, **non gli incendi**.
- Il bollettino è per zona di allerta, Limen per cella e per comune: si confronta alla scala della zona.
- «Nessun evento registrato» non vuol dire «non è successo niente».
- Un ricalcolo sul passato con il meteo osservato non è una previsione. Si usano le previsioni meteo d'archivio, oppure il risultato si presenta a parte.

## Ondate

**Ondata 1 · Base.** Italia intera (#1070), sito pubblico, storia dei fiumi. Intanto si contano i casi (#1053), in sola lettura.
Chiude #1070, #1053.

**Ondata 2 · MCP e ciclo.** Fase 2: `limen cycle`, strumenti MCP, skill `limen-refresh`, backup. Insieme: strumenti per i casi (#1058), ADR degli agenti (#1049), audit #1074 e #1071.
Chiude #1049, #1058, #1071, #1074.

**Ondata 3 · Misure, una alla volta sul Mac.** Prima il confronto a tre (#1054), perché dice dove Limen sbaglia. Poi #1075, #1044, #1060, #1062, #1061.
Chiude #1054, #1075, #1073, #1044, #1060, #1061, #1062, #1059.

**Ondata 4 · Agenti dedicati.** Prova sul Mac: compiti e misura (#1050), TerraMind (#1072), raccolta eventi (#1057), classificazione dei disaccordi (#1055, #1056). Poi, se una misura la giustifica, la GPU (#1051, #1052).
Chiude #1050, #1072, #1057, #1055, #1056, #1048, #1051, #1052, #1047.

**Ondata 5 · Collaudo.** Sette giorni di aggiornamenti senza interventi, pulizia e ADR della fase 3, UI installata snella, collaudo.
Chiude #1066.

La fase 4 (precisione) non ha issue: parte dai risultati di #1054.

## Cosa può fermare il programma

- **Eventi verificati: 0.** Ripartendo da zero si è perso il catalogo raccolto dalla cronaca (`verifiche_eventi`); restano 15.055 frane datate in `landslide_events`. Il confronto sugli allagamenti (#1062) ha bisogno di episodi: si riscaricano i perimetri Copernicus EMS, ma il minimo di 30 episodi urbani può non esserci. Allora l'esito è INCONCLUSIVE.
- **Suolo 2024.** L'EEA rispondeva 403 all'ultima prova e il catalogo dava la validazione in corso (#1065). Senza dato, #1060 ammette INCONCLUSIVE motivato, e #1061 e #1062 lo ereditano.
- **GloFAS v5.** Serve una nuova versione della libreria `glofas-ewds`: la pubblicazione su PyPI la conferma l'utente. La coda di Copernicus può durare ore.
- **GPU.** L'acquisto o il noleggio lo decide l'utente, dopo la misura di #1050.
- **Un esito INCONCLUSIVE chiude la issue ma non risponde alla domanda.** Va scritto nel commento di chiusura, con cosa servirebbe per riprovare.

## Sì che servono all'utente

1. ~~Riscrivere il testo delle 12 issue su GPU e decisione.~~ Fatto il 25/12/2026.
2. ~~Estendere i dati all'Italia intera.~~ Sì dato il 25/12/2026, caricamento in corso.
3. Riscrivere la #1066.
4. Pubblicare `glofas-ewds`, quando sarà pronta.
5. Mettere online il sito pubblico.
