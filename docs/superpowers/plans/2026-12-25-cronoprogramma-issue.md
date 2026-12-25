# Cronoprogramma delle issue aperte (25/12/2026)

Obiettivo: nessuna issue aperta, con la nuova architettura: calcoli sul Mac e dati su CrucialHD, sito pubblico statico, UI installata per gli operatori, Claude collegato via MCP, nessuna chiave di modelli dentro Limen, nessuna GPU.

Una issue si chiude in tre modi: **fatta**; **misurata**, anche con esito NO-GO o INCONCLUSIVE quando i suoi criteri lo ammettono; **superata** dalla nuova architettura. Non si abbassa un criterio per chiuderla. Ogni chiusura richiede il sì dell'utente.

## Le 24 issue

| Issue | Cosa chiede | Proposta | Perché |
|---|---|---|---|
| #1047, #1049, #1050, #1051, #1052 | nodo GPU | **superata** | nessuna GPU nella nuova architettura; la stessa epica dice di chiudersi se nessun carico la giustifica |
| #1048, #1054, #1055, #1056, #1057, #1058 | Nemotron come secondo parere del decisore | **superata** | il decisore vive in `lab-agents`, che in questa configurazione è spento |
| #1053 | contare gli esiti del decisore | **misurata** | `lab_ai_decisions` ha 0 righe sul database nuovo: non c'è storia da confrontare, e l'epica prevede di fermarsi qui |
| #1072 | TerraMind Tiny sul Mac | **superata** | serviva a decidere sulla GPU (#1050) |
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

## Ondate

**Ondata 1 · Base.** PR #1081; chiusura delle superate; estensione all'Italia (#1070): preparazione circa 11 ore di macchina, storia FWI circa 50 minuti, database circa 39 GB, 331 GB liberi. In parallelo: sito pubblico (piano `2026-12-25-demo-wiki.md`) e storia dei fiumi da Copernicus.
Chiude #1070.

**Ondata 2 · Audit, in parallelo.** #1074, #1071 e la prova di accesso di #1060: letture piccole e indipendenti, un agente ciascuna. In parallelo la fase 2: `limen cycle`, strumenti MCP, skill `limen-refresh`, backup notturno.
Chiude #1071, #1074.

**Ondata 3 · Misure, una alla volta sul Mac.** #1075, poi #1044, poi #1060, #1062, #1061. Non insieme al ciclo operativo.
Chiude #1075, #1073, #1044, #1060, #1061, #1062, #1059.

**Ondata 4 · Collaudo.** Sito pubblico online, sette giorni di aggiornamenti senza interventi (criterio della fase 2, lo conferma l'utente), pulizia e ADR della fase 3, UI installata snella, poi il collaudo #1066.
Chiude #1066.

La fase 4 (precisione) non ha issue aperte: si pianifica dopo.

## Cosa può fermare il programma

- **Eventi verificati: 0.** Ripartendo da zero si è perso il catalogo raccolto dalla cronaca (`verifiche_eventi`); restano 15.055 frane datate in `landslide_events`. Il confronto sugli allagamenti (#1062) ha bisogno di episodi: si riscaricano i perimetri Copernicus EMS, ma il minimo di 30 episodi urbani può non esserci. Allora l'esito è INCONCLUSIVE.
- **Suolo 2024.** L'EEA rispondeva 403 all'ultima prova e il catalogo dava la validazione in corso (#1065). Senza dato, #1060 ammette INCONCLUSIVE motivato, e #1061 e #1062 lo ereditano.
- **GloFAS v5.** Serve una nuova versione della libreria `glofas-ewds`: la pubblicazione su PyPI la conferma l'utente. La coda di Copernicus può durare ore.
- **Un esito INCONCLUSIVE chiude la issue ma non risponde alla domanda.** Va scritto nel commento di chiusura, con cosa servirebbe per riprovare.

## Sì che servono all'utente

1. Chiudere le 13 issue superate o già misurate.
2. Estendere i dati all'Italia intera.
3. Riscrivere la #1066.
4. Pubblicare `glofas-ewds`, quando sarà pronta.
5. Mettere online il sito pubblico.
