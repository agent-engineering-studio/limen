# Verifica della SPA nel browser — dicembre 2026

Residuo dell'epica #848 (chiusa, il resto è in #884): i cancelli **G0**
(baseline documentata con screenshot reali), **G1** (desktop, tablet e mobile,
tema chiaro e scuro, tastiera, fuoco, IT/EN, deep link) e **G5** (verifica nel
browser e misure prestazionali). Questo documento dice cosa è stato guardato,
cosa è uscito e cosa non si è potuto verificare. **Non corregge niente**: i
difetti sono elencati come cose da fare, ognuno con la rotta in cui si vede.

## Come è stata fatta

- **Istanza**: la produzione locale dietro il proxy, `https://localhost`
  (certificato autofirmato, SPA servita da `limen-frontend-static`, bundle
  `assets/index-DpHHtnc_.js`), giovedì 11 dicembre 2026 tra le 11:15 e le
  11:45 UTC circa. I dati sono quelli di quel momento: una giornata calma,
  con l'ultima corsa delle previsioni alle 08:21 UTC.
- **Strumento**: Playwright 1.49.0 (Chromium 131) nel container
  `mcr.microsoft.com/playwright:v1.49.0-noble`, uno solo alla volta, `--rm`,
  `--network host`; axe-core 4.10 tramite `@axe-core/playwright`.
- **Script**: [`frontend/e2e/verifica-ui.mjs`](../frontend/e2e/verifica-ui.mjs),
  in un pacchetto npm a parte (`frontend/e2e/package.json`): non tocca le
  dipendenze della SPA né `npm test`. Il comando per rifarla è in testa allo
  script; i JSON grezzi finiscono in `frontend/e2e/risultati/` (non
  versionati).
- **Tema e lingua** sono impostati come li sceglie chi guarda: `limen-tema`
  e `limen.lingua` nel `localStorage` prima del caricamento, più `?lang=` nel
  link. Lo script ha controllato su ogni scatto che `<html lang>` e
  `data-mantine-color-scheme` fossero quelli chiesti: 40 su 40.
- **Attesa**: 15 s dopo l'evento `load` (la mappa chiede tile di continuo e
  `networkidle` non arriva mai), 20 s per la scheda cella, 30 s per i tre
  livelli per cella. Con 7 s, in una prima passata, atlante, laboratorio e
  salute delle sorgenti erano ancora «Caricamento…».

## Galleria (G0/G1)

42 immagini JPEG (qualità 72, 3,6 MB in tutto) in
[`images/ui-verifica-2026-12/`](./images/ui-verifica-2026-12/). Desktop
1440×900, tablet 768×1024, mobile 390×844.

| Rotta | Desktop scuro | Desktop chiaro | Tablet scuro | Tablet chiaro | Mobile scuro | Mobile chiaro |
|---|---|---|---|---|---|---|
| Home `#/` | [scuro](./images/ui-verifica-2026-12/home-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/home-desktop-chiaro.jpg) | | | | |
| Mappa `#/dashboard` | [scuro](./images/ui-verifica-2026-12/dashboard-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/dashboard-desktop-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/dashboard-tablet-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/dashboard-tablet-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/dashboard-mobile-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/dashboard-mobile-chiaro.jpg) |
| Scheda cella (clic sulla mappa) | [scuro](./images/ui-verifica-2026-12/cella-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/cella-desktop-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/cella-tablet-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/cella-tablet-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/cella-mobile-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/cella-mobile-chiaro.jpg) |
| Confronto `?confronta=landslide@now\|flood@+24` | [scuro](./images/ui-verifica-2026-12/confronto-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/confronto-desktop-chiaro.jpg) | | | | |
| Livello rarità della pioggia | [scuro](./images/ui-verifica-2026-12/livello-rarita-desktop-scuro.jpg) | | | | | |
| Livello quota sul fondo valle | [scuro](./images/ui-verifica-2026-12/livello-fondo-valle-desktop-scuro.jpg) | | | | | |
| Livello copertura dei dati | [scuro](./images/ui-verifica-2026-12/livello-copertura-desktop-scuro.jpg) | | | | | |
| Fonti `#/fonti` | [scuro](./images/ui-verifica-2026-12/fonti-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/fonti-desktop-chiaro.jpg) | | | | |
| Laboratorio `#/lab` | [scuro](./images/ui-verifica-2026-12/lab-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/lab-desktop-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/lab-tablet-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/lab-tablet-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/lab-mobile-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/lab-mobile-chiaro.jpg) |
| Atlante `#/atlante` | [scuro](./images/ui-verifica-2026-12/atlante-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/atlante-desktop-chiaro.jpg) | | | | |
| Meteo `#/meteo` | [scuro](./images/ui-verifica-2026-12/meteo-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/meteo-desktop-chiaro.jpg) | | | | |
| Workspace `#/workspace` | [scuro](./images/ui-verifica-2026-12/workspace-desktop-scuro.jpg) | | | | | |
| Dossier `#/workspace/dossier/072006` | [scuro](./images/ui-verifica-2026-12/dossier-desktop-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/dossier-desktop-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/dossier-tablet-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/dossier-tablet-chiaro.jpg) | [scuro](./images/ui-verifica-2026-12/dossier-mobile-scuro.jpg) | [chiaro](./images/ui-verifica-2026-12/dossier-mobile-chiaro.jpg) |

