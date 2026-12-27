# Analisi satellitare su richiesta: parità delle immagini, due casi veri, prova di spegnimento

27 dicembre 2026. Issue #1052, criteri SC-001, SC-002 e SC-003 della specifica
`docs/superpowers/specs/2026-12-27-satellite-on-request-design.md`.

**In breve:** le nostre immagini valgono quanto quelle con cui i modelli sono stati misurati;
un'analisi vera dura poco più di un minuto e usa al massimo 4,2 GB; a servizio spento il resto di
Limen lavora come sempre. Il modello resta una stima: gli eventi piccoli gli sfuggono spesso.

## Due casi veri, avviati dagli strumenti MCP

| | Alluvione | Incendio |
|---|---|---|
| Comune | Conselice (RA) | Sutera (CL) |
| Evento | 17 maggio 2023 | 4 ottobre 2026 |
| Area analizzata | 163,8 km² | 104,9 km² |
| Area visibile | 100% | 57,9% |
| Immagine «dopo» | radar, 22 maggio (121 ore) | ottica, 13 ottobre (216 ore) |
| **Stima del modello** | **29,37 km²** | **1,54 km²** |
| Riferimento | 18,8 km² (17 maggio) e 25,7 km² (18 maggio), Copernicus EMS EMSR664 | 2,50 km², perimetro EFFIS |
| Durata | 76 s | 70 s |
| Unità Copernicus prenotate / contate | 85,4 / 64,6 | 111,8 / 93,5 |

Il limite è di 15 minuti e 8 GB. Il picco di memoria dopo le due analisi è di 4,2 GB; a riposo il
servizio usa 61 MB.

I riferimenti dicono se l'ordine di grandezza è giusto, non misurano l'accuratezza: le date sono
diverse, i chilometri EMS sono la somma dei poligoni nel riquadro analizzato, e dell'incendio non
sappiamo quanta parte del perimetro fosse sotto le nubi. L'accuratezza è quella della tabella qui
sotto.

Un terzo caso, Sant'Agata sul Santerno (RA), stesso evento: 0,24 km² su 26,2, con l'immagine cinque
giorni dopo l'acqua. Una stima piccola lontano dall'evento non dice quanta acqua c'era.

## Prova di spegnimento

| Passo | Che cosa è successo |
|---|---|
| Acceso | l'analisi parte; una seconda richiesta è rifiutata: «un'altra analisi è in corso» |
| Fermato a metà | l'esito è `not_run`, motivo `service_off`, nessun km²; una richiesta nuova non parte e non prenota unità |
| Riacceso | l'analisi di prima risulta `interrupted`; la stessa richiesta riparte e finisce in 22 secondi, senza riparazioni a mano |
| Ciclo orario a servizio fermo | quello delle 18:45 è finito in 2 minuti e 41 secondi, come gli altri della giornata: 20 regioni e 3 pericoli, 61 lavori su 61 riusciti, 937.650 celle, allerte ricalcolate per tutti i 7.901 Comuni, nessun errore nei registri |

Un Comune oltre i 400 km² è rifiutato con il limite scritto: «564 km² asked, at most 400».

## Parità delle immagini (SC-001)

I modelli erano stati misurati su immagini preparate da altri. Qui le stesse tessere sono chieste di
nuovo al Copernicus Data Space e passate allo stesso modello. Il punteggio è il CSI: 1 è perfetto, 0
nessuna sovrapposizione. Si passa se il nostro è al massimo 0,05 sotto il riferimento. Le regole
erano scritte nel piano prima di ogni punteggio.

**Il primo giro ha bocciato le alluvioni** (0,285 contro 0,757) per un difetto nostro: dove l'acqua è
ferma il radar corretto dal rumore scende a zero, e la nostra codifica lo scriveva come «senza dato»,
che il modello legge come il valore più luminoso. Corretto il difetto, il giudizio è passato a cinque
eventi mai visti, senza un terzo tentativo.

### Alluvioni, cinque eventi nuovi (decidono)

| Evento | Tessere | Nostre immagini | Riferimento |
|---|---|---|---|
| EMSR556 | 3 | 0,481 | 0,221 |
| EMSR849 | 4 | 0,713 | 0,688 |
| EMSR860 | 4 | 0,638 | 0,624 |
| EMSR861 | 4 | 0,509 | 0,497 |
| EMSR867 | 4 | 0,000 | 0,000 |
| **Tutte insieme** | 19 | **0,426** | **0,338** |

Tessere escluse: 0.

### Alluvioni, i primi cinque eventi, rifatti

| Evento | Tessere | Nostre immagini | Riferimento |
|---|---|---|---|
| EMSR838 | 4 | 0,801 | 0,745 |
| EMSR845 | 4 | 0,639 | 0,566 |
| EMSR848 | 4 | 0,897 | 0,879 |
| EMSR864 | 4 | 0,627 | 0,653 |
| EMSR866 | 4 | 0,645 | 0,621 |
| **Tutte insieme** | 20 | **0,788** | **0,757** |

Tessere escluse: 0.

### Alluvioni, primo giro (bocciato)

| Evento | Tessere | Nostre immagini | Riferimento |
|---|---|---|---|
| EMSR838 | 4 | 0,000 | 0,745 |
| EMSR845 | 4 | 0,603 | 0,566 |
| EMSR848 | 4 | 0,266 | 0,879 |
| EMSR864 | 4 | 0,572 | 0,653 |
| EMSR866 | 4 | 0,656 | 0,621 |
| **Tutte insieme** | 20 | **0,285** | **0,757** |

Tessere escluse: 0.

### Incendi, rifatti con la codifica corretta

| Evento | Tessere | Nostre immagini | Riferimento |
|---|---|---|---|
| EMSR382 | 4 | 0,958 | 0,969 |
| EMSR545 | 4 | 0,950 | 0,950 |
| EMSR623 | 4 | 0,796 | 0,799 |
| EMSR738 | 4 | 0,848 | 0,851 |
| EMSR837 | 4 | 0,784 | 0,790 |
| **Tutte insieme** | 20 | **0,873** | **0,879** |

Tessere escluse: 0.

### Incendi, primo giro

| Evento | Tessere | Nostre immagini | Riferimento |
|---|---|---|---|
| EMSR382 | 4 | 0,961 | 0,969 |
| EMSR545 | 4 | 0,949 | 0,950 |
| EMSR623 | 4 | 0,796 | 0,799 |
| EMSR738 | 4 | 0,848 | 0,851 |
| EMSR837 | 4 | 0,784 | 0,790 |
| **Tutte insieme** | 20 | **0,874** | **0,879** |

Tessere escluse: 0.

## Limiti

- Un evento su dieci fra le alluvioni (EMSR867) vale zero con tutte e due le serie di immagini: il
  modello non lo vede.
- Il vantaggio sugli eventi nuovi viene in gran parte da un solo evento, EMSR556. Sugli altri quattro
  i due punteggi sono quasi uguali: è parità, non un miglioramento.
- Gli eventi della misura sono nel mondo, non solo in Italia.

## Provenienza

| | |
|---|---|
| generato | 2026-12-27T17:49:22+00:00 |
| commit | `de35be5f2e69d5f9d4f2c5816eb7e3bb81d57863` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `tool_satellite_start` |
