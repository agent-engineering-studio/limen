# 22. Il meteo in casa: un'infrastruttura meteorologica autonoma

!!! abstract "In breve"
    Ogni punteggio di Limen comincia dal meteo: la pioggia per le frane e
    le alluvioni, temperatura, umidità e vento per gli incendi. Fino a
    settembre 2026 quel meteo arrivava da un servizio pubblico con un tetto
    di 10.000 chiamate al giorno, e un giorno è finito: alluvione e incendio
    sono andati a zero su tutta l'Italia. Da allora Limen tiene in casa una
    copia del servizio meteo, conserva le previsioni che ha visto, sa
    leggere la storia del meteo direttamente da Copernicus, tratta un'ora
    mancante come «non misurata» e mai come «asciutta», e si accorge quando
    un modello meteo smette di essere aggiornato. Il capitolo spiega anche
    le parole che servono per leggere una previsione: corsa, anticipo, ora
    valida, ensemble, rianalisi.

    Stato al 8 dicembre 2026. Ogni numero viene dai rapporti in
    `docs/misure/` e dall'[ADR 0001](https://github.com/agent-engineering-studio/limen/blob/main/docs/adr/0001-autonomia-meteo.md),
    con la data della misura. Dove il testo descrive una proposta e non un
    pezzo che gira, lo dice.

## Perché un'infrastruttura propria

### Il giorno in cui il meteo è finito