In inglese (desktop scuro): [mappa](./images/ui-verifica-2026-12/dashboard-desktop-scuro-en.jpg),
[laboratorio](./images/ui-verifica-2026-12/lab-desktop-scuro-en.jpg).
Fuoco sul campo di ricerca: [desktop](./images/ui-verifica-2026-12/fuoco-ricerca-desktop-scuro.jpg),
[mobile](./images/ui-verifica-2026-12/fuoco-ricerca-mobile-scuro.jpg).

Il workspace è aperto con tre comuni fissati (Bari 072006, Potenza 076063,
Genova 010025) scritti in `limen.workspace` prima del caricamento: senza, la
pagina è vuota.

### Cosa si vede negli scatti

Funziona:

- **Deep link**: tutte le rotte provate aprono la pagina giusta con lo stato
  del link — pericolo (`hazard=`), soglia (`soglia=0`), centro e zoom
  (`centro=…&z=…`), livelli (`livelli=`), confronto (`confronta=`), dossier
  per codice ISTAT, lingua (`lang=en`). Tutte le navigazioni hanno risposto
  200.
- **Scheda cella**: il clic al centro della mappa (Basilicata, zoom 10,
  frana, `soglia=0`) apre la scheda della cella `it-basilicata|80|41` (Frana
  0,28 «Basso», scomposizione S/M/E/F/H/K, «non misurato» per H) su desktop e
  mobile. Sul tablet, quattro secondi dopo il clic, la scheda era ancora
  «caricamento…» in entrambi i temi.
- **Classi invariate**: la scheda mostra classe e punteggio, e la componente
  H appare come «non misurato», non come zero.
- **IT/EN**: testata, pannello, laboratorio e timeline sono tradotti (anche le
  lettere dei pericoli: L/F/W in inglese, F/A/I in italiano).
- **Tema**: chiaro e scuro cambiano testata, pannelli e pagine; il fondo della
  mappa resta scuro in tutti e due i temi (scelta coerente con la palette
  verificata sul fondo scuro, non un difetto).
- **Avvertenze**: «Pericolo stimato, non allerta ufficiale» è nella testata
  della mappa a ogni viewport; il dossier ha l'avvertenza in testa.

Difetti visibili (da correggere, non corretti qui):

1. **Controlli della mappa sovrapposti a un avviso** (desktop e tablet, con
   un livello acceso o con la scheda aperta): un riquadro ambrato («… le
   celle colorate mancano, non sono assenti perché il rischio è nullo») sta
   sotto la fila 2D/Rilievo/3D · Confronta · Solo sopra soglia e resta
   illeggibile ([cella tablet](./images/ui-verifica-2026-12/cella-tablet-scuro.jpg),
   [fondo valle](./images/ui-verifica-2026-12/livello-fondo-valle-desktop-scuro.jpg)).
2. **Confronto**: il bottone «Confronta» copre il selettore «Momento» della
   mappa B ([scuro](./images/ui-verifica-2026-12/confronto-desktop-scuro.jpg)).
   Il pannello di sinistra resta su «Tutti i pericoli» mentre le due mappe
   mostrano frana e allagamento.
