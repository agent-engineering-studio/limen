# Appendice D. Registro dei gap

Un **gap** è una distanza fra quello che Limen fa oggi e quello che dovrebbe
fare per essere uno strumento affidabile di protezione del territorio: un
dato che manca, una prova non fatta, un documento sbagliato. Ogni capitolo si
chiude con i suoi; qui stanno tutti insieme, divisi per capitolo.

Un gap si chiude in tre passi:

1. **la issue**: una scheda di lavoro pubblica sulla piattaforma GitHub, dove
   si scrive il dettaglio e si discute (la colonna «Issue» porta lì);
2. **la correzione**, provata prima con una misura sugli eventi veri, come
   dice il [capitolo 5](05-misurare.md): un gap si chiude con un numero, non
   con una promessa;
3. **l'aggiornamento del libro**: la riga resta qui, con la correzione che
   l'ha chiusa, finché il capitolo non viene riscritto.

La colonna **«Proposta di open data»** dice, quando c'è, quale dato pubblico
colmerebbe il gap. È la parte in cui enti, ricercatori e cittadini possono
fare la differenza anche senza scrivere una riga di programma: pubblicando o
aggiornando quel dato, con una licenza aperta. Un trattino vuol dire che quel
gap si chiude dentro Limen.

## Capitolo 1. [Il problema e cosa fa Limen](01-il-problema.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 1 | La classe alta della frana si raggiunge quasi mai: la pioggia, come Limen la legge oggi, raramente basta. | piogge orarie dei pluviometri regionali pubblicate con continuità (es. [Dext3r, ARPAE Emilia-Romagna](https://simc.arpae.it/dext3r/); condizioni d'uso da verificare regione per regione) | [#345](https://github.com/agent-engineering-studio/limen/issues/345) |
| 1 | Pochi eventi veri, con data e luogo, per misurare l'affidabilità. | aggiornamento dopo il 2021 di [e-ITALICA, CNR-IRPI](https://doi.org/10.5281/zenodo.14204473) (CC BY 4.0); registri degli eventi di Comuni e Regioni con data, ora e luogo | [#345](https://github.com/agent-engineering-studio/limen/issues/345) |
| 1 | Troppi falsi allarmi per l'alluvione: Limen non sa abbastanza dove va l'acqua. | c'è già: il [modello del terreno a 5 m del CNR-IRPI](https://zenodo.org/records/18921767) (CC BY 4.0), da cui calcolare quanto ogni cella sta sopra il corso d'acqua più vicino | [#474](https://github.com/agent-engineering-studio/limen/issues/474) |

## Capitolo 2. [I mattoni: le librerie](02-le-librerie.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 2 | La piena ordinaria dei fiumi viene da due archivi che non danno gli stessi numeri. | — | [#448](https://github.com/agent-engineering-studio/limen/issues/448) |
| 2 | Il terreno che si muove entra solo nel modello in prova, e solo come velocità media. | accelerazione e stagionalità già pubblicate da [EGMS](https://egms.land.copernicus.eu) (Copernicus, gratuito) | [#380](https://github.com/agent-engineering-studio/limen/issues/380) |
| 2 | ~~Nessun controllo automatico segnala versioni nuove o correzioni di sicurezza delle librerie.~~ Chiuso: Dependabot settimanale (uv, npm, Actions) con le librerie compagne in un gruppo, avvisi di sicurezza attivi. | — | [#465](https://github.com/agent-engineering-studio/limen/issues/465) |

## Capitolo 3. [I dati](03-i-dati.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 3 | Le aree allagabili risultano «gonfiate» (Calabria, Valle d'Aosta) perché vale l'area più grave che tocca la cella. Correzione col terreno pronta, spenta in attesa di una verifica sulle fiumare. | mappe dell'acqua osservata dal satellite, [Copernicus GFM](https://global-flood.emergency.copernicus.eu/general-information/data-and-services) (licenza da verificare) | [#469](https://github.com/agent-engineering-studio/limen/issues/469) |
| 3 | ~~La vicinanza a centri abitati e strade non è mai stata ricalcolata per tutta Italia.~~ Chiuso: si ricalcola a ogni caricamento di CORINE. | — | [#473](https://github.com/agent-engineering-studio/limen/issues/473) |
| 3 | ~~Gli incendi passati visti dal satellite non sono nel catalogo dei dati.~~ Chiuso: voce `firms_storico`, scaricata da `scripts/load_static_data.sh` e dalla pagina di installazione. | l'archivio storico [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov) 2000-2024, libero con citazione | [#472](https://github.com/agent-engineering-studio/limen/issues/472) |
| 3 | ~~La tabella delle rocce non riconosce il 30 % delle celle.~~ Chiuso: pesi in `landslide.yaml`, tutte le classi per intero, il neutro motivato da una misura. | le carte geologiche CARG 1:50.000 di ISPRA (copertura e licenza da verificare) | [#471](https://github.com/agent-engineering-studio/limen/issues/471) |
| 3 | La licenza della carta delle rocce è ambigua. | — | [#495](https://github.com/agent-engineering-studio/limen/issues/495), [#406](https://github.com/agent-engineering-studio/limen/issues/406) |
| 3 | Manca la chiave per i dati ufficiali dei fiumi: il confronto fra le due serie della piena ordinaria è fermo. | — | [#448](https://github.com/agent-engineering-studio/limen/issues/448) |
| 3 | ~~Bosco e città compaiono come codici, non come nomi.~~ Chiuso: il riquadro della cella mostra il nome della classe CORINE, in italiano e in inglese. | la legenda ufficiale CORINE in italiano (Copernicus, ISPRA) | [#470](https://github.com/agent-engineering-studio/limen/issues/470) |
| 3 | **Corretto.** Le pagine sulle fonti non erano allineate al catalogo (licenze e fonti vecchie); ora un controllo automatico le confronta. | — | [#491](https://github.com/agent-engineering-studio/limen/issues/491) |
| 3 | ~~Il controllo di prontezza conta anche gli zeri: una regione senza frane sembra a posto.~~ Chiuso: le regioni quasi tutte a zero sono «da verificare». | — | [#467](https://github.com/agent-engineering-studio/limen/issues/467) |
| 3 | ~~Popolazione, edifici, umidità dalla forma del versante e distanza dalle faglie hanno un posto ma nessun calcolo.~~ Deciso: tolte popolazione, edifici, infrastrutture e `land_cover` (migrazione 090); restano `twi` (da misurare) e `dist_faults_m` (con `LIMEN_FAULTS_SHAPEFILE`). | griglia europea della popolazione a 1 km ([Eurostat GEOSTAT](https://ec.europa.eu/eurostat/web/gisco/geodata/population-distribution/geostat)) o [GHSL del JRC](https://human-settlement.emergency.copernicus.eu/), licenze da verificare | [#466](https://github.com/agent-engineering-studio/limen/issues/466) |
| 3 | È uscita una versione nuova del modello del terreno: va misurato quanto cambiano le pendenze. | [HR-DTM 5 m del CNR-IRPI](https://zenodo.org/records/18921767), versione 1.3 | [#468](https://github.com/agent-engineering-studio/limen/issues/468) |

## Capitolo 4. [Dal dato al punteggio](04-i-motori.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 4 | La frana arriva di rado ad «alto»: al motore arriva circa il 60 % della pioggia dei pluviometri. | frane datate dei servizi geologici regionali, nello stesso formato di [e-ITALICA](https://doi.org/10.5281/zenodo.14204473) (CC BY 4.0) | [#345](https://github.com/agent-engineering-studio/limen/issues/345) |
| 4 | Dopo un terremoto forte la soglia di pioggia non scende. | — | [#441](https://github.com/agent-engineering-studio/limen/issues/441) |
| 4 | L'alluvione non sa dove l'acqua si incanala. | il reticolo idrografico europeo [EU-Hydro](https://land.copernicus.eu/en/products/eu-hydro) di Copernicus, con un modello del terreno | [#474](https://github.com/agent-engineering-studio/limen/issues/474) |
| 4 | La «piena ordinaria» del fiume viene da due fonti diverse. | — | [#448](https://github.com/agent-engineering-studio/limen/issues/448) |
| 4 | Pochi dati sui nubifragi in città. | un catalogo aperto e datato degli allagamenti urbani (Comuni, vigili del fuoco), oggi non disponibile a livello nazionale | [#475](https://github.com/agent-engineering-studio/limen/issues/475) |
| 4 | L'incendio al Nord e d'inverno è poco misurato. | — | [#476](https://github.com/agent-engineering-studio/limen/issues/476) |
| 4 | ~~Una soglia unica, mai misurata, per gli avvisi sotto «alto».~~ Chiuso: una soglia per pericolo nel suo YAML, con la misura accanto. | — | [#477](https://github.com/agent-engineering-studio/limen/issues/477) |
| 4 | ~~La documentazione tecnica del motore frana non è aggiornata.~~ Chiuso: `scoring-model.md` e `warning-logic.md` seguono `landslide.yaml`, e un test confronta i pesi di S scritti nel documento con quelli del file. | — | [#493](https://github.com/agent-engineering-studio/limen/issues/493) |

## Capitolo 5. [Misurare prima di cambiare](05-misurare.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 5 | La frana non supera la prova: 49 % dei comuni colpiti con il 10 % di carico, contro il 90 %. | frane datate dai servizi geologici regionali e dai Comuni, nel formato di [e-ITALICA](https://doi.org/10.5281/zenodo.14204473) (CC BY 4.0) | [#345](https://github.com/agent-engineering-studio/limen/issues/345) |
| 5 | Pochi eventi verificati dalla cronaca: con otto non si misura niente. | segnalazioni di enti e cittadini | [#345](https://github.com/agent-engineering-studio/limen/issues/345) |
| 5 | Alluvione: troppi falsi allarmi (78 % in Emilia-Romagna, obiettivo 30 %). | vedi capitolo 4 | [#474](https://github.com/agent-engineering-studio/limen/issues/474) |
| 5 | Il ramo dei fiumi non si misura nei backtest quando finisce la quota del servizio delle portate. | in parte: portate salvate su disco per nodo e dichiarate in testa al report; manca il report ER/Lombardia con entrambi i rami | [#478](https://github.com/agent-engineering-studio/limen/issues/478) |
| 5 | I report delle prove non sono nel repository. | in parte: provenienza in ogni report, `limen archive-report` → `docs/misure`; mancano i report di riferimento | [#481](https://github.com/agent-engineering-studio/limen/issues/481) |
| 5 | ~~Le misure veloci sui dati nuovi non sono riproducibili.~~ In parte chiuso: `limen measure` (AUC stratificata e osservate/attese, sola lettura); manca il punteggio del motore offline. | — | [#480](https://github.com/agent-engineering-studio/limen/issues/480) |
| 5 | L'incendio è misurato su poche regioni e solo d'estate. | in parte: FAR per giornata-cella e riepilogo nazionale; manca la prova su venti regioni e tutto l'anno | [#479](https://github.com/agent-engineering-studio/limen/issues/479) |

## Capitolo 6. [Machine learning e AI](06-ml-e-ai.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 6 | ~~L'esame di promozione del modello che impara non si può superare.~~ Chiuso: anticipo, eventi trovati e allarmi a vuoto dal backtest, allo stesso tasso di allerta della formula. | — | [#483](https://github.com/agent-engineering-studio/limen/issues/483) |
| 6 | Gli esempi e i modelli addestrati non hanno fatto il trasloco sulla macchina attuale. | — | [#486](https://github.com/agent-engineering-studio/limen/issues/486) |
| 6 | Il modello incendio è rimasto ai vecchi pesi del combustibile. | — | [#485](https://github.com/agent-engineering-studio/limen/issues/485) |
| 6 | Agli esempi del modello mancano i dati più nuovi (terremoti, radar, movimento del suolo); in parte chiuso: terremoti, suolo sigillato, schema alluvione, deriva su tutte le feature. | [EGMS](https://egms.land.copernicus.eu) (Copernicus, gratuito) | [#380](https://github.com/agent-engineering-studio/limen/issues/380), [#482](https://github.com/agent-engineering-studio/limen/issues/482) |
| 6 | Le frane con data sono poche e incomplete. | [e-ITALICA](https://doi.org/10.5281/zenodo.14204473) aggiornato oltre il 2021; registri degli interventi di Comuni e Province | [#500](https://github.com/agent-engineering-studio/limen/issues/500) |
| 6 | Il piccolo modello sulla pioggia non si può addestrare qui e non è collegato a niente. | — | [#487](https://github.com/agent-engineering-studio/limen/issues/487) |
| 6 | ~~Oggi nessun testo è scritto dall'AI: sono tutti testi di riserva.~~ Chiuso: chiave valida, tetto di token e sforzo corretti, quota di ripiego in Diagnostica. | — | [#488](https://github.com/agent-engineering-studio/limen/issues/488) |
| 6 | Il numero sulla mappa non dice quanto è sicuro. | in parte: la completezza degli ingredienti nel riquadro della cella; manca la forbice del modello | [#484](https://github.com/agent-engineering-studio/limen/issues/484) |

## Capitolo 7. [Come gira](07-come-gira.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 7 | La copia di sicurezza resta sullo stesso computer. | — | [#490](https://github.com/agent-engineering-studio/limen/issues/490) |
| 7 | Il ripristino non è mai stato provato su una macchina pulita. | — | [#307](https://github.com/agent-engineering-studio/limen/issues/307) |
| 7 | Gli avvisi sono ancora per cella: lo stato per comune si calcola e si vede, ma diventa l'allerta pubblica solo dopo un confronto di tre giorni sul carico. | — | [#884](https://github.com/agent-engineering-studio/limen/issues/884) |
| 7 | Un solo ufficio calcoli (`limen-core`): ogni riavvio interrompe il lavoro. | — | [#308](https://github.com/agent-engineering-studio/limen/issues/308) |
| 7 | Gli avvisi di previsione slittano a ogni riavvio. *Corretto: ora partono a orari fissi.* | — | [#489](https://github.com/agent-engineering-studio/limen/issues/489) |
| 7 | Il pacchetto rapido non è pubblicato né proposto dalla pagina di installazione. | pubblicarlo su [Zenodo](https://zenodo.org) con un identificativo permanente | [#406](https://github.com/agent-engineering-studio/limen/issues/406) |
| 7 | La macchina di oggi non è un server. | — | [#308](https://github.com/agent-engineering-studio/limen/issues/308) |
| 7 | ~~Alcuni documenti tecnici descrivono il sistema di prima.~~ Chiuso: la guida operativa elenca i lavori a orario come sono registrati, e la vista della mappa è descritta come vista normale. | — | [#493](https://github.com/agent-engineering-studio/limen/issues/493) |

## Capitolo 8. [Trasparenza, licenze, costi](08-trasparenza.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 8 | **Corretto.** Alcune attribuzioni sulla mappa erano sbagliate o mancavano, compresa la frase di non responsabilità di ECMWF. | — | [#491](https://github.com/agent-engineering-studio/limen/issues/491) |
| 8 | La licenza dei tipi di roccia è ambigua. | — | [#495](https://github.com/agent-engineering-studio/limen/issues/495), [#406](https://github.com/agent-engineering-studio/limen/issues/406) |
| 8 | Il pacchetto rapido non è ancora provato su un server pulito. | — | [#406](https://github.com/agent-engineering-studio/limen/issues/406), [#307](https://github.com/agent-engineering-studio/limen/issues/307) |
| 8 | Le misure non sono sempre archiviate con i loro ingredienti. | depositare ogni rapporto di misura su [Zenodo](https://zenodo.org), con un DOI | [#481](https://github.com/agent-engineering-studio/limen/issues/481) |
| 8 | ~~Alcuni documenti hanno informazioni superate (licenza, cloud, tetto di spesa).~~ Chiuso: EUPL 1.2 con il patto per chi contribuisce, tetto unico di 10 $ al mese, flusso di pubblicazione su Azure tolto. | — | [#493](https://github.com/agent-engineering-studio/limen/issues/493) |
| 8 | Il costo di oggi non è misurato. | — | [#492](https://github.com/agent-engineering-studio/limen/issues/492) |
| 8 | Una porta del monitoraggio era aperta verso l'esterno. **Corretto**: le porte ora si aprono solo verso il server, e una prova automatica le controlla tutte. | — | [#496](https://github.com/agent-engineering-studio/limen/issues/496) |
| 8 | ~~Manca un'informativa privacy unica e pubblica.~~ Chiuso: la pagina «Dati personali» (`#/privacy`, IT + EN), linkata dal piè di pagina e dai moduli. | — | [#494](https://github.com/agent-engineering-studio/limen/issues/494) |

## Capitolo 9. [Cosa manca](09-cosa-manca.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 9 | La pioggia che arriva al motore della frana è troppo poca. | pluviometri dei Centri Funzionali in tempo reale, con licenza aperta e formato comune (SensorThings o CSV con metadati) | [#505](https://github.com/agent-engineering-studio/limen/issues/505) |
| 9 | Le soglie di pioggia regionali non sono leggibili da un programma. | le soglie dei Centri Funzionali come tabella aperta (durata, intensità, area) | [#506](https://github.com/agent-engineering-studio/limen/issues/506) |
| 9 | Il catalogo delle frane datate si ferma al 2021. | inventari regionali delle frane recenti, con data e posizione | [#500](https://github.com/agent-engineering-studio/limen/issues/500) |
| 9 | La carta delle rocce è troppo grossolana. | carte geologiche CARG 1:50.000 di ISPRA (copertura e licenza da verificare) | [#497](https://github.com/agent-engineering-studio/limen/issues/497) |
| 9 | Gli incendi piccoli sfuggono ai satelliti. | catasti comunali delle aree percorse dal fuoco (legge 353/2000) in un formato comune | [#498](https://github.com/agent-engineering-studio/limen/issues/498) |
| 9 | I fiumi minori non hanno misure. | idrometri regionali con la serie storica di ogni stazione; idrometri dei cittadini | [#501](https://github.com/agent-engineering-studio/limen/issues/501), [#259](https://github.com/agent-engineering-studio/limen/issues/259) |
| 9 | Il movimento del suolo è usato solo in parte. | accelerazione e stagionalità da [EGMS](https://egms.land.copernicus.eu) | [#380](https://github.com/agent-engineering-studio/limen/issues/380) |
| 9 | ~~L'umidità del suolo a 1 km non è mai stata provata.~~ Provata e scartata: AUC appaiata 0,506 in esercizio, −0,001 accanto a pioggia e umidità Open-Meteo (`docs/misure/misura_swi_020_2026-11-12.md`). | SWI 1 km di [Copernicus Land](https://land.copernicus.eu/en/products/soil-moisture) dall'archivio CDSE | [#507](https://github.com/agent-engineering-studio/limen/issues/507) |
| 9 | Le reti di pluviometri dei cittadini non sono acquisibili. | [MeteoNetwork](https://www.meteonetwork.it) (CC BY 4.0), se concede l'accesso per regione | [#249](https://github.com/agent-engineering-studio/limen/issues/249), [#250](https://github.com/agent-engineering-studio/limen/issues/250) |
| 9 | I periodi di ritorno delle piene europee (EFAS) non sono usati. | [EFAS](https://www.efas.eu), Copernicus (licenza CEMS); soglie di piena GloFAS aperte | [#522](https://github.com/agent-engineering-studio/limen/issues/522) |
| 9 | ~~Limen non esporta i suoi avvisi in un formato standard.~~ Chiuso: feed CAP 1.2 su `/api/cap`. | — | [#499](https://github.com/agent-engineering-studio/limen/issues/499) |
| 9 | ~~Le interfacce di Limen non seguono gli standard OGC moderni.~~ Chiuso per i comuni: OGC API Features su `/api/ogc`; suite CITE da eseguire. | — | [#503](https://github.com/agent-engineering-studio/limen/issues/503) |
| 9 | Il pacchetto dei dati non è nel catalogo nazionale. In parte chiuso: metadati DCAT-AP_IT generati con il pacchetto e validati (DCAT-AP 3.0.1); mancano la release con DOI su Zenodo e un ente che lo raccolga su dati.gov.it. | il pacchetto stesso, CC BY 4.0 / CC BY-SA 4.0 / ODbL | [#504](https://github.com/agent-engineering-studio/limen/issues/504) |
| 9 | ~~Non c'è un modo guidato per proporre un dato.~~ Chiuso: il modulo «Proposta di dato», con i campi del catalogo, collegato dalla pagina Fonti. | — | [#502](https://github.com/agent-engineering-studio/limen/issues/502) |

## Capitolo 10. [Partecipare](10-partecipare.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 10 | ~~Manca una guida per chi non sviluppa.~~ Chiuso: la pagina «Partecipare» (IT + EN) e i moduli «Segnala un evento» e «Contesta un punteggio». | — | [#511](https://github.com/agent-engineering-studio/limen/issues/511) |
| 10 | ~~Manca un canale di contatto pubblico.~~ Chiuso: discussioni del repository aperte, sezione «Contatti» nella home e nel manuale, avviso «non è un canale di emergenza». | — | [#508](https://github.com/agent-engineering-studio/limen/issues/508) |
| 10 | ~~Nessun primo lavoro facile è segnalato.~~ Chiuso: sei issue `good first issue` aperte, con file, verifica e criterio di accettazione. | — | [#510](https://github.com/agent-engineering-studio/limen/issues/510) |
| 10 | Un solo curatore. | — | [#514](https://github.com/agent-engineering-studio/limen/issues/514) |
| 10 | ~~La roadmap scritta nel repository è vecchia.~~ Chiuso: `ROADMAP.md` con l'obiettivo #345, lo stato per pericolo e tre orizzonti; `OSS_IMPACT.md` multi-pericolo. | — | [#513](https://github.com/agent-engineering-studio/limen/issues/513) |
| 10 | Non c'è un modo semplice per un ente di consegnare i propri eventi. In parte chiuso: formato nella guida «Partecipare» e `limen import-events`; manca il primo elenco di un ente. | eventi datati di Regioni e Centri Funzionali come tabella aperta CC BY 4.0, sul modello di [e-ITALICA](https://doi.org/10.5281/zenodo.14204473) | [#509](https://github.com/agent-engineering-studio/limen/issues/509) |
| 10 | Manca un piano di finanziamento scritto. | — | [#512](https://github.com/agent-engineering-studio/limen/issues/512) |

??? note "Per chi sviluppa: come si aggiorna questo registro"
    - Una riga per gap, nell'ordine dei capitoli. Il testo è lo stesso
      riassunto della sezione «Gap e come chiuderli» del capitolo, in una
      frase.
    - Una issue nuova si apre con il dettaglio tecnico (file, numeri, come
      misurare, criteri di accettazione) e la riga «Aggiornare il libro»;
      il numero va qui e nel capitolo.
    - Quando un gap si chiude: la riga resta, con il numero della PR e la
      misura che l'ha chiuso, finché il capitolo non viene riscritto.

## Capitolo 11. [Limen 90: architettura evolutiva](11-architettura-evolutiva.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 11 | Verità indipendente e benchmark comuni da consolidare | Eventi datati, georeferenziati, con licenza e maschere di osservazione | [#825](https://github.com/agent-engineering-studio/limen/issues/825), [#826](https://github.com/agent-engineering-studio/limen/issues/826) |
| 11 | Riproducibilità ML e shadow da verificare | — | [#833](https://github.com/agent-engineering-studio/limen/issues/833) |
| 11 | Skill delle fonti e diagnosi da completare | Archivi di forecast emessi e osservazioni pluviometriche/idrometriche | [#827](https://github.com/agent-engineering-studio/limen/issues/827), [#832](https://github.com/agent-engineering-studio/limen/issues/832) |
| 11 | Valore incrementale dei modelli sperimentali non dimostrato | Dati territoriali e osservazioni indipendenti | [#345](https://github.com/agent-engineering-studio/limen/issues/345) |
| 11 | Evidenze scientifiche consultabili nella UI | — | [#834](https://github.com/agent-engineering-studio/limen/issues/834) |
| 11 | ~~Il laboratorio misura, ma quello che decide non arriva a nessuno; misure sparse fra ufficio calcoli, comandi a mano e laboratorio.~~ In parte chiuso: tre ruoli (`limen-core`, `limen-lab`, `limen`) con confini provati da un test; misure periodiche nella coda del laboratorio; la regola per comune collegata al calcolo. Manca il passaggio degli avvisi al comune. | — | [#884](https://github.com/agent-engineering-studio/limen/issues/884), [#866](https://github.com/agent-engineering-studio/limen/issues/866) |

## Appendice E. [Il radar, da vicino](appendice-e-radar.md)

I primi quattro riguardano dati che solo chi li produce può pubblicare: le
issue servono a scrivere la richiesta alla Protezione civile e a misurare,
nel frattempo, quello che si può con i dati che ci sono. La richiesta è
partita il 19 novembre 2026
([lettera](https://github.com/agent-engineering-studio/limen/blob/main/docs/lettere/2026-11-richiesta-radar-dpc.md))
e le misure si fanno con un solo comando, `limen measure-radar`: i numeri su
155 giorni, dal 10 giugno al 15 novembre 2026, sono nell'appendice E e nel
[rapporto](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/misura_radar_2026-06-10_2026-11-15.md).

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| E | Il «Merging» (radar corretto con i pluviometri) non ha un archivio pubblico: dopo circa cinque mesi sparisce. | un archivio permanente del «Merging» con un DOI, come [IT-DPC-SRI](https://doi.org/10.5281/zenodo.18637608) per il solo radar | [#625](https://github.com/agent-engineering-studio/limen/issues/625) |
| E | Non esiste un «Merging» di un'ora: Limen lo ricostruisce da quello di tre ore. | la cumulata oraria corretta con i pluviometri, pubblicata accanto a quelle di 3-24 ore | [#626](https://github.com/agent-engineering-studio/limen/issues/626) |
| E | Il servizio del radar non ha un manuale pubblico né condizioni d'uso scritte. | la documentazione del servizio e una pagina di condizioni d'uso | [#627](https://github.com/agent-engineering-studio/limen/issues/627) |
| E | Non è pubblicata una mappa di qualità del radar: dove vede bene e dove no. | la mappa della copertura e della qualità del mosaico, e la posizione dei pluviometri usati | [#628](https://github.com/agent-engineering-studio/limen/issues/628) |
| E | ~~Il confronto fra allerta ufficiale e pioggia caduta è fatto su singoli giorni.~~ Chiuso: 155 giorni di pioggia per colore, e la classe di Limen accanto al colore (nove giorni, da rifare con più storia). | i [bollettini dal 2020](https://github.com/pcm-dpc/DPC-Bollettini-Criticita-Idrogeologica-Idraulica) (CC BY 4.0) e l'archivio del «Merging» | [#629](https://github.com/agent-engineering-studio/limen/issues/629) |

## Capitoli 12–21. Manuale scientifico e laboratorio

| Capitoli | Gap | Proposta | Issue |
|---|---|---|---|
| 12–14 | Validazione fisica e meteorologica incompleta | Archivi forecast e osservazioni con unità e timestamp | [#827](https://github.com/agent-engineering-studio/limen/issues/827) |
| 15–17 | Predittori, incertezza e modelli sperimentali | Dati territoriali indipendenti e benchmark | [#826](https://github.com/agent-engineering-studio/limen/issues/826), [#828](https://github.com/agent-engineering-studio/limen/issues/828) |
| 18 | Dossier di singoli eventi e screenshot verificati | Registri datati, manifest e mappe reali | [#825](https://github.com/agent-engineering-studio/limen/issues/825), [#832](https://github.com/agent-engineering-studio/limen/issues/832) |
| 19–20 | Integrazione e piloti con enti | Evidenze e decisioni umane | [#768](https://github.com/agent-engineering-studio/limen/issues/768) |
| 21 | Test browser e accessibilità del laboratorio | — | Revisione della PR editoriale |

## Capitolo 22. [Il meteo in casa](22-meteo-autonomo.md)

| Capitolo | Gap | Proposta di open data | Issue |
|---|---|---|---|
| 22 | L'autonomia meteo non è ancora dichiarata: restano chiamate all'API pubblica (corse passate, previsioni storiche) e un archivio che arriva dal bucket. | — | [#850](https://github.com/agent-engineering-studio/limen/issues/850) |
| 22 | L'archivio delle corse emesse c'è, ma correttore e backtest non lo leggono ancora. | un archivio pubblico, con licenza aperta e retention lunga, delle corse emesse dei modelli ad area limitata italiani (come ICON-2I) | [#855](https://github.com/agent-engineering-studio/limen/issues/855) |
| 22 | CERRA dal CDS non è provato su un file vero; la pioggia antecedente a 30 giorni dipende dal bucket oltre il settimo giorno. | — | [#856](https://github.com/agent-engineering-studio/limen/issues/856) |
| 22 | ERA5 da Open-Meteo perde il 2–7 % della pioggia rispetto al CDS (arrotondamento): le due fonti non sono intercambiabili a soglia fissa. | — | [#712](https://github.com/agent-engineering-studio/limen/issues/712) |
| 22 | Nessun modello di riserva per lo sweep quando quello operativo si ferma (il caso ICON-EU dal 30/11/2026). | — | [#859](https://github.com/agent-engineering-studio/limen/issues/859) |

## Capitolo 23. [Laboratorio di ricerca AI](23-laboratorio-ricerca-ai.md)

| Gap | Intervento |
|---|---|
| Ottimizzazione e validazione rigorose | [limen-ml#11](https://github.com/agent-engineering-studio/limen-ml/issues/11) |
| Capacità e valutazione dei modelli già disponibili | [limen-agents#13](https://github.com/agent-engineering-studio/limen-agents/issues/13) |
| Integrazione, isolamento e risorse | [#866](https://github.com/agent-engineering-studio/limen/issues/866) |
| La regola del laboratorio arriva alle notifiche solo quando gli avvisi passano al comune, dopo il confronto di tre giorni | [#884](https://github.com/agent-engineering-studio/limen/issues/884) |
| I backtest e l'esame del modello ML leggono ancora il catalogo degli eventi senza le correzioni del laboratorio | [#884](https://github.com/agent-engineering-studio/limen/issues/884) |
| Le azioni di supervisione dalla pagina Laboratorio non ci sono: si guida dal terminale o dall'MCP | [#848](https://github.com/agent-engineering-studio/limen/issues/848) |