Il 29 settembre 2026 la mappa dell'alluvione e quella degli incendi
valevano **zero esatto su ogni cella**, con un calcolo dello stesso giorno.
Il territorio non era calmo: mancava il dato. Il servizio pubblico di
Open-Meteo, da cui Limen leggeva il meteo, rispondeva a ogni chiamata
«Daily API request limit exceeded. Please try again tomorrow»
([#142](https://github.com/agent-engineering-studio/limen/issues/142)).

Il conto della #142 spiega perché non era un incidente ma un limite di
costruzione:

- a ogni giro orario, sommando le venti regioni, Limen chiedeva il meteo di
  **circa diecimila località**, ventiquattro volte al giorno;
- il piano gratuito dell'API pubblica ha un tetto di **10.000 chiamate al
  giorno**, 5.000 all'ora e 600 al minuto (audit
  [#852](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/weather-autonomy-audit.md)),
  e una richiesta con N località ne conta almeno N (#142);
- nelle 26 ore prima della segnalazione l'ufficio calcoli (allora *worker*,
  oggi `limen-core`) aveva registrato **526
  letture degradate**, tutte Open-Meteo;
- la catena dell'indice incendi (FWI, [capitolo 4](04-i-motori.md)), che
  dipende dal giorno prima, si stava spegnendo da nord: i nodi con uno stato
  erano scesi da **1.115 il 22 settembre a 623**.

I motori avevano fatto quello che devono: senza dato non inventano un
numero. Ma uno zero dovuto a un dato mancante, sulla mappa, sembra un
territorio tranquillo. È il caso che il libro chiama «non misurato non è
nessun pericolo» ([capitolo 16](16-incertezza.md)).

### La scelta

La #142 elencava quattro strade: una chiave a pagamento, un'istanza propria
del servizio, un reticolo più largo per l'alluvione, una cadenza più lenta.
La scelta è stata l'**istanza propria**, perché è l'unica che toglie il
tetto invece di spostarlo, e lo fa nella direzione già scelta dal progetto:
tutto su un computer del progetto, nessun servizio affittato
([capitolo 7](07-come-gira.md)). La verifica in produzione, scritta nella
stessa issue, è stata uno sweep incendio sul Friuli, una delle prime regioni
perse: **8.282 celle su 8.282** con un punteggio, dove prima erano tutte a
zero.

C'è anche una ragione di licenza. L'API pubblica gratuita è **solo per uso
non commerciale**; i dati dei modelli che l'istanza propria serve (ECMWF e
DWD) sono invece sotto **CC BY 4.0**, che permette l'uso commerciale con
l'attribuzione (audit #852, tabella delle licenze). Un ente che volesse
usare Limen in un servizio non potrebbe appoggiarsi all'API gratuita.

L'[ADR 0001](https://github.com/agent-engineering-studio/limen/blob/main/docs/adr/0001-autonomia-meteo.md)
del 7 dicembre 2026 ha fissato le regole che seguono da qui:

1. l'istanza propria resta la colonna vertebrale; ogni indirizzo meteo è
   un'impostazione, nessun indirizzo dell'API pubblica scritto nel codice;
2. i dati indispensabili si **sincronizzano**, non si leggono a richiesta
   da un archivio remoto;
3. niente lettore proprio dei file dei modelli finché una prova non dice che
   serve (vedi più avanti la prova di Earthkit);
4. **l'API pubblica non è un ripiego per il punteggio**: un'istanza che non
   risponde fa degradare a «non misurato», non commuta in silenzio sull'API
   pubblica, perché cambierebbe la fonte senza che la provenienza lo dica.

## Che cosa serve l'istanza propria, e che cosa resta pubblico

L'istanza è il server di Open-Meteo, lo stesso programma che gira dietro
l'API pubblica, in un contenitore separato (profilo `meteo` del compose).
L'audit del 7 dicembre 2026 l'ha misurata così:

- **modelli sincronizzati in locale:** `ecmwf_ifs025` (ECMWF IFS a 0,25°) e
  `dwd_icon_eu` (ICON-EU del servizio meteo tedesco), sette giorni passati,
  aggiornati ogni ora, 1,4 GB ciascuno;
- **tutto il resto** l'istanza lo legge, alla richiesta, dal bucket pubblico
  di Open-Meteo su AWS Open Data, con una cache locale di 8 GB;
- disco del volume **10,9 GB**, memoria del server **544 MiB**.

«Autonomo» quindi non vuol dire «senza rete». Il bucket è un registro di
dati aperti che si legge in HTTPS, senza account, chiavi né SDK cloud, ma
resta una dipendenza esterna: se non risponde, le letture che non sono in
cache degradano come farebbe l'API pubblica (audit #852, «tre fatti»).

| Richiesta all'istanza propria, 7/12/2026 | Esito | Latenza |
|---|---|---|
| previsione `ecmwf_ifs025`, pioggia 3 giorni | completa | 4 ms |
| archivio `era5`, Genova 23–24/11/2019 | 48/48 ore, 92 mm | 0,77 s |
| archivio `cerra`, stesso punto | **0/48 valori**, risposta 200 | 0,03 s |
| portata GloFAS, 31 + 7 giorni | 38/38 | 0,34 s |
| onde, 7 giorni | 168/168 | 6,45 s |

*Fonte: audit #852, tabella «L'istanza propria: che cosa serve davvero».*

La riga di CERRA è la lezione di tutto il capitolo: un servizio che non ha
un dato **non dà errore**, risponde 200 con una serie di valori vuoti.
Controllare il codice HTTP non basta; bisogna contare i valori.

### Che cosa resta sull'API pubblica

Due endpoint l'istanza non li serve, e restano pubblici anche nel profilo
autonomo (`PUBLIC_ONLY` in `integrations/openmeteo/profile.py`):

- le **corse passate** (`previous-runs`), cioè la previsione di un'ora come
  era stata emessa uno, due, tre giorni prima: l'istanza risponde 200 con le
  colonne `precipitation_previous_dayN` tutte vuote (misurato il 7/12/2026,
  [rapporto #855](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/weather-run-archive-855.md));
- le **previsioni storiche** (`historical-forecast`), con la stessa riserva.

Servono al correttore della pioggia e ai backtest sulle previsioni emesse,
non al punteggio orario. Per non dipendere solo da lì Limen ha cominciato a
tenere un archivio suo (la sezione che segue).

Fuori da Open-Meteo restano, per scelta, il radar della Protezione civile
([appendice E](appendice-e-radar.md)), la previsione GloFAS per nodo
dall'Early Warning Data Store di Copernicus quando c'è la chiave, e le
soglie GloFAS dei periodi di ritorno (audit #852, matrice dei consumatori).

```mermaid
flowchart LR
    B["Bucket Open-Meteo<br/>(AWS Open Data, CC BY 4.0)"] -->|sync orario| S["Modelli sincronizzati<br/>ecmwf_ifs025, dwd_icon_eu"]
    B -->|alla richiesta, con cache| I["Istanza Open-Meteo propria"]
    S --> I
    I -->|previsione, archivio era5,<br/>GloFAS, onde| L["Limen: sweep, FWI,<br/>alluvione, backtest"]
    I -->|run= corsa per corsa| A["Archivio delle corse<br/>$DATA_ROOT/archivio/meteo-corse"]
    P["API pubblica Open-Meteo<br/>(non commerciale, 10.000/giorno)"] -.->|solo corse passate e<br/>previsioni storiche| L
    C["CDS Copernicus<br/>ERA5, CERRA"] -->|limen train, a scelta| L
    D["Radar DPC"] --> L
```

Come leggere le frecce. Il **sync orario** copia in locale i due modelli
operativi: è il percorso che regge il punteggio, ed è l'unico che non chiede
niente alla rete al momento della lettura. La freccia **alla richiesta**
copre l'archivio, GloFAS e le onde: l'istanza va sul bucket solo per ciò che
la cache non ha. La freccia **run=** è l'archivio delle corse, che legge una
corsa precisa finché il bucket la tiene. La freccia tratteggiata è l'unico
consumo pubblico rimasto, e non tocca il punteggio. Il **CDS** è una fonte
alternativa per la storia della pioggia, scelta esplicitamente da chi
addestra un modello. Il radar arriva per un'altra strada.

??? note "Per chi sviluppa"
    - Gli URL li risolve `integrations/openmeteo/profile.py` (`resolve`,
      `PUBLIC_URLS`, `INSTANCE_PATHS`, `PUBLIC_ONLY`); `client.py` e
      `flood.py` li chiedono a `endpoint_url(...)`. Nessun URL pubblico è
      più scritto nei consumatori (#855, #858).
    - I consumatori dello sweep leggono attraverso
      `integrations/weather.py` (`WeatherSource`): centroide, API_30,
      griglia di pioggia, griglia FWI. La provenienza (fornitore, modello,
      istanza propria o pubblica) finisce in `ctx.notes["meteo"]` (#857).
    - GloFAS e onde sul centroide dell'AOI sono in cache: un giorno per la
      portata, sei ore per le onde (`_FLUVIAL_CENTROID_TTL_SECONDS`,
      `_COASTAL_TTL_SECONDS` in `flood.py`). Prima erano chiesti a ogni
      ora senza cache, circa 1.920 chiamate al giorno all'API pubblica
      (audit #852, buco 2).
    - Il server Open-Meteo è AGPL-3.0 e gira **non modificato** in un
      contenitore separato; Limen gli parla in HTTP, quindi nessun codice
      AGPL entra in Limen (EUPL-1.2). Audit #852, «Conseguenze».

### Perché non leggere direttamente i file dei modelli

Una domanda naturale: perché passare da Open-Meteo e non leggere i file
GRIB che ECMWF pubblica? La prova della
[#853](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/earthkit-poc-853.md)
(7 dicembre 2026, una corsa IFS, cinque punti) ha misurato:

- **stessi numeri:** sulla stessa corsa la pioggia oraria differisce al
  massimo di 0,044 mm, la temperatura agli step di 0,074 °C;
- **costo nell'immagine:** circa **337 MB** di librerie native, +16 % sui
  2,06 GB dell'immagine dell'API;
- **guadagno:** la corsa arriverebbe **1 h 42 min** prima, ma fino a 60
  minuti si recuperano con una riga di configurazione (l'intervallo del
  sync).

Verdetto: **NO-GO** per un lettore IFS/AIFS dentro Limen; **GO tecnico**
per la catena GRIB solo dove Open-Meteo non arriva (CERRA, i reforecast
GloFAS, ICON-2I), in un gruppo di dipendenze facoltativo e mai
nell'immagine dell'API.

## La teoria: leggere una previsione

Per capire le sezioni successive servono cinque parole. Il
[capitolo 14](14-meteorologia.md) le inquadra nella previsione
probabilistica; qui servono a capire che cosa Limen conserva e perché.

### La corsa

Un modello numerico di previsione meteorologica (in inglese *NWP*,
*numerical weather prediction*) parte da una fotografia dell'atmosfera, lo
**stato iniziale**, e ne calcola l'evoluzione su una griglia, passo dopo
passo. Ogni partenza si chiama **corsa** (*run*), e prende il nome dalla sua
ora di inizializzazione: «la corsa delle 12 UTC del 7 dicembre».

ECMWF IFS fa una corsa ogni sei ore, alle 00, 06, 12 e 18 UTC
(`RUN_STEP_HOURS` in `run_archive.py`). Una corsa non è disponibile appena
inizia: il calcolo e la pubblicazione richiedono ore. Per la corsa delle 12
UTC del 7 dicembre 2026 la prova #853 ha misurato:

| Dove | Disponibile alle | Ritardo sull'inizializzazione |
|---|---|---|
| portale ECMWF, IFS 0,25° | 19:34 UTC | +7 h 34 |
| bucket Open-Meteo | 20:06 UTC | +8 h 06 |
| istanza propria di Limen | 21:16 UTC | +9 h 16 |

*Fonte: PoC #853, «Latenza di pubblicazione». Una corsa sola, non una
distribuzione.*

Quindi alle 20 del 7 dicembre la previsione «più fresca» che Limen poteva
leggere era ancora quella delle 00 UTC. La prova lo ha visto davvero: alle
21:00, prima del sync, il confronto con i file ECMWF dava scarti fino a
2,6 °C, perché l'istanza serviva un'altra corsa.

### L'anticipo e l'ora valida

Ogni valore di una previsione ha due orari:

- l'**ora valida** (*valid time*), l'ora a cui il valore si riferisce: «la
  pioggia fra le 14 e le 15 dell'8 dicembre»;
- l'**anticipo della previsione** (*lead time*), quanto tempo prima
  quell'ora è stata prevista: la differenza fra ora valida e
  inizializzazione della corsa.

La stessa ora valida compare in molte corse, a anticipi diversi. La
previsione per le 15 di domani fatta ieri sera è un dato diverso da quella
fatta stamattina, e di solito meno precisa. Per misurare quanto Limen vede
in anticipo un evento ([capitolo 5](05-misurare.md)) serve proprio la
previsione **com'era a quell'anticipo**, non l'ultima disponibile: è ciò che
danno le corse passate e che l'archivio delle corse conserva.

(Attenzione a non confondere: nel glossario l'*anticipo* è anche quante ore
prima di un evento Limen aveva acceso il colore. Le due cose sono legate,
perché un buon anticipo sull'evento richiede una previsione affidabile a
quell'anticipo, ma non sono la stessa misura.)

Due convenzioni pratiche, scritte nei rapporti:

- **l'ora che chiude.** Un valore di pioggia oraria porta il timestamp di
  fine ora: «15:00» è la pioggia fra le 14 e le 15. Open-Meteo e ERA5 usano
  la stessa convenzione ([rapporto CDS #856](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/cds-diretto-856.md));
- **la pioggia cumulata.** Nei file dei modelli la pioggia è spesso
  accumulata dall'inizio della corsa: la pioggia di un'ora è la differenza
  fra due passi consecutivi. Nei GRIB di IFS il passo è di 3 ore fino a 144
  ore e poi di 6 (PoC #853); per CERRA i passi sono di un'ora, e un
  accumulo che cala vale 0, mai una pioggia negativa (rapporto #856).

### Ensemble e forbice

Una corsa sola è una traiettoria. Un **ensemble** fa partire molte corse
dello stesso modello da stati iniziali leggermente diversi, per esplorare
gli scenari compatibili con l'incertezza; la loro dispersione si chiama
**spread**. Il [capitolo 14](14-meteorologia.md) spiega perché una
frazione di membri non è ancora una probabilità calibrata. La prova #853 ha
lasciato fuori gli ensemble ECMWF: non sono misurati qui.

Limen oggi usa una forma più semplice di confronto: la **forbice fra
modelli diversi**. La scheda di una cella («Come nasce») mostra la pioggia
delle prossime 72 ore secondo cinque modelli (ICON-EU, Météo-France, ECMWF
IFS, GFS, ECMWF AIFS), dal più asciutto al più bagnato. Quanto possono
divergere lo dice un caso dell'audit: a Trieste, il 6 ottobre, GFS e IFS
prevedevano **29 contro 93 mm in 72 ore**. Per questo un modello non si
sostituisce a un altro in silenzio.

### Rianalisi e previsione

Una **rianalisi** è una ricostruzione del meteo passato: un modello rigira
il passato assimilando tutte le osservazioni disponibili. ERA5 copre la
Terra a 0,25° ogni ora; CERRA copre l'Europa su una griglia di 5,5 km
(rapporto #856). Una rianalisi è la miglior stima di **che cosa è
successo**, non di **che cosa si prevedeva**.

La differenza conta quando si misura. Un backtest che usa la rianalisi al
posto della previsione dà al sistema una previsione perfetta che nessuno
aveva: misura la regola, non la capacità di prevedere. Per questo il
[capitolo 14](14-meteorologia.md) chiede di non usare una rianalisi come
forecast emesso, e per questo Limen conserva le corse emesse.

Anche fra rianalisi ci sono differenze: per la pioggia che innesca le
frane CERRA cattura 0,84 contro 0,71 di ERA5 (rapporto #856, «Che cosa
resta sulla #856»; readiness ML
[#833](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/limen90-ml-readiness.md)).

## L'archivio delle corse

L'istanza propria sa servire una corsa precisa (`run=` su `/v1/forecast`),
ma la legge dal bucket, e il bucket la tiene per **circa tre mesi**: il 7
dicembre 2026 la corsa più vecchia servita era del 5 settembre
([rapporto #855](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/weather-run-archive-855.md)).
Non si sa se quell'archivio ruoti o sia cominciato lì; in tutti e due i casi
è una finestra che Limen non controlla. Oltre quella finestra la previsione
emessa la conservano solo l'API pubblica, che è non commerciale, o Limen.

Per questo `limen weather-archive` conserva, per ogni corsa:

- la **pioggia oraria delle prime 72 ore**, gli anticipi +24/+48/+72 h dei
  backtest;
- ai **2.703 nodi** del reticolo IFS a 0,25° nel riquadro Italia (lon 6–19,
  lat 35–47,5), mare compreso;
- in un file compresso per corsa, `<modello>/AAAA/MM/GG/HHMMZ.json.gz`
  sotto `$DATA_ROOT/archivio/meteo-corse`.

Le regole sono quelle di ogni archivio di Limen:

- **solo aggiunte**, idempotente su (modello, corsa, nodo): rilanciato non
  chiede niente (0,2 s);
- **atomico**: file temporaneo, `fsync`, rinomina, un lock per modello;
- **mancante non è zero**: un nodo con la serie tutta vuota non entra e
  resta da chiedere;
- **niente retrodatazione**: ogni scrittura registra quando è stata fatta,
  e la prima dice quando Limen ha visto la corsa;
- **nessun ripiego pubblico**: senza istanza il comando esce con 2.

| Misura del 7/12/2026 | Valore |
|---|---|
| File per corsa (gzip) | 22–27 KB |
| Una corsa, istanza a cache fredda | ≈ 18 s (28 richieste da 100 nodi) |
| Footprint per modello | ≈ 36 MB l'anno (giornate secche) – 91 MB (limite alto) |
| Recupero di quanto il bucket ha ancora (≈ 370 corse) | ≈ 10–25 MB, ≈ 2 ore |

*Fonte: rapporto #855, «Misure» e «Footprint».* A meno di 0,1 GB l'anno la
storia si tiene tutta: `OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS=0` è il
default.

Il passo notturno `weather_batch` (`api/jobs/weather_batch.py`, #854) fa
tre compiti in ordine: archivia le corse mancanti (`archive`), chiede a
ogni consumatore le sue variabili come `limen weather-check` (`canary`) e
applica la retention (`prune`). Ognuno ha il suo tetto di tempo
(`WEATHER_BATCH__*_TIMEOUT_SECONDS`) dentro un budget del lotto
(`WEATHER_BATCH__BUDGET_SECONDS`) e una riga in `job_runs` con scope
`weather.<compito>`; uno che fallisce o scade non ferma gli altri né il
notturno. Con la previsione sull'API pubblica l'archivio si salta da solo:
l'API pubblica non è un ripiego.

Ogni fornitore meteo risponde allo stesso contratto
(`integrations/weather_contract.py`): mm/h, °C, %, km/h; ora di fine in
UTC; un dato mancante è `None`, mai `0`; una provenienza per lettura; un
degrado è un neutro con `integration.degraded`, mai un'eccezione. Il kit
`tests/unit/weather_contract.py` lo prova su Open-Meteo, e un fornitore
nuovo lo passa prima di entrare.

!!! warning "Che cosa l'archivio non fa ancora"
    I consumatori non lo leggono: il correttore della pioggia e i backtest
    sulle previsioni emesse usano ancora le corse passate dell'API
    pubblica. Per leggerle dall'archivio bisogna ricostruire «la pioggia di
    un'ora vista N ore prima» scegliendo la corsa giusta per ogni anticipo
    (rapporto #855, «Cosa resta»).

## Il CDS diretto: la storia della pioggia da Copernicus

Per addestrare il modello di machine learning delle frane
([capitolo 6](06-ml-e-ai.md)) serve la pioggia oraria degli anni passati.
Il codice chiedeva all'archivio dell'istanza la rianalisi CERRA, e l'istanza
rispondeva 200 con zero valori: CERRA non è sul bucket. Peggio, fino al 7
dicembre il client trasformava ogni valore vuoto in 0,0 mm, e rilanciato
`limen train` avrebbe riempito di zeri **32.087 campioni, l'86 %** (readiness
ML #833).

La #856 ha aggiunto una seconda strada: il **Climate Data Store** di
Copernicus, letto direttamente. La fonte si sceglie in modo esplicito con
`LIMEN_TRAIN_RAIN_SOURCE`:

| Valore | Che cosa legge |
|---|---|
| `openmeteo` (default) | l'archivio dell'istanza, come prima |
| `cds-era5` | ERA5 come serie oraria per punto (copia ARCO del CDS), un file per (cella 0,25°, anno) |
| `cds-cerra` | i campi giornalieri di CERRA, dominio europeo intero |

Un valore sconosciuto ferma `limen train`, e una fonte CDS senza chiave non
torna a Open-Meteo: mai un ripiego silenzioso (rapporto #856, «Regole»).

Le misure dal vivo del 7 dicembre 2026:

- **la coda del CDS è il costo dominante.** Le richieste di campi ERA5 e
  CERRA, inviate alle 21:01 UTC, dopo 96 minuti erano ancora in coda: sul
  dataset ERA5 c'erano **2.909 richieste in coda e 100 in esecuzione**;
  CERRA, che sta su nastro, aveva un secondo limite (**1.760 in coda, 65 in
  esecuzione**). Il lettore CERRA è quindi provato solo su file finti con la
  forma attesa, e va riprovato sul primo file vero;
- **la serie per punto funziona oggi.** Palermo dal 2000 al 2021, 192.864
  ore, è arrivata in 33,4 s di attesa più 0,7 s di download, 0,87 MB.

### Lo scarto del 2–7 %

Confrontando ERA5 dal CDS con `era5` dall'istanza Open-Meteo, stesse celle e
stesse ore, è **lo stesso dato**: nessuna ora differisce di più di 0,1 mm, e
le ore bagnate sono le stesse (1.245 su 1.245 a Palermo nel 2019). Ma
Open-Meteo **arrotonda verso il basso di 0,1 mm** una parte delle ore, e così
perde pioggia:

| Confronto | CDS (mm) | Open-Meteo (mm) | Scarto |
|---|---|---|---|
| Palermo, tutto il 2019 (8.760 ore) | 773,6 | 718,0 | −7,2 % |
| Genova, 25/10–24/11/2019 (721 ore) | 381,4 | 373,9 | −2,0 % |
| Potenza, stesso periodo | 108,9 | 103,6 | −4,9 % |

*Fonte: rapporto #856, «Equivalenza con `era5` di Open-Meteo». A Palermo le
ore arrotondate sono 426 su 8.760, sempre −0,1 mm.*

È un errore piccolo ora per ora e non piccolo sulla somma: sui 30 giorni
delle cinque celle misurate lo scarto va dal −2,0 al −4,9 %, sull'anno a
Palermo arriva al −7,2 %. La conseguenza è che aggregati da `cds-era5` e da
`era5` di Open-Meteo **non sono intercambiabili a soglia fissa**: le soglie
del motore e dei backtest sono misurate sulla versione Open-Meteo, e un
modello addestrato sul CDS vedrebbe qualche percento di pioggia in più. Per
questo il default resta `openmeteo`, e la scelta della fonte è rimandata
all'epica frane ([#712](https://github.com/agent-engineering-studio/limen/issues/712)).

## Un'ora mancante non è un'ora asciutta

Il principio è quello di tutto Limen: **non misurato non è nessun
pericolo** ([capitolo 16](16-incertezza.md)). Per la pioggia ha una forma
precisa.

Fino al 7 dicembre 2026 il lettore di Open-Meteo trasformava ogni ora vuota
in 0,0 mm. Un'ora vuota succede: la coda della finestra oltre l'orizzonte
del modello, un'ora che l'istanza non ha, un modello fermo. Diventata
«asciutta», poteva chiudere il cancello d'innesco delle frane su un dato
che non c'era ([#857](https://github.com/agent-engineering-studio/limen/issues/857)).

Da allora il percorso è questo:

1. **il lettore** tiene ogni valore vuoto come `None`, non come zero
   (`precipitation_mm: float | None`);
2. **l'assemblatore** passa l'ora non misurata al pacchetto di dati della
   cella invece di toglierla;
3. **il motore** (limen-core 0.17) la tiene fuori dalla somma cumulata, la
   conta nell'evento di pioggia come limite inferiore, e una finestra senza
   ore misurate non chiude il cancello d'innesco;
4. **un nodo senza nessuna ora misurata** vale quanto un nodo che non ha
   risposto: la cella ripiega sulla serie dell'area;
5. **la pioggia antecedente a 30 giorni** riporta quante ore mancano: con
   ore mancanti il totale è un minimo, non un valore.

Con dati completi niente cambia: il test
`tests/unit/test_weather_missing_hours.py` dimostra che lettore, pacchetto
e punteggio sono identici byte per byte al codice di prima. La stessa
regola vale per l'addestramento: un nodo con la pioggia tutta vuota non
scrive niente e il campione resta in attesa (readiness ML #833).

```mermaid
flowchart TD
    O["Ora vuota dalla fonte"] --> P["Lettore: None, non 0,0 mm"]
    P --> A["Assemblatore: l'ora resta, marcata non misurata"]
    A --> M["Motore: fuori dalla cumulata,<br/>evento come limite inferiore"]
    M --> G{"Finestra tutta<br/>non misurata?"}
    G -->|sì| N["Il cancello non si chiude:<br/>nessun «asciutto» inventato"]
    G -->|no| S["Punteggio sulle ore misurate"]
```

Il ramo «sì» è quello che conta: una finestra senza dato non diventa una
finestra asciutta. È la stessa regola che, a livello di motore, porta il
flag «non misurato» fino alla mappa, dove una cella non misurata ha lo
stesso grigio di una cella non valutata ([capitolo 16](16-incertezza.md)).

## Il profilo meteo: un interruttore, un controllo, un ritorno

Un'installazione nuova di Limen parla con l'API pubblica: chi non ospita
niente non deve configurare niente. Passare all'istanza propria era una
serie di indirizzi da scrivere uno per uno nel `.env`, e una riga
dimenticata lasciava, per esempio, la previsione sull'istanza e l'archivio
sull'API pubblica. La [#862](https://github.com/agent-engineering-studio/limen/issues/862)
l'ha ridotto a un interruttore solo, `OPENMETEO__PROFILE`:

| Endpoint | `autonomous` | `public` |
|---|---|---|
| previsione | istanza propria | API pubblica |
| archivio (`era5`) | istanza propria | API pubblica |
| portata (GloFAS) | istanza propria (dal bucket) | API pubblica |
| onde | istanza propria (dal bucket) | API pubblica |
| corse passate, previsioni storiche | sempre API pubblica | API pubblica |

*Fonte: `docs/runbook.md`, «Profilo meteo».* Il profilo vince sugli
indirizzi singoli; senza profilo vale il comportamento di prima, e se gli
indirizzi puntano in parte all'istanza e in parte no il profilo si legge
`mixed`.

### Il canary

Prima di passare all'istanza, `scripts/weather_profile.sh autonomous` fa un controllo
che non si fida del codice HTTP. Per ogni consumatore chiede **le sue
variabili con i suoi modelli** e conta i valori non nulli. Si chiama
*canary*, come il canarino che i minatori portavano in galleria: se smette
di cantare, si esce.

Decidono cinque sonde: lo sweep orario, la pioggia antecedente a 30 giorni,
l'archivio `era5`, GloFAS e le onde. Se una sola è vuota o fallisce, il
comando **rifiuta**, esce con 1 e non scrive niente: il meteo resta dov'era.
Due sonde si stampano ma non bloccano: la forbice dei modelli (i modelli
del confronto non sono tutti sincronizzati) e CERRA (non è sul bucket, la
prende il CDS). Se passano tutte, il comando scrive
`OPENMETEO__PROFILE=autonomous` e ricrea l'API e `limen-core`.

### Il ritorno

`scripts/weather_profile.sh public` riporta tutto sull'API pubblica **senza canary**:
tornare indietro non deve dipendere dall'istanza che si sta lasciando.
L'API pubblica resta un ripiego per un guasto, non uno stato in cui
restare: ha un tetto di 10.000 chiamate al giorno che uno sweep di tutta
Italia supera in un giro (runbook, «Profilo meteo»).

E il profilo **non commuta mai da solo**. Un'istanza che smette di
rispondere fa degradare le celle a «non misurato», non manda il traffico in
silenzio sull'API pubblica (ADR 0001, punto 4). Una mappa grigia che dice
«qui non so» è un'informazione; una mappa colorata con una fonte diversa da
quella dichiarata no.

```mermaid
stateDiagram-v2
    [*] --> public: installazione
    public --> canary: weather_profile.sh autonomous
    canary --> autonomous: cinque sonde con dati
    canary --> public: una sonda vuota, exit 1, nessuna scrittura
    autonomous --> public: weather_profile.sh public (senza canary)
    autonomous --> nonmisurato: l'istanza non risponde
    nonmisurato --> autonomous: l'istanza torna
```

Lo stato «non misurato» non è un profilo: è quello che succede alle celle
quando la fonte del profilo scelto non risponde. Il profilo resta
`autonomous`, e torna a dare dati quando l'istanza torna.

??? note "Per chi sviluppa"
    - Il canary: `limen weather-check` (`cli/weather_check.py`), regole in
      `core/weather_canary.py` (`SWITCH_GATE`, `NOT_GATED`,
      `switch_decision`). Il cancello: `limen weather-profile check`
      (`cli/weather_profile.py`). Lo script che scrive il `.env` è
      `scripts/weather_profile.sh`, l'unico che tocca `OPENMETEO__PROFILE`.
    - Con `autonomous` e `OPENMETEO__MODELS` vuoto si nomina
      `ecmwf_ifs025` (`AUTONOMOUS_MODEL` in `profile.py`): l'unico modello
      sincronizzato che porta tutte le variabili dei consumatori.
    - Installazione: `./scripts/installa.sh --meteo autonomous`; se il
      canary non passa l'installazione prosegue sull'API pubblica e lo
      dice. Dismissione dell'istanza: `docs/runbook.md`, «Profilo meteo».
    - Il profilo lo dicono `limen weather-check` in testa, `GET
      /api/weather/status` (`profile`, `public_only`) e la pagina di
      installazione.

## Quando un modello si ferma: ICON-EU dal 30 novembre 2026

Un modello meteo può smettere di essere aggiornato senza dare errore. È
successo, ed è il caso che ha insegnato a Limen a guardare la **data della
corsa**, non solo la risposta.

La sera del 7 dicembre 2026 l'audit ha contato le ore di pioggia previste
nelle 72 ore successive, a Potenza, Trieste e Bari, modello per modello
(audit #852, «Aggiornamento del 7/12 sera»):

| Modello, istanza propria | Ore non vuote su 72 |
|---|---|
| `dwd_icon_eu` (sincronizzato) | **0** |
| `icon_seamless` | 5 |
| `meteofrance_seamless`, `ecmwf_ifs025`, `gfs_seamless`, `ecmwf_aifs025_single` | 72 |

Sull'API pubblica gli stessi due modelli ICON davano 72 su 72. Il
sincronizzatore girava. Il guasto era a monte: il file `meta.json` del
bucket diceva che l'ultima corsa pubblicata di `dwd_icon_eu` era quella
delle **12 UTC del 30 novembre 2026**, mentre i modelli ECMWF, GFS,
Météo-France e ICON-2I erano alla corsa del 7 dicembre. **Open-Meteo non
pubblicava più i domini DWD sul bucket dal 30 novembre**, mentre li serviva
ancora dalla sua API.

Che cosa è successo dentro Limen:

- **lo sweep non è stato toccato**: in produzione il modello operativo è
  `ecmwf_ifs025`, corrente;
- **la forbice dei modelli** perdeva ICON senza avviso. Ora la risposta di
  `/api/cell/{id}/rain-models` dice per ogni modello chiesto se è
  disponibile e perché no (`empty`, `gappy`, `no_response`), e la scheda
  scrive «modello non disponibile» con il motivo invece di farlo sparire.

### La regola che riconosce un modello fermo

La pagina «Meteo» della SPA (`#/meteo`, [#861](https://github.com/agent-engineering-studio/limen/issues/861))
dà a ogni modello uno di quattro stati (`core/weather_intelligence.py`):

- **corrente**: la corsa è recente **e** i dati arrivano oltre adesso;
  servono entrambe le cose;
- **fermo**: la corsa è più vecchia di quattro intervalli di aggiornamento
  del modello, e mai meno di 24 ore; oppure i dati finiscono prima di
  adesso. La pagina dice «fermo dal …», con la corsa;
- **vuoto**: la fonte ha risposto, ma senza un valore del modello;
- **ignoto**: manca una delle due notizie. Non si legge mai come «in
  regola».

Le 24 ore minime vengono dalla latenza misurata: IFS esce circa 8 ore dopo
l'inizializzazione, quindi una corsa sana arriva a 14 ore di età prima che
esca la successiva (commento della regola, sulla misura del PoC #853).

### Ridondanza: misurata, non accesa

Un modello di riserva per lo sweep, quando quello operativo è vuoto, è una
**proposta**, non un pezzo che gira (audit #852, «Ridondanza per lo
sweep»):

- oggi non c'è un secondo modello sincronizzato da usare: l'altro è proprio
  ICON-EU, fermo;
- ICON-EU non porta le due bande di umidità del suolo che il componente M
  delle frane legge: un ripiego per variabile cambierebbe la formula a metà
  sweep;
- i candidati veri, correnti sul bucket il 7/12, sono GFS (`ncep_gfs025`) e
  ICON-2I di ItaliaMeteo (2,2 km sull'Italia, 65/72 ore: orizzonte corto);
- prima di accenderlo serve un backtest, perché i modelli divergono (il
  caso di Trieste: 29 contro 93 mm) e un ripiego silenzioso sposterebbe il
  motore campione.

## Gap e come chiuderli

| Gap | Che cosa manca | Issue |
|---|---|---|
| Autonomia completa non ancora dichiarata | Il gate dell'epica chiede chiusi i buchi 1–5 dell'audit e provati dal canary; fino ad allora l'epica resta aperta | [#850](https://github.com/agent-engineering-studio/limen/issues/850) |
| L'archivio non è letto dai consumatori | correttore e backtest sulle previsioni emesse usano ancora l'API pubblica | [#855](https://github.com/agent-engineering-studio/limen/issues/855), [#850](https://github.com/agent-engineering-studio/limen/issues/850) |
| API_30 vuole 30 giorni, il sync ne tiene 7 | i giorni oltre il settimo arrivano dal bucket | [#856](https://github.com/agent-engineering-studio/limen/issues/856) |
| CERRA dal CDS non provato su un file vero | la coda del CDS non l'ha consegnato nella sessione di misura | [#856](https://github.com/agent-engineering-studio/limen/issues/856) |
| Lo scarto di quantizzazione 2–7 % | confronto delle distribuzioni servizio/addestramento prima di cambiare fonte | [#712](https://github.com/agent-engineering-studio/limen/issues/712) |
| Nessun modello di riserva per lo sweep | sync di un secondo modello e backtest | [#859](https://github.com/agent-engineering-studio/limen/issues/859) |
| Ensemble non misurati | la prova #853 ha lasciato fuori `enfo` | [#827](https://github.com/agent-engineering-studio/limen/issues/827) |
| Latenza non registrata | `openmeteo.api.duration` è disegnata in Grafana, ma al 7/12 nessun codice la registrava fuori dall'archivio delle corse | [#855](https://github.com/agent-engineering-studio/limen/issues/855) |

Una proposta di open data, per chi può: un archivio pubblico delle **corse
emesse** dei modelli ad area limitata italiani (come ICON-2I), con una
licenza aperta e una retention lunga. È il dato che serve per misurare
quanto bene si poteva prevedere un evento, e oggi ogni progetto deve
conservarselo da sé.

## Per approfondire

- [ADR 0001 — Da dove prende il meteo Limen](https://github.com/agent-engineering-studio/limen/blob/main/docs/adr/0001-autonomia-meteo.md).
- [Audit dell'autonomia meteo (#852)](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/weather-autonomy-audit.md).
- [PoC Earthkit + ECMWF Open Data (#853)](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/earthkit-poc-853.md).
- [Archivio delle corse emesse (#855)](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/weather-run-archive-855.md).
- [CDS diretto: ERA5 e CERRA (#856)](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/cds-diretto-856.md).
- [Limen 90 · ML Readiness (#833)](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/limen90-ml-readiness.md).
- [Runbook, «Profilo meteo»](https://github.com/agent-engineering-studio/limen/blob/main/docs/runbook.md).
- [Open-Meteo, server e licenza](https://github.com/open-meteo/open-meteo);
  [ECMWF open data](https://www.ecmwf.int/en/forecasts/datasets/open-data);
  [Copernicus Climate Data Store](https://cds.climate.copernicus.eu).
- [Capitolo 14](14-meteorologia.md) (previsione probabilistica),
  [capitolo 16](16-incertezza.md) (dati mancanti),
  [appendice E](appendice-e-radar.md) (il radar).