3. **Testata a 1440 px**: su atlante, workspace e dossier, dove l'etichetta
   della voce attiva è lunga («Analisi · Workspace territoriale»), il
   selettore del tema esce dal bordo destro ed è tagliato
   ([atlante](./images/ui-verifica-2026-12/atlante-desktop-scuro.jpg),
   [dossier](./images/ui-verifica-2026-12/dossier-desktop-scuro.jpg)).
4. **Timeline su mobile**: la data della corsa va a capo parola per parola
   in una colonna stretta e «Copia link» è tagliato al bordo
   ([mobile](./images/ui-verifica-2026-12/dashboard-mobile-scuro.jpg)).
5. **Piè della mappa**: la riga delle attribuzioni (con l'avviso Copernicus
   CEMS e quello ECMWF) passa sotto la legenda e la timeline ed è leggibile
   solo a pezzi su tutte le viewport. L'avviso è nel DOM, ma la licenza
   chiede che si legga: va controllato che resti visibile.
6. **Atlante**: i due `<select>` (Periodo, Pericolo) sono quelli nativi del
   browser, chiari anche nel tema scuro.
7. **Avvisi previsionali**: le regioni compaiono come identificativi in
   minuscolo («sardegna», «valle d aosta») invece del nome, in italiano e in
   inglese.
8. **Stati che non arrivano**: dopo 15 s restavano vuoti «Ultimo calcolo —»
   e i valori dei tre pericoli nella fascia («Frana …»), lo scheletro del
   quadro nazionale nel pannello, «Caricamento…» in testa al laboratorio (a
   ogni viewport e in inglese) e «Lettura delle sorgenti…» in `#/fonti`. La
   causa misurata è il server, non la SPA: vedi «Prestazioni».
9. **Laboratorio**: le decisioni su tutti i pericoli insieme hanno il titolo
   «Una prova sulle tutti i pericoli già accadute»: la frase è costruita per
   un pericolo solo ([tablet](./images/ui-verifica-2026-12/lab-tablet-scuro.jpg)).

## Livelli nuovi: rarità della pioggia, quota sul fondo valle, copertura

