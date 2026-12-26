# Il collaudo della prima versione di Limen

**Stato: piano da approvare. Nessuna prova è ancora partita.**

Il collaudo risponde a una domanda: **una persona può installare Limen, usarlo dalla mappa e da
Claude, e fidarsi di quello che legge?** Alla fine c'è un esito, GO o NO-GO, con le prove. Segue la
lista della issue [#1066](https://github.com/agent-engineering-studio/limen/issues/1066).

Un GO dice che il programma funziona e che dice la verità sui propri dati. **Non** dice quanto spesso
Limen indovina, e non lo rende un sistema di allerta ufficiale: per quello valgono i bollettini della
Protezione Civile.

## Che cosa si prova

I criteri sono fissati qui, prima di cominciare, e non cambiano dopo aver visto i risultati.

| # | Prova | Si supera se |
|---|---|---|
| 1 | **Installazione pulita** di Puglia e Basilicata, seguendo solo la guida e senza chiavi | la mappa mostra punteggi veri; ogni passo fatto a mano è scritto nella guida |
| 2 | **Dati**: fonte, data e copertura di ognuno | ogni dato mancante o vecchio è dichiarato; nessuno diventa «nessun pericolo» |
| 3 | **Mappa** nel browser: tre pericoli, adesso e fra 24, 48 e 72 ore, comune, cella, fonti, bollettino, PDF; computer e telefono, italiano e inglese | nessuna pagina bianca, nessun errore di Limen nella console, nessun problema critico di accessibilità |
| 4 | **Calcolo**: una cella per pericolo ricalcolata dai fattori salvati | lo stesso punteggio, entro 0,001 |
| 5 | **Claude**: dieci domande vere al server MCP di Limen | ogni numero coincide con il database; gli strumenti che scrivono rifiutano senza token |
| 6 | **Guasti**: una fonte che non risponde, il servizio meteo spento, il disco scollegato (simulato) | Limen continua o si ferma dicendolo; mai un falso «tutto calmo» |
| 7 | **Ripristino** dell'ultimo backup nella copia di prova | tornano tutte le righe scritte nel backup, e la mappa si apre |
| 8 | **Carico**: durata del giro orario, memoria, disco, tempi di risposta | il giro nazionale finisce entro l'ora; le letture principali rispondono entro 3 secondi |
| 9 | **Sicurezza**: porte, segreti in codice e log, librerie con difetti noti | porte solo su questo computer; nessun segreto; nessun difetto grave che si possa correggere |
| 10 | **Codice**: tutti i test, anche quelli lenti | tutto verde sul commit candidato |
| 11 | **Misure già fatte**, buone e cattive | pubblicate con numero di casi e limiti; dove i casi sono pochi c'è scritto |

**GO** solo con tutte le prove superate. **NO-GO** se resta un difetto che blocca. Una prova che non si
è potuta fare è **INCONCLUSIVE** e non vale come superata.

## Come si svolge

1. **Interfaccia e Claude sul Mac.** Oggi `scripts/mac.sh avvia` accende i calcoli ma non la mappa né il
   server per Claude. Si aggiungono, così si aprono con un comando solo: la mappa su
   `http://localhost:5173`, Claude su `http://127.0.0.1:8766/mcp`.
2. **Prove sull'installazione in uso** (2–6, 8): sola lettura. I guasti si simulano nei test o nella
   copia di prova, mai sui dati veri.
3. **Installazione pulita** (1), poi **ripristino** (7), in una copia separata.
4. **Sicurezza e codice** (9, 10), sul commit candidato.
5. **Correzioni.** Un difetto trovato si corregge con un test che lo riproduce, e la prova si ripete.
6. **Documenti.** Istruzioni d'uso nei README, provate passo per passo; schermate nuove; guida per Claude
   aggiornata; i risultati in questa pagina.
7. **Condivisione.** Testi e immagini per i social e note della versione, da rileggere.

### La copia di prova

- Sta in `/Volumes/CrucialHD/limen-collaudo`, con una macchina virtuale sua: codice, database e dati
  separati da quelli in uso.
- Usa le stesse porte di Limen. Perciò **Limen in uso resta spento** durante i passi 1 e 7: una prova non
  può scrivere per sbaglio nel database vero. Prima si fa un backup; dopo si riaccende e si recuperano i
  calcoli saltati.
- Non si comincia fra le 2 e le 6 (lavori notturni) né fra le 9:45 e le 11:30 (sito e fact-check).
- Il meteo viene solo dal servizio locale. Se una prova chiama l'API pubblica di Open-Meteo, si ferma.

**Durata stimata: 2–4 ore**, quasi tutte di scaricamento e calcolo. Il Mac deve restare acceso, sveglio e
con CrucialHD collegato.

## Che cosa autorizza il sì

Con un solo sì il collaudo arriva in fondo senza altre domande. Il sì comprende, **solo per questo
collaudo**:

- unire in `main` questa PR e quelle di correzioni e documenti, ognuna con test, revisione e controlli
  verdi;
- ricostruire, spegnere e riaccendere i container di Limen;
- creare la copia di prova e, alla fine, cancellare **solo** `/Volumes/CrucialHD/limen-collaudo` e la sua
  macchina virtuale;
- collegare il server di Limen a Claude Code e a Claude Desktop su questo Mac, salvando prima la
  configurazione;
- accendere su GitHub gli avvisi per librerie vulnerabili e segreti pubblicati, oggi spenti;
- scrivere il rapporto nella issue #1066.

## Quando ci si ferma a chiedere

- CrucialHD non è collegato, o ha meno di 60 GB liberi.
- C'è il rischio di perdere dati, o serve cancellare qualcosa di diverso dalla copia di prova.
- Un difetto chiede di cambiare una soglia, un parametro, una formula o la struttura del database.
- Due tentativi di correzione non bastano.
- Serve una chiave, un account o una spesa.

Un test o un criterio non si abbassa mai per farlo passare.

## Che cosa resta fuori

- **La decisione finale**, la chiusura della #1066, la versione su GitHub e i messaggi sui social: li decide
  e li pubblica il curatore.
- **L'interfaccia ridotta per gli operatori** e **le immagini satellitari su richiesta**: vengono dopo. Il
  collaudo usa l'interfaccia di oggi.
- **I comandi di Claude che scrivono**: restano spenti, perché chiedono un token. Claude legge.
- **Notifiche**: spente per tutto il collaudo.
- **Le altre issue aperte**: sono ricerca o aspettano dati e date. La #1066 dice che non bloccano questa
  versione.

## Risultati

Si compilano durante il collaudo.

| # | Prova | Esito | Evidenza |
|---|---|---|---|
| 1–11 | — | non ancora eseguita | — |
