# Limen

**Dove, in Italia, il terreno può franare, l'acqua salire o il bosco bruciare, adesso e nelle prossime 72 ore?**

[English](./README.md)

<a href="https://agentengineering.it/limen/"><img src="docs/images/open-map.it.svg" alt="Apri la mappa" height="52"></a>

Limen guarda l'Italia un chilometro quadrato alla volta e stima quanto ogni quadrato è esposto a frane, allagamenti e incendi. Usa dati pubblici e formule scritte, quindi ogni numero si può spiegare: clicchi un quadrato e vedi se è stata la pioggia, la pendenza o il fiume.

<img src="docs/images/screenshots/map-italy.it.webp" alt="La mappa pubblica: tutta l'Italia colorata per pericolo di frana stimato, un colore per regione" width="100%">

L'allerta ufficiale dà un colore a un'intera zona, spesso decine di comuni. Limen prova a dire dove dentro la zona, perché, e cosa arriva dopo.

<img src="docs/images/screenshots/map-flood-forecast.it.webp" alt="Ingrandimento sulla Toscana nord-occidentale: le celle da 1 km dove l'allagamento stimato fra 72 ore supera la soglia" width="100%">

La mappa pubblica mostra una fotografia dei dati, con la sua data. Accanto, lo stesso sito spiega come funzionano i calcoli, quali dati servono, dove si prendono e come installare Limen sul proprio computer.

<img src="docs/images/screenshots/wiki.it.webp" alt="La wiki: da dove cominciare per cittadini, tecnici comunali e sviluppatori" width="100%">

## Usarlo sul tuo computer

Serve un Mac o un computer Linux, con almeno 80 GB liberi. Limen è gratuito e parte senza chiavi.

**1. Installa.** Scegli le regioni che ti interessano. Su un Mac:

```sh
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
./scripts/installa.sh --disco interno --regioni puglia,basilicata --meteo autonomous
```

Per tenere i dati su un disco esterno scrivi `--disco /Volumes/NOME`; su Linux togli `--disco interno`. La prima volta scarica molti dati: può durare ore.

**2. Apri la mappa.** Alla fine l'installazione stampa l'indirizzo, di solito `https://localhost`. Scegli frane, allagamenti o incendi, cerca un comune, clicca un quadrato per sapere perché ha quel colore.

**3. Fai domande a Claude.** Con [Claude Code](https://code.claude.com/docs) sullo stesso computer:

```sh
claude mcp add --scope user --transport http limen http://127.0.0.1:8766/mcp
```

Poi chiedi, per esempio: «Con Limen, com'è la situazione a Potenza oggi?» oppure «Quali comuni della Puglia sono più a rischio, e perché?». Claude legge i dati e non può cambiare i punteggi.

Il server per Claude parte con il resto. Per controllare il collegamento scrivi `/mcp` dentro Claude Code. Per accendere e spegnere tutto:

| | Accendi | Spegni |
|---|---|---|
| Mac | `scripts/mac.sh avvia` | `scripts/mac.sh ferma` |
| Linux | `make up` | `make down` |

Claude legge soltanto. I pochi strumenti che avviano un calcolo o salvano qualcosa sono spenti finché non scrivi `MCP_ADMIN_TOKEN` nel `.env`. I dettagli sono nella [guida all'installazione](./docs/guida/installare.md) e nella [guida per Claude](./docs/claude-mcp.md).

## La documentazione

Tutta la documentazione, divisa per domanda, è nella [wiki di Limen](./docs/README.md).

## Il collaudo

Prima di chiamarla «prima versione», Limen passa undici prove: installazione da zero, dati, mappa, risposte a Claude, guasti, ripristino e sicurezza. Le prove, i criteri e i risultati sono in [Il collaudo](./docs/collaudo.md).

## Account gratuiti per i dati

Limen parte senza chiavi. Alcuni dati Copernicus e NASA sono aperti e gratuiti, ma si scaricano solo con un account. Le credenziali vanno nel file `.env`, mai in una chat o nel repository.

| Dati | Iscrizione | Variabili nel `.env` |
|---|---|---|
| Portata dei fiumi (GloFAS) | [Copernicus EWDS](https://ewds.climate.copernicus.eu/how-to-api) | `COPERNICUS__EWDS_KEY` |
| Fuochi visti dai satelliti | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/api/map_key/) | `FIRMS_MAP_KEY` |
| Suolo impermeabilizzato (allagamenti in città) | [WEkEO](https://wekeo.copernicus.eu/register) | `WEKEO__USERNAME`, `WEKEO__PASSWORD` |
| Immagini Sentinel (facoltative, per ora solo per le misure) | [Copernicus Data Space](https://dataspace.copernicus.eu/) | un file, indicato da `LIMEN_CDSE_SECRET_FILE` |

Per WEkEO: compila il modulo, conferma con il link che arriva per email, poi scrivi nome utente e password nel `.env`, la password tra apici singoli. Sul sito di WEkEO accetta anche la licenza dei dati Copernicus sul suolo: senza, lo scarico viene rifiutato.

## I dati di Copernicus

Una parte importante dei dati viene da [Copernicus](https://eu-space.europa.eu/), il programma dell'Unione europea che osserva la Terra: la portata dei fiumi, le aree bruciate, le mappe delle alluvioni passate, l'uso del suolo, la pioggia storica. Il programma è gestito dalla Commissione europea; i marchi Copernicus appartengono all'Unione europea. Limen è un progetto indipendente: usare questi dati non vuol dire che l'Unione europea lo approvi.

Limen aiuta a decidere. I suoi risultati sono stime, **non allerte ufficiali della Protezione Civile**.

Contiene informazioni modificate del Copernicus Emergency Management Service, 2026. Mappa © OpenStreetMap contributors. Tutte le fonti e le licenze sono nel [manuale](./docs/manuale.md#licenze-e-attribuzioni). Il codice è rilasciato con licenza [EUPL-1.2](./LICENSE).