Accesi da link alla scala in cui esistono (zoom 8,5–9 sulla Basilicata),
**nessuno dei tre si è disegnato in modo leggibile** dopo 30 s: si vede solo
il fondo, con una striscia della rarità al bordo destro
([rarità](./images/ui-verifica-2026-12/livello-rarita-desktop-scuro.jpg),
[fondo valle](./images/ui-verifica-2026-12/livello-fondo-valle-desktop-scuro.jpg),
[copertura](./images/ui-verifica-2026-12/livello-copertura-desktop-scuro.jpg)).
Non è un livello vuoto: chieste a mano, le tile hanno dati
(`data_coverage_at`, `valley_height_at`, `rain_rarity_at` a z9: 188–200 KB
l'una, in 2,5–8,4 s). Con il browser che le chiede tutte insieme, nel log
della pagina:

- le tile dei livelli e di `risk_at`/`v_comune_tiles` arrivano in 6–12 s,
  poi una raffica di **HTTP 500** alle 12,3 s;
- `pg_tileserv` registra `Timeout: deadline exceeded on
  public.valley_height_at/8/138/95.pbf` (scadenza di 10 s del tile server);
- a z8 una tile di `valley_height_at` pesa fino a 716 KB.

Quindi il difetto è la **lentezza delle funzioni delle tile sotto carico
concorrente** (più il loro peso), non il disegno della SPA. Che i colori dei
tre livelli siano giusti **non si è potuto verificare**.

## Accessibilità (axe-core, WCAG 2.2 AA)

29 scansioni: le 13 rotte su desktop nei due temi, più mappa, laboratorio e
dossier su mobile scuro. Regole `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`,
`wcag22aa`. axe trova solo ciò che si controlla in automatico: non sostituisce
una prova con lettore di schermo, che non è stata fatta.

Per impatto: **0 critical, 32 serious** (coppie regola × scansione), 0
moderate, 0 minor. Senza violazioni: home, laboratorio, atlante, workspace e
dossier in entrambi i temi, laboratorio e dossier su mobile.

| Regola | Impatto | Nodi | Dove | Cosa |
|---|---|---|---|---|
| `color-contrast` | serious | 958 | mappa (tutte le varianti) solo nel tema **chiaro** | testo `dimmed` di Mantine `#868e96` su bianco (3,32:1) e sul riquadro avvisi `#f6ede6` (2,87:1), 12 px; serve 4,5:1. Quasi tutti i nodi sono le righe dei «Comuni più esposti» (444 nodi con l'elenco caricato) |
| `nested-interactive` | serious | 12 | mappa (tutte le varianti, entrambi i temi, anche mobile) | «Solo sopra soglia» è un bottone che contiene lo `Switch` di Mantine con `tabIndex=-1` e `aria-hidden` (`App.tsx`): un controllo dentro un controllo |
| `target-size` | serious | 10 | scheda cella, confronto, livelli; su mobile anche il play della timeline | il bottone attribuzioni di MapLibre (24×16,8 px, coperto in parte) e `.timeline-play` su mobile sotto i 24×24 px |
| `scrollable-region-focusable` | serious | 4 | `#/fonti`, `#/meteo` | `.salute-tabella` scorre in orizzontale ma non si raggiunge da tastiera |

Una scansione (mappa, mobile scuro) ha dato `document-title` e
`html-has-lang`: rifatta due volte a mano con gli stessi parametri, ha dato
invece `nested-interactive` e `target-size` (`.timeline-play`), con titolo
«Limen — rischio frane» e `lang="it"`. La prima è stata presa a documento non
ancora pronto e non conta.

## Tastiera e fuoco

Giro di 30 Tab dall'inizio della pagina su mappa, laboratorio, fonti e
dossier (desktop) e sulla mappa (mobile), tema scuro, registrando l'elemento
con il fuoco, `:focus-visible` e l'indicatore calcolato.

Funziona:

- il **primo Tab** è «Salta al contenuto», visibile (contorno 2 px), su tutte
  le rotte;
- l'ordine segue la pagina: logo → tre modalità del menu → ricerca → IT/EN →
  tema → fascia dei pericoli → pannello → mappa → controlli della mappa →
  timeline. Sulla mappa desktop il canvas arriva al 25° Tab, «Confronta» e
  «Solo sopra soglia» al 29° e al 30° (il giro si ferma lì, «Livelli» viene
  dopo); su mobile il menu è il
  3° Tab e la timeline è raggiungibile (scadenze, aiuto, «Copia link»);
- bottoni e link mostrano un contorno da 1–2 px; ogni scadenza della
  timeline ha un nome che dice data e ore dopo la corsa.

Difetti:

1. **Il campo di ricerca della testata non mostra il fuoco**: niente
   contorno né ombra sull'input né sul contenitore, e nello
   [scatto](./images/ui-verifica-2026-12/fuoco-ricerca-desktop-scuro.jpg) non
   si distingue da quello senza fuoco (WCAG 2.4.7).
2. **Segmented control** (2D/Rilievo/3D, Adesso/Fra 72 h): il fuoco va su
   radio di dimensione zero; se l'etichetta mostri il fuoco non è stato
   verificato a occhio.
3. **Iframe «Buy Me a Coffee»**: in fondo a dossier e laboratorio il Tab
   entra nell'iframe del widget, senza indicatore visibile.
4. Il canvas della mappa (`role=region`, «Map») prende il fuoco ma il nome
   resta quello inglese di MapLibre anche in italiano.

## Prestazioni (G5)

Desktop 1440×900, tema scuro, cache del browser disattivata e contesto nuovo
a ogni giro, tre giri per rotta, mediana. TTFB, DOMContentLoaded e `load` da
Navigation Timing; LCP dal `PerformanceObserver` bufferizzato; byte
trasferiti (compressi) e richieste da CDP `Network.loadingFinished`, contati
fino a 15 s dopo `load`. Rete: il loopback della stessa macchina, quindi
senza latenza di rete vera.

| Rotta | TTFB | DCL | load | LCP (mediana; 3 giri) | Elemento LCP | Trasferiti | Richieste |
|---|---|---|---|---|---|---|---|
| `#/` | 10 ms | 606 ms | 606 ms | 919 ms (1224, 919, 697) | `h1` | 1118 KB | 15 |
| `#/dashboard` | 16 ms | 541 ms | 541 ms | 1184 ms (1522, 1026, 1184) | testo | 1600 KB | 40 |
| `#/fonti` | 16 ms | 538 ms | 538 ms | 848 ms (848, 717, 994) | `p` | 1105 KB | 26 |
| `#/lab` | 14 ms | 431 ms | 437 ms | **4181 ms** (4190, 4181, 3979) | `p` | 1160 KB | 18 |
| `#/atlante` | 35 ms | 404 ms | 405 ms | 560 ms (560, 492, 624) | `p` | 1650 KB | 15 |
| `#/meteo` | 9 ms | 478 ms | 482 ms | 575 ms (575, 740, 546) | `p` | 1090 KB | 15 |
| `#/workspace/dossier/072006` | 12 ms | 399 ms | 399 ms | 1736 ms (1736, 1912, 830) | `p` | 1662 KB | 25 |

- Il pavimento di ogni rotta è il **bundle unico**: `index-DpHHtnc_.js`,
  772 KB compressi, più 78 KB di CSS. Tutte le rotte lo scaricano intero:
  non c'è divisione per rotta.
- Il laboratorio è l'unica rotta con LCP sopra i 2,5 s: il testo più grande
  arriva dopo la risposta della sua API.
- I byte della mappa crescono dopo i 15 s contati qui, perché le tile
  continuano ad arrivare.
- Lentezza lato server vista durante la verifica (log del proxy):
  `GET /api/comuni?limit=30` ha impiegato 14–24 s ed è stato interrotto
  («aborting with incomplete response»); `GET /api/report/national?hazard=flood`
  ha risposto 500 una volta (errore in console sulla mappa). È ciò che
  lascia vuoti quadro nazionale, «Ultimo calcolo» e i valori della fascia.

**Prima/dopo**: questa è la sola misura. Una misura «prima» sullo stesso
ambiente non esiste (i lavori dell'epica #848 sono già in produzione), quindi
questi numeri sono la **base** per il prossimo confronto: rifare lo script
sulla stessa macchina dopo una modifica e confrontare tabella con tabella.
Durante la misura girava la produzione intera (sweep, laboratorio, Open-Meteo):
i tempi dell'API ne risentono, quelli della SPA statica poco.

## Cosa non è stato verificato

- I colori dei tre livelli per cella (vedi sopra: tile in timeout).
- Tablet e mobile di fonti, atlante, meteo, workspace e confronto: solo
  desktop.
- Il tema chiaro dei tre livelli e del workspace; l'inglese oltre mappa e
  laboratorio.
- La modalità 3D e il rilievo; la scheda cella con un pericolo sopra soglia
  (giornata calma: la cella cliccata è «Basso»).
- Lettori di schermo, zoom del testo al 200 %, `prefers-reduced-motion`.
- Firefox e Safari: solo Chromium.
- L'esportazione del dossier (PDF, CSV, GeoJSON): i bottoni ci sono, i file
  non sono stati scaricati.

## Da fare (in ordine di peso)

1. Tile dei livelli per cella in timeout (`pg_tileserv` a 10 s, 500 sotto
   carico): funzioni più leggere o cache delle tile statiche
   (`valley_height_at`, `data_coverage_at` cambiano solo col bootstrap).
2. `/api/comuni?limit=30` da 14–24 s e il 500 di `/api/report/national` per
   l'alluvione.
3. Contrasto del testo `dimmed` nel tema chiaro (≥ 4,5:1).
4. Indicatore di fuoco sul campo di ricerca.
5. «Solo sopra soglia» senza controllo annidato; target da 24 px per
   attribuzioni e play della timeline; `.salute-tabella` raggiungibile da
   tastiera (`tabIndex=0` con un nome).
6. Sovrapposizioni: avviso sotto i controlli della mappa, «Confronta» sopra
   il selettore della mappa B, selettore del tema tagliato a 1440 px,
   timeline su mobile, riga delle attribuzioni coperta.
7. Nomi delle regioni negli avvisi previsionali; `<select>` dell'atlante nel
   tema scuro; nome italiano della regione della mappa; titolo delle
   decisioni del laboratorio su tutti i pericoli.
8. Bundle diviso per rotta (oggi 772 KB compressi per ogni pagina).

## Correzioni (branch `fix/ui-a11y-layout`)

Rifatte con lo stesso strumento (Playwright 1.49, axe-core 4.10, regole
`wcag2a`…`wcag22aa`) su 13 viste — mappa desktop nei due temi, tablet con la
scheda cella, mobile, confronto, livello fondo valle, atlante, workspace,
dossier, fonti, meteo chiaro, laboratorio — l'11 dicembre 2026. «Prima» è la
produzione (`https://localhost`); «dopo» è il build del branch servito al
posto di `index.html` e `/assets/*`, con API e tile della stessa produzione.

| Punto | Prima | Dopo | Come |
|---|---|---|---|
| 3. `color-contrast` del `dimmed` nel tema chiaro | 2 e 79 nodi (`.prev-stato`, 2,87:1) | 0 | `--mantine-color-dimmed` = `--muted` nel tema chiaro (`cssVariablesResolver`, `lib/theme.ts`): 6,8:1 su bianco, 5,9:1 sul riquadro ambrato |
| 4. Fuoco sul campo di ricerca | nessun indicatore | contorno 2 px accento | il bordo passa da `--input-bd`, più `:focus-visible` |
| 5. `nested-interactive` «Solo sopra soglia» | 1 per ogni vista mappa | 0 | uno `Switch` con la sua etichetta (`role="switch"`), nessun bottone intorno |
| 5. `target-size` attribuzioni e play | 1 per vista (attribuzioni coperte; play 14×40 su mobile) | 0 | pila in basso sopra le attribuzioni, play `flex: none`, «?» a 24 px |
| 5. `scrollable-region-focusable` `.salute-tabella` | 1 (`#/meteo`) | 0 | `tabIndex=0`, `role="region"`, nome dal titolo della sezione (anche fonti e atlante) |
| Tastiera: segmented control, mappa «Map», iframe Buy Me a Coffee | fuoco non verificato; canvas «Map»; iframe chiuso raggiungibile | contorno 2 px sull'etichetta; canvas «Mappa»; iframe chiuso nascosto, aperto con contorno | `locale` di MapLibre in italiano (`LOCALE_MAPPA`) |
| 6. Avviso sotto i controlli della mappa | sotto la pila (z-index) | sotto la pila, fondo pieno | `top: var(--ispettore-top)` |
| 6. «Confronta» sopra il selettore della mappa B | coperto | la testa di B scende sotto la pila | |
| 6. Selettore del tema tagliato a 1440 px | tagliato | intero | la ricerca cede spazio (`flex: 0 1 280px`) |
| 6. Timeline su mobile | data parola per parola, «Copia link» tagliato | due righe: corsa e azioni, play e scadenze | griglia sotto i 900 px |
| 6. Attribuzioni (Copernicus) coperte | leggibili a pezzi | leggibili intere, anche nel confronto e sopra il foglio dei comuni | l'altezza delle attribuzioni è misurata (`--map-attrib-h`) e legenda, timeline e legenda del confronto salgono di tanto |
| 7. Regioni come identificativi | «valle d aosta» | «Valle d'Aosta» | nome da `/api/aoi` (`lib/aoi-nomi.ts`), anche in classifica e quadro nazionale |
| 7. `<select>` dell'atlante chiari nel tema scuro | chiari | colori del tema | |
| 7. Titolo del laboratorio | «Una prova sulle tutti i pericoli» | «Una prova sugli eventi già accaduti»; «sugli incendi già accaduti» | frase intera per pericolo |

Restano:

- **Nuovo, dal giro «dopo»**: nel tema chiaro i numeri della classifica dei
  comuni colorati con la classe (`RISK_TEXT_BY_LEVEL`, arancio `#f58a30` su
  bianco, 2,45:1, 5 nodi) quando un comune è in classe Alta. I colori di testo
  sono tarati sul fondo scuro; servono varianti per il tema chiaro senza
  toccare la scala della mappa.
- I punti 1, 2 e 8 (tile in timeout, API lente, bundle unico) e il punto 8
  dei difetti visibili (stati che non arrivano): lato server o di build, fuori
  da questo giro.
- La testata del livello attivo e la legenda sulla mappa desktop restano
  strette quando la nota è lunga (la testata ora si ferma prima della colonna
  dello zoom).
- Lettori di schermo, zoom al 200 %, Firefox e Safari: non provati.
