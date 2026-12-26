# Pioggia prevista e misurata per le cause degli errori (#1055)

**Obiettivo:** assegnare anche le tre cause che oggi restano a zero: meteo previsto sbagliato, soglia
o formula, evento non registrato. Sola lettura: nessun punteggio, soglia o allerta cambia.

## Che cosa si è scoperto

- **Nessuna tabella nuova.** `limen weather-archive` salva già in file le previsioni emesse, corsa per
  corsa, dalla nostra istanza meteo. Provato il 26/12 su due punti: risponde anche per la corsa del
  1° ottobre. I giorni passati si recuperano, fino a circa tre mesi.
- **Il radar pure.** `limen radar-archive` salva la pioggia misurata dalla Protezione Civile, che la
  tiene circa cinque mesi. Sul disco c'è già il periodo dal 9 giugno al 16 novembre.
- **Il lavoro notturno c'è già, ma sul Mac non riesce.** L'archivio delle previsioni finisce in errore
  ogni notte: legge `OPENMETEO__FORECAST_URL`, vuota, invece dell'indirizzo del profilo `autonomous`.
  Quello del radar è saltato perché `RADAR_ARCHIVE__CARTELLA` non è impostata.

L'istanza legge le corse passate dal bucket pubblico dei dati aperti di Open-Meteo, lo stesso da cui si
sincronizza oggi. L'API pubblica di Open-Meteo non viene mai chiamata.

## Regole, fissate prima dei casi

| Scelta | Regola |
|---|---|
| Finestra | il giorno italiano dell'evento o dell'avviso, dalle 00 alle 24 |
| Pioggia prevista | somma sul giorno, dall'ultima corsa che Limen poteva avere: iniziata almeno 9 ore prima della previsione salvata. Senza l'ora della previsione, niente |
| Pioggia misurata | somma sul giorno del radar corretto con i pluviometri |
| Punto | il centro del comune, con il nodo meteo più vicino |
| Evento | il comune con più pioggia misurata fra quelli dell'evento; prevista e misurata dello stesso comune |
| Zona in avviso | lo stesso, ma solo fra i comuni in avviso |
| Ore mancanti | anche una sola ora senza dato rende il totale «non si sa», mai zero |

Le soglie restano quelle di `config/cause_disaccordi.yaml`: il doppio, 20 mm in più, 20 mm.

## Lavoro

1. **Lettura pura** in `core/cause_disaccordi.py`: dalle serie orarie al totale del giorno, e la scelta
   del comune. Test: ora mancante, cambio dell'ora legale, corsa troppo recente, parità.
2. **`limen disagreements`** legge i due archivi e passa le piogge alla regola. Un archivio assente
   lascia «non si può dire», e il rapporto dice quanti casi hanno la pioggia e quanti no.
3. **Riempimento** con il lavoro notturno che esiste: `cli/weather_archive.py` prende l'indirizzo dal
   profilo e continua a rifiutare l'API pubblica (test per entrambi); nel `.env` del Mac
   `RADAR_ARCHIVE__CARTELLA` punta all'archivio su CrucialHD. Nessun lavoro programmato nuovo.
   `RADAR_ARCHIVE__FRANE` resta spento: cambierebbe i punteggi.
4. **Primo recupero** a mano: previsioni dal 24/12 e radar dal 16/11.

Una PR, con gate completo e `invariant-reviewer`. Nessuna migrazione.

## Limiti da scrivere nel rapporto

- L'archivio ha il modello ECMWF a 0,25°, circa 25 km. Il motore sul Mac usa `ecmwf_ifs025`, ma nei suoi nodi e
  nella corsa disponibile in quel momento: il numero può differire da quello visto da Limen.
- Per le frane e i fiumi conta anche la pioggia dei giorni prima, che questa regola non guarda.
- Il centro di un comune grande può non vedere il temporale che ha colpito un'altra parte.
- La previsione a +24 ore di Limen guarda un'ora sola, qui si somma tutto il giorno.

## Costi

Radar: circa 14 MB al giorno, circa 5 GB l'anno. Previsioni: circa 0,1 GB l'anno. CrucialHD ha 276 GB
liberi.
