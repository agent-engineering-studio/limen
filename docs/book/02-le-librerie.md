# 2. I mattoni: le librerie e perché ci sono

!!! abstract "In breve"
    - Una **libreria** è un pezzo di programma riutilizzabile che fa una cosa
      sola, come un attrezzo in una cassetta. Limen ne usa di due tipi:
      **undici nate dentro Limen** e poi messe a disposizione di tutti, e
      molti **strumenti liberi** costruiti da altri (l'archivio dei dati, la
      mappa, l'apprendimento automatico).
    - Le undici librerie fanno il lavoro più ingrato: **parlare con le fonti
      dei dati**. Formati poco documentati, servizi che rispondono «zero»
      invece di dire che c'è un errore, un'acciaieria che dal satellite sembra
      un incendio.
    - Sono separate da Limen perché servono anche ad altri (enti, ricercatori,
      altri progetti), con una licenza che permette di usarle liberamente.
    - Limen ne usa solo le parti che fanno i conti. Come comportarsi quando
      una fonte non risponde lo decide Limen, in un posto solo.
    - Ogni strumento esterno è lì per un motivo scritto; spesso il motivo è
      anche *perché non un'alternativa più nota*.

## Perché partire dai mattoni

Un sistema come Limen fa tre cose: **raccoglie** dati da decine di fonti, li
**trasforma** in un punteggio per ogni cella e li **mostra** su una mappa.
Delle tre, la prima è la più fragile. Un servizio cambia formato, il numero
di richieste permesse finisce, un file da più di un gigabyte si interrompe a
metà. E un errore qui non si vede: se la fonte della pioggia risponde vuoto,
il calcolo legge «zero pioggia» e la mappa sembra tranquilla. Il capitolo 1
racconta che è successo davvero, il 29 settembre 2026.

Per questo il lavoro di «parlare con le fonti» è stato chiuso in librerie
piccole, ognuna con un compito preciso e provata contro i dati veri. Ognuna
risolve un problema una volta sola, per Limen e per chiunque altro.

La figura mostra le undici librerie, la fonte che ciascuna legge e a quale
dei tre pericoli serve.

![Le undici librerie: quale fonte leggono, a quale pericolo servono](figure/cap02/librerie-fonti-pericoli.svg)

*Cerchio pieno: il dato cambia il colore della mappa. Cerchio vuoto: il dato
serve a controllare se Limen ha previsto bene. Rombo: il dato alimenta solo il
modello che impara, ancora in prova. Fonte: il codice di Limen, stato all'8
novembre 2026.*

Si notano due cose. La prima: l'alluvione e la frana dipendono da molte più
fonti dell'incendio, perché l'acqua e il terreno sono più complicati del
tempo secco. La seconda: quattro librerie su undici servono, in tutto o in
parte, a **controllare** Limen, non a calcolare. È una scelta: un sistema che
non si misura non è affidabile.

## Le librerie nate da Limen

Sono tutte pubblicate nell'archivio pubblico dei programmi in linguaggio
Python e sulla piattaforma GitHub, con una licenza aperta (Apache-2.0) che
permette a chiunque di usarle, anche in prodotti commerciali, citando la
fonte. Limen tiene ferma la versione di ognuna: un cambiamento importante in
una libreria arriva in Limen solo per scelta, non da solo.

### fwi-chain: l'indice meteo degli incendi

*Documentazione: [agentengineering.it/fwi-chain](https://agentengineering.it/fwi-chain/) · codice su [GitHub](https://github.com/agent-engineering-studio/fwi-chain).*

**Il problema.** Il servizio forestale canadese ha costruito negli anni
Ottanta un indice che dice quanto il tempo favorisce un incendio: il *Fire
Weather Index* (FWI). Oggi è lo standard internazionale, usato anche dal
servizio europeo per gli incendi. Non è un numero del giorno: è una
**catena**. Quanto è secco il sottobosco oggi dipende da quanto lo era ieri,
e ieri dall'altro ieri, come un conto corrente dove ogni giorno di sole è un
prelievo e ogni pioggia un versamento.

**Cosa fa.** Calcola la catena con le formule pubblicate (Van Wagner, 1987),
senza bisogno di collegarsi a niente: numeri in ingresso, numeri in uscita. È
verificata sul giorno di esempio pubblicato fino alla nona cifra decimale.

**Come la usa Limen.** Tiene una catena per ogni punto della griglia del
meteo, circa uno ogni nove chilometri, e la aggiorna ogni giorno. Le costanti
delle formule stanno nella libreria perché sono uno standard pubblicato, non
una scelta di Limen.

### effis-client: le aree bruciate in Europa

*Documentazione: [agentengineering.it/effis-client](https://agentengineering.it/effis-client/) · codice su [GitHub](https://github.com/agent-engineering-studio/effis-client).*

**Il problema.** Per sapere se Limen prevede bene gli incendi servono gli
incendi veri. Il sistema europeo d'informazione sugli incendi boschivi
(EFFIS) disegna dal satellite il contorno di ogni area bruciata e lo
pubblica. Ma il servizio ha molte sorprese: un indirizzo sbagliato non dà
errore ma resta appeso, un filtro viene ignorato in silenzio, due filtri
insieme chiudono la comunicazione.

**Cosa fa.** Chiede i contorni delle aree bruciate e le mappe ufficiali
dell'indice meteo degli incendi, nel modo che il servizio accetta davvero.

**Come la usa Limen.** I contorni sono la «verità» con cui si misura il
punteggio dell'incendio e con cui si sono ricalibrati i pesi della
vegetazione (capitolo 5). Le mappe ufficiali servono a confrontare l'indice
calcolato da Limen con quello europeo.

**Una lezione.** Per un anno il progetto ha creduto che EFFIS richiedesse un
accreditamento, e l'archivio degli incendi è rimasto vuoto. Il problema era
nel modo in cui Limen faceva la domanda, non nelle credenziali. Da qui una
regola: un servizio che risponde zero è un'ipotesi da verificare, non una
conclusione.

### rainfall-thresholds: la pioggia che fa franare

*Documentazione: [agentengineering.it/rainfall-thresholds](https://agentengineering.it/rainfall-thresholds/) · codice su [GitHub](https://github.com/agent-engineering-studio/rainfall-thresholds).*

**Il problema.** Una frana superficiale parte quando piove abbastanza forte
per abbastanza tempo. Un temporale di un'ora e una pioggia di tre giorni
fanno danni diversi. Nel 1980 il geografo Nel Caine ha disegnato la curva che
separa le piogge innocue da quelle che fanno franare (la **soglia
intensità-durata**). In Italia l'Istituto di ricerca per la protezione
idrogeologica del CNR (CNR-IRPI) l'ha ricalcolata sulle frane italiane.

**Cosa fa.** Riconosce gli episodi di pioggia in una serie di misure ora per
ora e dice se hanno superato la soglia, o la ricalcola sui dati.

**Come la usa Limen.** Nel termine «pioggia» del punteggio della frana, con
soglie diverse per Nord, Centro e Sud.

### ispra-idrogeo: frane censite e aree allagabili

*Documentazione: [agentengineering.it/ispra-idrogeo](https://agentengineering.it/ispra-idrogeo/) · codice su [GitHub](https://github.com/agent-engineering-studio/ispra-idrogeo).*

**Il problema.** ISPRA pubblica sulla piattaforma IdroGEO quello che l'Italia
sa di frane e alluvioni: l'archivio delle 721.365 frane censite, le mappe
nazionali delle aree a pericolo tratte dai piani di bacino delle Regioni e
gli indicatori di rischio per Comune. Sono file grandi (fino a 1,2 gigabyte)
pieni di codici da decifrare.

**Cosa fa.** Scarica i file e li riscarica solo se sono cambiati, interroga il
servizio di ISPRA e traduce in parole i codici: per esempio, l'elenco
«15, 22, 25» sotto «strumenti» diventa «inclinometro, misure topografiche,
radar dal satellite».

**Come la usa Limen.** Per scaricare, quando si installa Limen, le frane
censite e le aree a pericolo di ogni regione: sono la parte del punteggio che
dice quanto *il posto* è fragile.

### copernicus-ems: dove è arrivata davvero l'acqua

*Documentazione: [agentengineering.it/copernicus-ems](https://agentengineering.it/copernicus-ems/) · codice su [GitHub](https://github.com/agent-engineering-studio/copernicus-ems).*

**Il problema.** Per misurare il punteggio dell'alluvione servono le aree
allagate vere. Il servizio europeo di mappatura delle emergenze (Copernicus
EMS) le disegna da immagini satellitari poche ore dopo un disastro: per
esempio l'Emilia-Romagna nel maggio 2023.

**Cosa fa.** Elenca gli interventi e scarica, per ciascuno, **dove c'era
l'acqua** e **dove il satellite ha guardato davvero**.

**Come la usa Limen.** Costruisce la verità per le alluvioni: 14 interventi
italiani e quasi 16.000 aree allagate in 9 regioni. Il secondo dato conta
quanto il primo. Dove il satellite ha guardato e non c'è acqua, la cella era
*asciutta*. Dove non ha guardato, un'allerta di Limen non è sbagliata: è
**non controllabile**. Senza questa distinzione il Piemonte risultava con il
100 % di falsi allarmi, solo perché in quell'intervento il satellite aveva
guardato appena 0,3 chilometri quadrati, una quarantina di campi da
calcio[^piemonte].

### egms-client: il terreno che si muove

*Documentazione: [agentengineering.it/egms-client](https://agentengineering.it/egms-client/) · codice su [GitHub](https://github.com/agent-engineering-studio/egms-client).*

**Il problema.** I satelliti radar europei misurano di quanti millimetri
all'anno si muove il suolo, punto per punto. Il servizio europeo di
monitoraggio dei movimenti del terreno (EGMS) pubblica questo archivio, ma
dietro un accesso con una chiave e in formati diversi.

**Cosa fa.** Gestisce l'accesso, la ricerca e lo scaricamento delle mappe e
delle serie storiche.

**Come la usa Limen.** Scarica per tutta Italia le mappe del movimento
verticale e orizzontale, circa 420 megabyte la prima volta, e per ogni cella
tiene i punti che si muovono di più. Oggi questo dato alimenta solo il modello
che impara, non la mappa.

### firms-client: i fuochi visti dallo spazio

*Documentazione: [agentengineering.it/firms-client](https://agentengineering.it/firms-client/) · codice su [GitHub](https://github.com/agent-engineering-studio/firms-client).*

**Il problema.** La NASA pubblica con il servizio FIRMS ogni fuoco acceso
visto dai satelliti dal 2000. Ma un punto caldo non è sempre un incendio: può
essere un'acciaieria, un vulcano, la fiamma di una raffineria.

**Cosa fa.** Scarica gli archivi annuali e le rilevazioni quasi in tempo reale,
e **distingue un incendio di vegetazione da una fonte di calore fissa**.

**Come la usa Limen.** In due modi. Lo **storico**: quasi 392.000 rilevazioni
italiane diventano, per ogni cella, quanto spesso brucia; servono al modello
che impara e a capire se un versante è già bruciato, perché un versante senza
più vegetazione frana più facilmente. Senza il filtro, il luogo «più
bruciato» d'Italia era l'acciaieria di Taranto. Il **tempo reale**: quando in
una regione compaiono nuovi fuochi, Limen la ricalcola subito invece di
aspettare l'ora successiva.

**Quanto fidarsi.** Dalla versione 0.6 la libreria dice anche quando un
silenzio non vuol dire niente. Sui 10.290 incendi che EFFIS ha mappato in
Italia, FIRMS ne ha visto uno su cinque sotto i 30 ettari, e quasi nove su
dieci fra 300 e 1.000 (2022-2025). In più, certi giorni un satellite non
manda proprio niente: il VIIRS S-NPP tace dal 27 luglio al 10 agosto 2022, in
piena stagione degli incendi. In quei casi la risposta giusta è «non
misurato», non «nessun fuoco». Per dire invece se un punto caldo è un
incendio di vegetazione, la libreria guarda la maschera delle fonti fisse e
la copertura del suolo intorno: per questo l'installazione scarica la carta
ESA WorldCover dell'Italia (circa 1,3 GB, una volta sola).

**Che terra brucia.** Dalla versione 0.7 la libreria conta il fuoco per
cella su una griglia qualunque, compresa quella da 1 km di Limen, che Limen
le passa. Per ogni cella dice anche quanto coltivo c'era sotto i suoi incendi. Sugli
incendi EFFIS su terra agricola la quota esce fra 0,6 e 0,9, sui boschivi
praticamente zero. Limen la scrive per ogni cella (`crop_burning_share`; vuota
dove non è mai bruciato, perché lì non c'è terra *sotto un fuoco* da
descrivere) per rispondere a una domanda aperta: al Nord, dove l'indice di
pericolo meteo a «moderato» prende in Lombardia un incendio su cinque, i roghi
agricoli sono il segnale che manca? La misura (`limen measure-crop-burning`) dice
di no. La quota si ricalcola con i soli fuochi fino al 2023 e si confronta con
le aree che EFFIS dà bruciate nel 2024-2026, sulle otto regioni del Nord. Delle
470 celle bruciate, solo 135 avevano già avuto un fuoco, cioè una quota: le
altre tre su quattro nessun dato sui fuochi passati le può vedere. E fra le
celle già bruciate ribruciano i boschi, non i campi: la quota mediana è 0,011
dove l'incendio torna, 0,092 dove non torna (AUC 0,39, sotto il caso). Quante
volte una cella è già bruciata, invece, conta (AUC 0,73). Per questo la quota
resta nel database e nessun motore la legge. Il limite: EFFIS mappa gli
incendi da circa 30 ettari, e dei piccoli abbruciamenti la misura non dice
niente.

Dove si perde il Nord, allora? Il backtest ora dice, per ogni cella bruciata
senza allerta, perché. Sulle otto regioni, fra il 2024 e il 2026, a
«moderato» Limen prende 323 celle bruciate su 815. Delle 492 mancate, 303 lo
sono per il meteo: nelle 72 ore prima l'FWI non ha superato 11,5 (mediana
4,7), e due su tre sono boschi. Nessun peso del terreno le recupera; serve
un segnale che l'FWI del modello non ha. Le altre 177 lo sono per il terreno:
il meteo bastava (FWI mediano 18,8), ma il combustibile ha tenuto il
punteggio sotto la soglia. Qui stanno i campi: i boschi bruciati li prende
uno su due, le celle agricole una su quattro, e metà delle agricole mancate
cade proprio così. È il peso dei coltivi nella tabella del combustibile, non
la storia dei roghi; cambiarlo accende tutta la pianura, e va misurato prima.

L'abbiamo misurato in un altro modo, con il «tetto per nodo»: l'FWI pieno di
ogni nodo preso dalla sua climatologia 2014-2023 invece che 50 ovunque, così
al Nord bastano valori più bassi. Le celle bruciate prese salgono da 323 a
440 su 815. Ma le allerte su celle che poi non bruciano quasi raddoppiano, e
la discriminazione spaziale scende in sei regioni su otto (in Lombardia da 6,7
a 4,4 volte il carico). Il tetto compra incendi accendendo più territorio:
resta spento. Il Nord non si recupera abbassando la soglia; serve un segnale
che oggi l'FWI non porta.

**Risposte che un'AI non può gonfiare.** Dalla versione 0.8 la libreria
risponde anche come *dati*: quanti fuochi in un riquadro e in quali giorni,
quanto fidarsi di un punto, i fatti di un incendio per un bollettino, quanto
spesso FIRMS vede un incendio di una certa grandezza. Ogni numero viaggia con
il periodo, il satellite, le sorgenti, la licenza e le note, e ciò che non è
stato letto esce «non misurato», mai zero. Un modello linguistico riceve
questi dati e scrive il testo; poi `check_text` elenca i numeri del testo,
in italiano o in inglese, che nei dati non ci sono. Su nove domande di prova
il controllo trova da solo 13 errori su 21: gli altri sono numeri veri detti
della cosa sbagliata (318 «incendi» quando 318 sono le rilevazioni), e quelli
vanno riletti. È la stessa regola di Limen, il modello riformula e non conta,
portata dentro la libreria.

**Una pagina per il Comune.** Dalla versione 0.9 la libreria si installa
anche da sola, con Docker: una pagina in italiano e in inglese, con il kit
grafico della Pubblica Amministrazione, che un Comune può mettere nel proprio
sito. Mostra gli incendi più grandi di ogni stagione nella sua area, la terra
sotto di essi e quanto fidarsi di una rilevazione in un punto; con la chiave
gratuita della NASA aggiunge gli ultimi sette giorni, senza li dice «non
misurati». Scrive sempre che non è un'allerta. Non è un'alternativa a Limen:
guarda solo il fuoco visto dal satellite, mentre il quadro dei pericoli, con
il meteo e il terreno, resta qui.

**I vulcani, e niente orologio.** Dalla versione 0.13 (3 dicembre 2026) la
libreria conosce i vulcani attivi: i 174 con un'eruzione dal 2012 nel
catalogo dello Smithsonian, in Italia l'Etna e lo Stromboli. Un punto caldo
entro 8 km dalla cima non conta come incendio, anche quando la NASA lo
chiama fuoco di vegetazione: per il satellite una colata di lava è un fuoco.
Il raggio è misurato sull'Etna, 2012-2025: entro 8 km solo un punto su tre
cade fra giugno e settembre (157 su 473); fra 10 e 15 km sono da tre su
quattro in su, la stagione degli incendi. La colata del 2025 arriva a 5,2 km
dalla cima. Sull'Italia del 2025 i fuochi del VIIRS S-NPP passano da 14.880 a
14.805. In Limen cambia una cosa sola. Un punto quasi in tempo reale vicino
all'Etna o allo Stromboli, che arriva senza tipo, ora è «vulcano»: non conta
più fra i fuochi che fanno ricalcolare subito una regione. Lo storico tiene
il tipo scritto dalla NASA, e nessun numero dei backtest cambia.

La stessa versione non legge più l'orologio: una funzione che vuol dire
«l'anno scorso» chiede la data a chi la chiama. Toglie la chiave della NASA
da ogni messaggio di errore e da ogni riga di log. E cambia il satellite
predefinito: il VIIRS S-NPP quasi in tempo reale non manda dati dal 2
novembre 2026, e la libreria usa il NOAA-20. Limen li chiede già tutti e tre
(S-NPP, NOAA-20, NOAA-21), quindi non perde niente. I numeri vengono dal
[registro delle modifiche](https://github.com/agent-engineering-studio/firms-client/blob/main/CHANGELOG.md)
della libreria.

### imageserver-export: le mappe europee del suolo

*Documentazione: [agentengineering.it/imageserver-export](https://agentengineering.it/imageserver-export/) · codice su [GitHub](https://github.com/agent-engineering-studio/imageserver-export).*

**Il problema.** L'Agenzia Europea dell'Ambiente pubblica le mappe del
territorio del programma Copernicus con un dettaglio di 10 metri: dove il
suolo è coperto di cemento e asfalto, dove ci sono alberi, prati, acqua. Ma
il servizio le consegna a tessere, e rimetterle insieme senza errori è facile
da sbagliare.

**Cosa fa.** Ricompone un'area qualunque in un'unica immagine, senza mai
confondere «nessun dato» con un valore vero, e la salva solo quando tutte le
tessere sono arrivate. Se lo scaricamento si interrompe, riparte da dove era
rimasto.

**Come la usa Limen.** Per la mappa del **suolo impermeabilizzato**: dove la
pioggia non può entrare nel terreno, scorre in superficie, e in città un
temporale allaga più facilmente.

### ingv-shakemap: quanto ha tremato il suolo

*Documentazione: [agentengineering.it/ingv-shakemap](https://agentengineering.it/ingv-shakemap/) · codice su [GitHub](https://github.com/agent-engineering-studio/ingv-shakemap).*

**Il problema.** Dopo un terremoto forte i versanti sono più fragili. L'INGV
pubblica per ogni terremoto una mappa di quanto ha tremato il suolo punto per
punto, chiamata ShakeMap.

**Cosa fa.** Elenca i terremoti e legge queste mappe, restituendo per ogni
punto quanto forte è stata la scossa.

**Come la usa Limen.** Per il termine «terremoto» del punteggio della frana,
e per studiare i mesi dopo il terremoto del Centro Italia del 2016.

### dpc-radar: il radar della Protezione civile

*Documentazione: [agentengineering.it/dpc-radar](https://agentengineering.it/dpc-radar/) · codice su [GitHub](https://github.com/agent-engineering-studio/dpc-radar).*

**Il problema.** Una previsione dice che cosa probabilmente cadrà su un'area
larga. Il radar dice che cosa sta cadendo, qui e adesso: la rete nazionale
della Protezione civile vede la pioggia su tutta Italia, con un dettaglio di
un chilometro, ogni cinque minuti. I dati sono aperti, ma usarli bene non è
immediato: il servizio non ha un manuale, tiene solo cinque mesi di immagini
e ogni tanto ne pubblica una rovinata.

**Cosa fa.** Quattro cose.

- **Legge la pioggia**: quanto forte piove adesso, e quanta ne è caduta
  nelle ultime 3, 6, 12 e 24 ore. Queste cumulate sono il «Merging»: il
  radar corretto con i pluviometri a terra.
- **Controlla le immagini.** L'11 ottobre 2026 un errore del prodotto
  mostrava 7.348 millimetri di pioggia in un giorno, più di quanto cade in
  cinque anni in molte città italiane. La libreria confronta ogni immagine
  con la precedente e scarta quelle impossibili.
- **Tiene un archivio**, perché quello che non si salva in tempo è perso, e
  ne ricava la pioggia **ora per ora**, che la Protezione civile non
  pubblica in forma corretta.
- **Legge i bollettini ufficiali di allerta** e dice quale colore vale in
  un punto, per oggi e per domani.

**Come la usa Limen.** In cinque punti: la pioggia già caduta nel punteggio
dell'alluvione (il caso di Melito, capitolo 1); la «sveglia» che fa
ricalcolare subito una regione sotto un temporale; il controllo delle
immagini guaste; la pioggia dei giorni passati per l'indice degli incendi;
i bollettini ufficiali mostrati accanto ai punteggi. Il [capitolo 3](03-i-dati.md)
racconta il dato, l'[appendice E](appendice-e-radar.md) racconta il radar:
come misura, perché sbaglia e quanto fidarsi.

**Per provarla.** La libreria ha cinque quaderni che si aprono nel browser,
senza installare niente, e quattro piccoli programmi d'esempio, fra cui un
cruscotto della pioggia per qualunque Comune. Chi fa una mappa del temporale
sul proprio paese può raccontarla nelle
[discussioni](https://github.com/orgs/agent-engineering-studio/discussions)
dell'organizzazione.

### glofas-ewds: la portata dei fiumi

*Documentazione: [agentengineering.it/glofas-ewds](https://agentengineering.it/glofas-ewds/) · codice su [GitHub](https://github.com/agent-engineering-studio/glofas-ewds).*

**Il problema.** Il sistema europeo GloFAS prevede quanta acqua porteranno i
fiumi di tutto il mondo. I suoi dati stanno nell'archivio delle allerte del
programma Copernicus, in file tecnici; chi li serve in forma più comoda li
attribuisce al punto **accanto**, un passo più a est di quello giusto. Su un
fiume come il Toce, sbagliare punto vuol dire sbagliare la portata di dieci
volte.

**Cosa fa.** Scarica la previsione e lo storico di GloFAS, e l'indice meteo
degli incendi calcolato da Copernicus, e legge il valore nel punto giusto.

**Come la usa Limen.** Per il ramo «fiume» del punteggio dell'alluvione: la
portata prevista di ogni punto divisa per la sua **piena ordinaria**, cioè
quanto quel fiume porta in un giorno di piena normale. Così un torrente e il
Po diventano confrontabili.

!!! info "Gli assistenti di intelligenza artificiale"
    Due librerie (quella di ISPRA e quella delle mappe europee del suolo)
    includono un collegamento per gli assistenti di intelligenza artificiale,
    con uno standard aperto chiamato MCP (*Model Context Protocol*). Si può
    chiedere a un assistente «quante persone vivono in aree a pericolo di
    frana elevato a Sarno?», e il numero lo legge la libreria dai dati di
    ISPRA, non lo inventa il modello. È la stessa regola dei riassunti di
    Limen: il modello di linguaggio scrive, ma i numeri vengono da un calcolo.

??? note "Per chi sviluppa"
    - Versioni fissate con `~=` e gruppi opzionali in
      [`pyproject.toml`](https://github.com/agent-engineering-studio/limen/blob/main/pyproject.toml);
      l'elenco con licenze e link è nell'[appendice C](appendice-c-librerie.md).
    - Dove sono usate:
        - `fwi-chain`: `cli/fwi_backfill.py`, `cli/backtest_wildfire.py`, `ml/fire_features.py`;
        - `effis-client`: `integrations/effis/`;
        - `rainfall-thresholds`: `core/scoring/caine.py`;
        - `ispra-idrogeo`: `integrations/idrogeo/`, `integrations/geoserver_source/dati_base.py`, `api/jobs/dati_download.py`;
        - `copernicus-ems`: `integrations/copernicus_ems/`, `cli/backtest_flood.py`;
        - `egms-client`: `integrations/egms/` (`limen sync-egms`);
        - `firms-client`: `integrations/firms/`;
        - `imageserver-export`: `integrations/imperviousness/fetch.py`;
        - `ingv-shakemap`: `integrations/ingv/`;
        - `dpc-radar`: `integrations/dpc/`;
        - `glofas-ewds`: `integrations/copernicus/`.
    - La regola d'uso (riga *External HTTP* di `CLAUDE.md`): ogni chiamata
      esce da `limen.integrations._http` (un client `httpx` condiviso,
      4 tentativi con attesa crescente fino a 60 s, ripetizione solo su
      errori di rete, 5xx e 429). Una libreria riceve il client di Limen con
      `send=` oppure lavora con `retries=0` (`ispra-idrogeo`). Il **degrado
      neutro** (una lettura fallita restituisce un risultato vuoto e scrive
      `integration.degraded`) e tutte le costanti di calibrazione restano in
      Limen.
    - Lo spostamento di un passo a est di GloFAS via Open-Meteo:
      `cella_open_meteo` in `integrations/copernicus/`.

### Perché librerie separate

Tre ragioni, in ordine di importanza.

1. **Servono ad altri.** Un ricercatore che studia le soglie di pioggia, una
   Regione che vuole le aree bruciate, un'università che lavora sul radar:
   non devono installare Limen per avere il pezzo che serve a loro.
2. **Si provano meglio.** Una libreria piccola si controlla contro i dati
   veri, e quella prova vale per tutti quelli che la usano.
3. **Limen resta leggibile.** Il programma di Limen si occupa di rischio, non
   di come si interroga ciascun servizio.

C'è anche una regola su cosa **non** separare. Restano dentro Limen le parti
che cambiano ancora spesso, e quelle che hanno senso solo dentro Limen, come
il collegamento al servizio meteo e il caricamento dei dati del territorio
nelle celle.

### Due cose con lo stesso nome: la libreria limen-core e il servizio limen-core

Accanto alle librerie che parlano con le fonti ce ne sono tre che servono al
cuore di Limen: **limen-core** (i motori puri e le misure scientifiche),
**limen-ml** (l'apprendimento automatico) e **limen-agents** (i modelli
linguistici e i loro strumenti). Sono pacchetti a sé, pubblicati su PyPI, e
non sanno niente del database né degli orari.

Dall'8 dicembre 2026 Limen chiama `limen-core` anche uno dei suoi tre
**servizi**: il programma che raccoglie i dati, calcola, prepara le
previsioni e manda gli avvisi, senza AI. Gli altri due sono `limen-lab`, il
laboratorio con l'AI, e `limen`, la mappa. Il servizio usa la libreria, ma
non sono la stessa cosa: la **libreria** si installa ovunque e fa i conti; il
**servizio** è un container che gira sul server di Limen
([capitolo 7](07-come-gira.md)). Quando il libro scrive «la libreria
limen-core» parla del pacchetto; quando scrive «`limen-core`» da solo, del
servizio.

## Gli strumenti degli altri

Sotto le librerie di Limen ci sono progetti liberi molto più grandi,
costruiti e mantenuti da comunità in tutto il mondo. Limen li usa così come
sono. Eccoli per ruolo, raccontati a parole; i nomi precisi sono nei riquadri
richiusi.

**L'archivio.** Ogni numero di Limen vive in un **database**, un archivio
ordinato di tabelle: le celle, i punteggi, gli eventi, la storia. Limen usa
PostgreSQL, il più diffuso fra quelli liberi, con un'estensione (PostGIS) che
gli insegna la geografia: sa dire se un punto sta dentro un comune, quanto
dista un fiume, quanto è grande un'area. Le domande all'archivio sono scritte
a mano, in chiaro, perché chiunque possa leggerle e controllarle. E ogni
modifica alla struttura dell'archivio è un file numerato che, una volta
applicato, non si cambia più: così si può sempre ricostruire com'era.

**I calcoli.** Le mappe del territorio (pendenze, vegetazione, cemento)
arrivano come **immagini** in cui ogni pixel è un valore, oppure come
**forme** (il contorno di un comune, di un'area bruciata). Strumenti
specializzati le leggono, le tagliano sulle celle e fanno i conti. Una regola
vale ovunque: le posizioni si salvano in latitudine e longitudine, ma
distanze e aree si calcolano in un sistema di coordinate europeo dove un
metro vale un metro ovunque, dalla Valle d'Aosta a Lampedusa.

**Il servizio.** Un programma risponde alle domande della mappa; un altro,
separato, fa i calcoli di ogni ora, di ogni notte e dei tre giorni a venire;
un terzo, il laboratorio, misura e usa l'AI. Sono separati perché uno solo
non riuscirebbe a servire una mappa pubblica e a ricalcolare 312.000 celle
nello stesso momento, e perché un modello linguistico lento o spento non deve
mai fermare un avviso. Gli avvisi partono su canali diversi e indipendenti:
se uno non funziona, gli altri partono comunque.

**Il modello che impara.** Si installa solo dove serve. Usa strumenti che
costruiscono «alberi di decisione» (una catena di domande sì/no imparate
dagli esempi passati), che cercano da soli la regolazione migliore e che
spiegano, per ogni previsione, quanto ha pesato ogni dato, in modo che anche
il modello mostri il suo «perché» come la regola scritta. Il capitolo 6
racconta come lavorano insieme e perché la prova si fa su zone che il
modello non ha mai visto: le celle vicine si somigliano, e mescolarle fra
studio ed esame darebbe un voto troppo bello per essere vero.

**L'intelligenza artificiale che scrive.** Sta solo nel laboratorio. Un unico punto d'ingresso sceglie
quale modello di linguaggio usare, tiene il conto della spesa e passa a un
modello che gira in casa se quello esterno non risponde. Il tetto di spesa
per i modelli esterni è di 10 dollari al mese, controllato a ogni richiesta:
se il conto non si può leggere, la richiesta non parte.

**La mappa.** Gira nel browser, senza bisogno di un server dedicato perché è
pubblica e si limita a mostrare. Usa strumenti liberi che non chiedono chiavi
d'accesso a nessun fornitore. La scala dei colori è controllata da una prova
automatica: ogni coppia di classi deve restare distinguibile anche sopra la
mappa scura e per chi ha una delle tre forme più comuni di daltonismo.

**Il contorno.** Ogni pezzo gira in un suo «contenitore» (un pacchetto che
porta con sé tutto ciò che gli serve), così un solo server basta e
l'installazione si può rifare uguale su un altro. Accanto girano la copia del
servizio meteo, un archivio per i file grandi e le copie di sicurezza, e
facoltativamente i cruscotti per controllare che tutto funzioni.

??? note "Per chi sviluppa: le dipendenze, per ruolo"
    | Ruolo | Componenti | Note |
    |---|---|---|
    | Database | PostgreSQL 16, PostGIS, pg_tileserv, asyncpg; pgvector e pg_cron facoltativi | niente ORM; migrazioni SQL numerate e immutabili (SHA-256); `pg_cron` facoltativo, lo stesso lavoro gira con APScheduler |
    | Calcolo | rasterio (GDAL), shapely, geopandas, numpy, pandas, pydantic, pydantic-settings, PyYAML | EPSG:4326 in archivio, EPSG:3035 per distanze e aree |
    | Servizio | FastAPI, uvicorn, httpx, tenacity, APScheduler, structlog, OpenTelemetry, aiomqtt, aiosmtplib, cryptography, pmtiles | tre ruoli in processi separati: `limen-core` (`limen worker`, una replica), `limen-lab` (coda, agenti, sportello), `limen` (API in sola lettura) |
    | ML (gruppo `ml`, `dl`) | LightGBM, scikit-learn, Optuna, SHAP, MLflow, ONNX Runtime; PyTorch, ONNX | validazione a blocchi spaziali; promozione manuale |
    | LLM | LiteLLM (gateway), llama.cpp e llama-swap, SDK Anthropic (gruppo `agents`) | solo nel container `limen-lab-agents`; tetto mensile in `agents/llm_factory/budget.py` |
    | Mappa | React, Vite, Mantine, MapLibre GL, PMTiles | niente Next.js; test di contrasto in `frontend/src/__tests__/risk-colors.test.ts` |
    | Contorno | Docker Compose, Open-Meteo (istanza propria), MinIO, Caddy, GeoServer e `mcp-geo-server` facoltativi, Grafana LGTM facoltativo | porte sul loopback |

    Versioni minime e licenze: [appendice C](appendice-c-librerie.md).

## Come si incastrano i pezzi

Lo schema riassume i livelli, dal basso verso l'alto. Ogni livello usa solo
quello sotto, e l'archivio sta accanto a tutti.

```mermaid
flowchart BT
  subgraph L1["1 · Le librerie: parlano con le fonti"]
    direction LR
    A1["Indice meteo degli incendi<br/>Soglie di pioggia"]
    A2["Aree bruciate · Aree allagate<br/>Fuochi dal satellite"]
    A3["Frane e aree a pericolo (ISPRA)<br/>Mappe europee del suolo<br/>Terreno che si muove"]
    A4["Radar della Protezione civile<br/>Terremoti (INGV)<br/>Portata dei fiumi"]
  end
  subgraph L2["2 · Il collegamento con le fonti"]
    B["Un solo modo di chiedere e di riprovare<br/>Se una fonte manca: «non misurato», mai «zero»"]
  end
  subgraph L3["3 · I calcoli"]
    C["Frana · Alluvione · Incendio<br/>pesi e soglie scritti in chiaro"]
    C2["Modello che impara<br/>(in prova, non decide)"]
  end
  subgraph L4["4 · Il ritmo"]
    D["Ogni ora: punteggi e avvisi<br/>Quattro volte al giorno: i tre giorni a venire<br/>Ogni notte: prove e controlli"]
  end
  subgraph L5["5 · Quello che si vede"]
    E["Mappa pubblica · Avvisi · Riassunti scritti<br/>Dati aperti per altri programmi"]
  end
  L1 --> L2 --> L3 --> L4 --> L5
  DB[("Archivio<br/>celle, punteggi, eventi")] -.-> L3
  DB -.-> L4
  DB -.-> L5
  V["Eventi veri<br/>(incendi, allagamenti, frane)"] -.->|"misurano"| L3
```

Rispetto a un semplice elenco di pezzi, lo schema mostra due cose. Al secondo
livello c'è la regola che impedisce l'errore più pericoloso, scambiare un dato
mancante per una giornata tranquilla. E a destra c'è un ingresso che non
calcola niente ma tiene onesti i calcoli: gli eventi veri.

Il prossimo capitolo sale di un livello: quali dati arrivano attraverso
queste librerie, cosa misurano e con quale licenza si possono usare.

??? note "Per chi sviluppa: lo stesso schema con i moduli"
    1. Librerie (Apache-2.0, PyPI) →
    2. `src/limen/integrations/` (`_http`, degrado neutro) →
    3. `src/limen/core/scoring/` (registro a due dimensioni pericolo ×
       implementazione; YAML in `config/hazards/`), `core/scoring/ml_engine.py` →
    4. `src/limen/agents/` (workflow) e `src/limen/api/jobs/` (cadenze di
       `limen-core`; quelle con un modello in `src/limen/lab_agents/`) →
    5. `src/limen/api/`, `frontend/`, `src/limen/notifications/`,
       `src/limen/mcp/`, `src/limen/a2a/`.

    La verità per le prove: `limen backtest*`, `limen verifications-report`.

## Dalle librerie all'architettura evolutiva

Le librerie sono anche la base del percorso di ricerca Limen 90: i componenti
specializzati si riusano, mentre le prove e le decisioni di promozione restano
coordinate da Limen. Il [capitolo 11](11-architettura-evolutiva.md) descrive
la separazione tra produzione, dati di verifica e sperimentazione, e le cinque
fasi che permettono di migliorare il sistema senza duplicarne i mattoni.

## Gap e come chiuderli

In breve; il registro completo è l'[appendice D](appendice-d-gap.md).

**La piena ordinaria dei fiumi mescola due fonti.** Il ramo «fiume»
dell'alluvione confronta la portata prevista con la piena ordinaria di ogni
punto, ma questa può venire da due archivi diversi che non danno gli stessi
numeri: due fiumi nella stessa situazione possono risultare diversi solo per
la fonte.
(issue: #448)

**Il terreno che si muove non entra ancora nella mappa.** I satelliti radar
dicono quali versanti si stanno muovendo, ma oggi Limen usa solo la velocità
media e solo nel modello in prova. Un versante che accelera è un segnale
diverso da uno che scivola piano da anni.
*Dato aperto che c'è già:* il servizio europeo
[EGMS](https://egms.land.copernicus.eu) (gratuito, programma Copernicus)
pubblica anche l'accelerazione e la stagionalità del movimento.
(issue: #380)

~~**Nessuno avvisa quando una libreria ha una versione nuova.**~~ Chiuso:
Dependabot apre una proposta di aggiornamento a settimana per le librerie
Python, per quelle della mappa e per le Actions, con le undici librerie
compagne in un gruppo a parte, e gli avvisi di sicurezza del repository sono
attivi. Un aggiornamento di `fwi-chain` o `rainfall-thresholds` cambia un
calcolo, e prima di accettarlo si rifà il backtest del pericolo.
([#465](https://github.com/agent-engineering-studio/limen/issues/465))

## Per approfondire

- Le librerie su GitHub: <https://github.com/agent-engineering-studio>, e
  l'[appendice C](appendice-c-librerie.md) con licenze e link per ciascuna.
- La sezione *The companion libraries* del
  [manuale in inglese](https://github.com/agent-engineering-studio/limen/blob/main/docs/manual.md),
  con una scheda più tecnica per ciascuna.
- Van Wagner, C. E. (1987). *Development and structure of the Canadian Forest
  Fire Weather Index System*. Canadian Forestry Service, Forestry Technical
  Report 35, Ottawa.
- Caine, N. (1980). The rainfall intensity–duration control of shallow
  landslides and debris flows. *Geografiska Annaler: Series A, Physical
  Geography* 62(1-2), 23-27. <https://doi.org/10.1080/04353676.1980.11879996>
- Guzzetti, F., Peruccacci, S., Rossi, M., Stark, C. P. (2008). The rainfall
  intensity–duration control of shallow landslides and debris flows: an
  update. *Landslides* 5, 3-17. <https://doi.org/10.1007/s10346-007-0112-1>
- Brunetti, M. T. et al. (2010). Rainfall thresholds for the possible
  occurrence of landslides in Italy. *Natural Hazards and Earth System
  Sciences* 10, 447-458. <https://doi.org/10.5194/nhess-10-447-2010>
- Peruccacci, S. et al. (2017). Rainfall thresholds for possible landslide
  occurrence in Italy. *Geomorphology* 290, 39-57.
  <https://doi.org/10.1016/j.geomorph.2017.03.031>
- Brunetti, M. T. et al. (2024). *e-ITALICA (enhanced ITAlian
  rainfall-induced LandslIdes CAtalogue)*. Zenodo.
  <https://doi.org/10.5281/zenodo.14204473>
- Le fonti dei dati citate: EFFIS <https://forest-fire.emergency.copernicus.eu>,
  NASA FIRMS <https://firms.modaps.eosdis.nasa.gov>, EGMS
  <https://egms.land.copernicus.eu>, ShakeMap INGV <https://shakemap.ingv.it>,
  radar della Protezione civile <https://radar.protezionecivile.it>, GloFAS
  <https://www.globalfloods.eu>, CORINE Land Cover
  <https://land.copernicus.eu/en/products/corine-land-cover>, Open-Meteo
  <https://open-meteo.com>.
- Model Context Protocol: <https://modelcontextprotocol.io>.

[^piemonte]: Commento alle soglie di verifica nel file di configurazione
    dell'alluvione,
    [`flood.yaml`](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/flood.yaml):
    10.021 avvisi contro 12 celle di verità, perché l'intervento EMSR800
    aveva cartografato 0,3 km².
