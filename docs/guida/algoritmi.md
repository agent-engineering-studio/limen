# Gli algoritmi

**Ogni colore della mappa di Limen viene da un conto che si può rifare a mano.
Questa pagina scrive quel conto, pericolo per pericolo: la formula, da dove
viene ogni termine, i valori in uso, un esempio e cosa il conto non sa fare.**

Pesi e soglie non sono copiati qui a mano: quando il sito si costruisce si
leggono dai file di configurazione che usa anche il calcolo. Nel file su GitHub,
al posto di quei valori, si vede il nome del parametro fra doppie graffe.

> Limen affianca l'allerta ufficiale e non la sostituisce. Non è un'allerta
> ufficiale: quella la danno la Protezione Civile e le Regioni.

## Come si legge un punteggio

**Un punteggio è un numero da 0 a 1 che dice quanto la situazione è seria in un
quadrato di un chilometro per lato, la cella. Non è una probabilità: 0,50 non
vuol dire «una possibilità su due».**

```
classe = la fascia in cui cade il punteggio
fascia = [limite inferiore compreso, limite superiore escluso)
```

I tre pericoli hanno la stessa scala e fasce diverse, perché i tre numeri
nascono da conti diversi. Un 0,45 è «moderato» per le frane e «alto» per gli
allagamenti.

| Termine | Cosa misura | Fonte |
|---|---|---|
| Cella | Un quadrato di circa 1 km di lato, l'unità del calcolo | [confini ISTAT](#/fonti/istat) |
| Punteggio | La serietà stimata, da 0 a 1 | la formula del pericolo, nelle sezioni qui sotto |
| Misurato | Se il dato che cambia ogni giorno è arrivato | [pioggia e meteo](#/fonti/open-meteo), [portata dei fiumi](#/fonti/glofas) |

**I valori in uso.** Il limite da cui comincia ogni classe:

| Classe | Frane | Allagamenti | Incendi |
|---|---|---|---|
| Nessuno | {{param:landslide.classes.none.0}} | {{param:flood.classes.none.0}} | {{param:wildfire.classes.none.0}} |
| Basso | {{param:landslide.classes.low.0}} | {{param:flood.classes.low.0}} | {{param:wildfire.classes.low.0}} |
| Moderato | {{param:landslide.classes.moderate.0}} | {{param:flood.classes.moderate.0}} | {{param:wildfire.classes.moderate.0}} |
| Alto | {{param:landslide.classes.high.0}} | {{param:flood.classes.high.0}} | {{param:wildfire.classes.high.0}} |
| Molto alto | {{param:landslide.classes.very_high.0}} | {{param:flood.classes.very_high.0}} | {{param:wildfire.classes.very_high.0}} |

### Non misurato non è nessun pericolo

Se manca il dato del giorno, una formula che moltiplica dà zero, lo stesso zero
di una giornata tranquilla. Per non confondere i due casi il calcolo porta con
sé un secondo valore, «misurato» sì o no:

- **frane**: serve la pioggia. Se nelle ore che contano manca anche una sola
  ora, tutta la pioggia della cella vale «non letta». Senza pioggia di
  riferimento basta un'ora letta perché la cella risulti misurata;
- **allagamenti**: serve almeno uno fra la pioggia e la portata del fiume;
- **incendi**: serve l'indice meteorologico del giorno.

Una cella non misurata è grigia sulla mappa e non entra nei conti del comune.

**Un esempio.** Due celle hanno punteggio 0,00 per gli allagamenti. Nella prima
sono previsti 5 mm di pioggia: è misurata, classe «nessuno». Nella seconda non
sono arrivate né la pioggia né la portata: è grigia, e di lei non si sa niente.

**Cosa non sa fare.** Il punteggio non dice quante persone sono in pericolo, non
dice l'ora dell'evento e non vale per una singola casa o una singola strada. I
punteggi di due pericoli diversi non si confrontano fra loro: si confrontano le
classi.

**Per approfondire.** Il codice delle classi:
[base.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/base.py).
Il libro: [capitolo 4, dal dato al punteggio](https://agentengineering.it/limen/libro/04-i-motori/).

## Frane

**Una frana nasce quando un versante fragile riceve più pioggia di quanta è
abituato a riceverne: il punteggio somma il posto e il momento, e senza una
pioggia forte per quel luogo si ferma a «basso».**

```
punteggio = {{param:landslide.weights.static}} × S + {{param:landslide.weights.meteo}} × M + {{param:landslide.weights.seismic}} × E + {{param:landslide.weights.fire}} × F + {{param:landslide.weights.hydrology}} × H

se innesco ≤ {{param:landslide.cancello_innesco.soglia}}: punteggio = al massimo {{param:landslide.cancello_innesco.tetto}}
```

S, M, E, F e H vanno da 0 a 1. Se nella cella c'è un sensore di movimento si
aggiunge K.

| Termine | Cosa misura | Fonte |
|---|---|---|
| S, il posto | Quanto il versante è predisposto | [frane censite](#/fonti/ispra-iffi), [pericolosità PAI](#/fonti/ispra-pai), [pendenza](#/fonti/cnr-irpi-dtm), [roccia](#/fonti/mase-geologia) |
| M, la pioggia | Quanta acqua è arrivata e quanta ce n'era già | [Open-Meteo](#/fonti/open-meteo), [rianalisi ERA5](#/fonti/rianalisi) |
| E, il terremoto | Lo scuotimento recente | [INGV](#/fonti/ingv-terremoti) |
| F, il fuoco | Quanto pesa un incendio passato | [EFFIS](#/fonti/effis), [NASA FIRMS](#/fonti/firms) |
| H, l'acqua | Se la cella è in una zona allagabile, e se è attesa una piena | [pericolosità idraulica](#/fonti/ispra-idraulica), [GloFAS](#/fonti/glofas), [onde](#/fonti/open-meteo-marine) |
| K, il movimento | Quanto si sta muovendo il versante | i sensori installati sul posto, se ci sono |

### S, il posto

```
S = {{param:landslide.static.weights.iffi_density}} × frane vicine + {{param:landslide.static.weights.slope}} × pendenza
  + {{param:landslide.static.weights.pai}} × PAI + {{param:landslide.static.weights.litho_weight}} × roccia

frane vicine = frane censite entro 500 m / {{param:landslide.static.iffi_density_saturation}}   (al massimo 1)
pendenza     = gradi / {{param:landslide.static.slope_saturation_deg}}                         (al massimo 1)
```

- **PAI** è la classe ufficiale di pericolosità da frana: area di attenzione
  0,2, P1 0,4, P2 0,6, P3 0,8, P4 1.
- **Roccia** è un peso per tipo: {{param:landslide.static.lithology.classes.Argille}} per le argille,
  {{param:landslide.static.lithology.classes.Calcari e dolomie}} per calcari e dolomie,
  {{param:landslide.static.lithology.default}} per ciò che non è in elenco.
- Un dato che manca conta 0 e la scheda della cella lo dice.

### M, la pioggia

```
M = {{param:landslide.meteo.weights.caine}} × innesco + {{param:landslide.meteo.weights.api}} × pioggia del mese + {{param:landslide.meteo.weights.soil}} × suolo bagnato
  + {{param:landslide.snow.weight}} × pioggia su neve                          (al massimo 1)
```

**L'innesco** confronta la pioggia con quella che il luogo conosce:

```
innesco = pioggia delle ultime {{param:landslide.cumulata.window_hours}} ore / pioggia di riferimento del luogo   (al massimo 1)
```

La pioggia di riferimento è quella che in quel punto è stata superata una volta
su mille negli anni 1995-2007. Così 60 mm pesano molto dove sono rari e poco
dove sono normali.

**La soglia di Caine** è l'innesco usato fino a novembre 2026 e resta la riserva
per le celle senza pioggia di riferimento. Dice, per ogni durata D in ore,
l'intensità di pioggia oltre la quale le frane cominciano ad accadere:

```
soglia (mm/h) = α × D^(−β)
innesco       = log10(intensità della pioggia) − log10(soglia)   (fra 0 e 1)
```

| Zona | α | β |
|---|---|---|
| Nord | {{param:landslide.caine.macroregions.northern_italy.alpha}} | {{param:landslide.caine.macroregions.northern_italy.beta}} |
| Centro, con Abruzzo e Molise | {{param:landslide.caine.macroregions.central_italy.alpha}} | {{param:landslide.caine.macroregions.central_italy.beta}} |
| Sud e isole | {{param:landslide.caine.macroregions.southern_italy.alpha}} | {{param:landslide.caine.macroregions.southern_italy.beta}} |
| Altre aree | {{param:landslide.caine.macroregions.italy_default.alpha}} | {{param:landslide.caine.macroregions.italy_default.beta}} |

Le curve sono ricavate dalle frane datate del catalogo
[e-ITALICA](#/fonti/italica). Una pioggia finisce, e ne comincia un'altra, dopo
{{param:landslide.caine.event_reconstruction.no_rain_break_hours}} ore asciutte.

**Gli altri tre termini:**

```
pioggia del mese = sigmoide((indice dei 30 giorni − {{param:landslide.api.baseline.fallback_mm}}) / {{param:landslide.api.sigmoid_sigma_mm}})
suolo bagnato    = sigmoide({{param:landslide.soil.sigmoid_steepness}} × (umidità − {{param:landslide.soil.sigmoid_center}}))
pioggia su neve  = pioggia di 24 ore / {{param:landslide.snow.ros_rain_scale_mm}}   (solo con almeno {{param:landslide.snow.ros_min_depth_m}} m di neve)

sigmoide(x) = 1 / (1 + e^(−x))
```

La **sigmoide** è una curva a S che trasforma qualunque numero in un valore fra
0 e 1, e vale 0,5 al centro. L'indice dei 30 giorni somma la pioggia dando meno
peso ai giorni lontani: ogni giorno che passa ne resta il
{{param:landslide.api.decay_k}}. Se l'indice o l'umidità mancano, il termine vale 0,5.

### Il cancello d'innesco

Con un innesco fino a {{param:landslide.cancello_innesco.soglia}} il punteggio non supera
{{param:landslide.cancello_innesco.tetto}}, cioè resta «basso». Senza questa regola un versante fragile
con il suolo umido d'autunno diventava «moderato» da solo, senza una pioggia che
lo spiegasse. Il cancello non si applica alle celle senza pioggia di riferimento
né a quelle con un terremoto recente o un sensore di movimento.

### E, F, H e K

```
E = sigmoide((scossa − {{param:landslide.seismic.pga_threshold_g}}) / {{param:landslide.seismic.pga_scale_g}}), riportata a partire da 0 per una scossa di {{param:landslide.seismic.pga_min_g}} g
scossa = accelerazione del suolo (in g) × e^(−giorni / {{param:landslide.seismic.tau_days}})

F = e^(−(mesi − {{param:landslide.post_fire.peak_months}})² / {{param:landslide.post_fire.curve_denominator}}) × severità   (0 dopo {{param:landslide.post_fire.window_months_max}} mesi)
severità = da {{param:landslide.post_fire.severity_floor}} a 1, secondo la potenza del fuoco vista dal satellite

H = classe idraulica + {{param:landslide.flood_forecast.hazard_uplift}} × classe idraulica × il più forte fra pioggia, fiume e mare   (al massimo 1)

con un sensore: punteggio = {{param:landslide.kinematic.weights.k}} × K + (1 − {{param:landslide.kinematic.weights.k}}) × il punteggio di prima
```

- **E** conta i terremoti di magnitudo almeno {{param:landslide.seismic.min_magnitude}} degli ultimi
  {{param:landslide.seismic.lookback_days}} giorni. Di serie lo scaricamento delle scosse è spento, e
  allora E vale 0: nella prova sulla sequenza del 2016-17 non aveva fatto
  trovare nessuna frana in più.
- **F** è una campana: un versante bruciato perde radici e tenuta, e il momento
  peggiore arriva dopo {{param:landslide.post_fire.peak_months}} mesi.
- **K** legge velocità e accelerazione. Con un'accelerazione di almeno
  {{param:landslide.kinematic.acceleration_alarm_mmd2}} mm al giorno per giorno la cella avvisa comunque. Lo stesso vale per una
  velocità di almeno 10 mm al giorno.

### Un esempio di frana

Una cella della Basilicata, inventata per il conto:

| Ingresso | Valore |
|---|---|
| Frane censite entro 500 m | 4 |
| Pendenza | 27 gradi |
| Classe PAI | P3, cioè 0,8 |
| Roccia | argille, cioè 0,85 |
| Pioggia di riferimento del luogo | 80 mm |
| Pioggia nelle ultime 24 ore | 60 mm, costante |
| Indice di pioggia dei 30 giorni | 120 mm |
| Umidità del suolo | 0,38 |
| Terremoti, incendi, zona allagabile, sensori | nessuno |

```
frane vicine = 4 / 8   = 0,5
pendenza     = 27 / 45 = 0,6
S = 0,375 × 0,5 + 0,3 × 0,6 + 0,225 × 0,8 + 0,1 × 0,85 = 0,6325

innesco          = 60 / 80                      = 0,75
pioggia del mese = sigmoide((120 − 80) / 60)    = 0,661
suolo bagnato    = sigmoide(12 × (0,38 − 0,30)) = 0,723
M = 0,45 × 0,75 + 0,3 × 0,661 + 0,25 × 0,723 = 0,717

punteggio = 0,35 × 0,6325 + 0,4 × 0,717 = 0,508
```

L'innesco 0,75 supera 0,6: il cancello è aperto e la classe è **moderato**.

Con 40 mm invece di 60 l'innesco scende a 0,5. M vale 0,604 e la somma farebbe
0,463, ma il cancello è chiuso: il punteggio diventa 0,34, classe **basso**.

Se quella cella non avesse la pioggia di riferimento, si userebbe Caine: 60 mm
in 24 ore sono 2,5 mm/h contro una soglia di 1,13 mm/h, e l'innesco sarebbe
0,346.

**Cosa non sa fare.**

- La pioggia arriva da un modello meteo a maglia larga: un temporale stretto può
  non esserci. Indice dei 30 giorni e umidità sono un valore solo per regione.
- Il censimento delle frane non è completo ovunque: poche frane censite possono
  voler dire poche ricerche.
- Vede le frane da pioggia. Un crollo di roccia a cielo sereno non lo anticipa.
- La prova dei fatti non è ancora superata: i numeri sono in «Come si misura se
  funziona».

**Per approfondire.** Il codice:
[engine.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/engine.py).
I valori:
[landslide.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/landslide.yaml).
Il libro: [capitolo 4](https://agentengineering.it/limen/libro/04-i-motori/) e
[capitolo 13, la matematica](https://agentengineering.it/limen/libro/13-matematica/).

## Allagamenti

**Un posto si allaga se è fatto per allagarsi e se arriva l'acqua: il punteggio
moltiplica quanto la cella è allagabile per la spinta più forte fra la pioggia
e il fiume.**

```
punteggio = il maggiore fra
            suscettibilità della pioggia × spinta della pioggia
            suscettibilità del fiume × spinta del fiume
```

Dentro la mappa ufficiale le due suscettibilità sono uguali, e la formula
diventa «suscettibilità × massimo fra pioggia e fiume». Si prende il **massimo**
e non la somma: due segnali modesti non fanno un'alluvione grave.

| Termine | Cosa misura | Fonte |
|---|---|---|
| Suscettibilità | Quanto la cella è allagabile secondo le mappe ufficiali | [pericolosità idraulica ISPRA](#/fonti/ispra-idraulica) |
| Pioggia prevista | I millimetri attesi nelle prossime {{param:flood.pluvial.window_hours}} ore | [Open-Meteo](#/fonti/open-meteo) |
| Pioggia già caduta | I millimetri misurati nelle ultime {{param:flood.pluvial.observed.hours}} ore | [radar e pluviometri della Protezione Civile](#/fonti/dpc-radar) |
| Umidità del suolo | Quanta acqua il terreno può ancora bere | [Open-Meteo](#/fonti/open-meteo) |
| Suolo coperto | La quota di asfalto e cemento sulla terra della cella, senza il mare | [Imperviousness](#/fonti/imperviousness) |
| Portata | Il picco del fiume nei prossimi 7 giorni, rispetto alla sua piena ordinaria | [GloFAS](#/fonti/glofas) |
| Incendio recente | I mesi dall'ultimo fuoco nella cella | [EFFIS](#/fonti/effis), [NASA FIRMS](#/fonti/firms) |

### La suscettibilità

La classe della mappa ISPRA diventa un numero: P1 0,4, P2 0,6, P3 0,8. Una cella
fuori dalla mappa vale {{param:flood.susceptibility.unmapped}} e non zero, perché «non studiato» non vuol
dire «non allagabile». Sotto {{param:flood.susceptibility.floor}} il punteggio è 0.

Fuori dalla mappa, per la sola pioggia, il valore sale nelle città piane, dove
un nubifragio allaga strade e sottopassi:

```
suscettibilità della pioggia = {{param:flood.susceptibility.unmapped}} + ({{param:flood.pluvial_susceptibility.max}} − {{param:flood.susceptibility.unmapped}}) × città × piano
città = suolo coperto / {{param:flood.pluvial_susceptibility.impervious_full}}   (al massimo 1)
piano = 1 − pendenza in gradi / {{param:flood.pluvial_susceptibility.flat_slope_deg}}   (almeno 0)
```

### La spinta della pioggia

```
rampa      = (pioggia − {{param:flood.pluvial.threshold_mm}}) / ({{param:flood.pluvial.saturation_mm}} − {{param:flood.pluvial.threshold_mm}})   (fra 0 e 1)
bagnato    = umidità / {{param:flood.pluvial.wet_soil}}   (al massimo 1; 0,5 se non si sa)
smorzatura = {{param:flood.pluvial.dry_soil_factor}} + (1 − {{param:flood.pluvial.dry_soil_factor}}) × bagnato
cemento    = 1 + ({{param:flood.imperviousness.max_multiplier}} − 1) × suolo coperto
spinta     = rampa × smorzatura × cemento   (al massimo 1)
```

La pioggia che entra nella rampa è la maggiore fra due letture: quella prevista
su tutta la finestra, oppure quella già caduta più quella prevista nelle ore che
restano. Senza la seconda, un nubifragio in corso uscirebbe dal conto mentre
cade.

Conta anche **quanto è rara** la pioggia caduta in quel punto: la spinta sale
fino a 1 fra i {{param:flood.pluvial.observed.rarity.from_years}} e i {{param:flood.pluvial.observed.rarity.full_years}} anni di tempo di ritorno, cioè ogni
quanti anni lì capita una pioggia così. Un incendio recente alza la spinta: la
regola è in «Più pericoli insieme».

### La spinta del fiume

```
rapporto = picco previsto / piena ordinaria di quel punto del fiume
spinta   = (rapporto − {{param:flood.fluvial.normal_ratio}}) / ({{param:flood.fluvial.saturation_ratio}} − {{param:flood.fluvial.normal_ratio}})   (fra 0 e 1)
```

La **piena ordinaria** è la portata sotto cui il fiume sta per una quota di
{{param:flood.fluvial.reference_percentile}} dei giorni, su {{param:flood.fluvial.reference_window_days}} giorni di dati di quello stesso punto. Così il Po e un torrente si
giudicano ognuno con il suo metro. Dove il riferimento manca, il fiume è «non si
sa», non «basso».

### Un esempio di allagamento

| Ingresso | Valore |
|---|---|
| Classe idraulica | P3, cioè 0,8 |
| Pioggia prevista in 72 ore | 90 mm |
| Umidità del suolo | 0,28 |
| Suolo coperto | 0,2 |
| Portata prevista | 4 volte la piena ordinaria |
| Pioggia già caduta, incendi recenti | nessuno |

```
rampa      = (90 − 40) / (120 − 40)  = 0,625
bagnato    = 0,28 / 0,35             = 0,8
smorzatura = 0,45 + 0,55 × 0,8       = 0,89
cemento    = 1 + 0,6 × 0,2           = 1,12
pioggia    = 0,625 × 0,89 × 1,12     = 0,623

fiume      = (4 − 1,6) / (10 − 1,6)  = 0,286

punteggio  = 0,8 × 0,623             = 0,498
```

Vince la pioggia. 0,498 è nella classe **alto**.

**Cosa non sa fare.**

- Non sa dove l'acqua si incanala: su una stessa pioggia accende anche celle che
  resteranno asciutte. È il motivo dei molti falsi allarmi.
- Guarda avanti fino a tre giorni: può essere alto sotto un cielo sereno.
- Non conosce argini rotti, dighe, tombini chiusi o pompe.
- Il radar in montagna vede male, e può perdere un nubifragio.

> Questo punteggio non è un avviso di piena: l'allertamento spetta alle autorità
> nazionali e regionali. Contiene informazioni modificate del Copernicus
> Emergency Management Service, {{anno}}.

**Per approfondire.** Il codice:
[engine.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/flood/engine.py) e
[trigger.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/flood/trigger.py).
I valori:
[flood.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/flood.yaml).
Il libro: [capitolo 4](https://agentengineering.it/limen/libro/04-i-motori/).

## Incendi

**Il tempo decide, il terreno modula: il punteggio parte dall'indice
meteorologico degli incendi e lo riduce dove c'è poco da bruciare o il terreno è
piano.**

```
punteggio = FWI normalizzato × ({{param:wildfire.weights.base}} + {{param:wildfire.weights.fuel}} × combustibile + {{param:wildfire.weights.slope}} × pendenza)

FWI normalizzato = FWI / {{param:wildfire.fwi.normalisation_max}}                 (al massimo 1)
pendenza         = gradi / {{param:wildfire.slope.saturation_deg}}               (al massimo 1)
```

È una moltiplicazione: sotto un acquazzone di gennaio nessuna pineta deve
risultare pericolosa. La quota fissa {{param:wildfire.weights.base}} è il fuoco che arriva da fuori, e
i tre pesi fanno 1.

| Termine | Cosa misura | Fonte |
|---|---|---|
| Temperatura, umidità, vento | Il tempo alle {{param:wildfire.fwi.ora_osservazione_utc}} UTC, il mezzogiorno del sole in Italia | [Open-Meteo](#/fonti/open-meteo) |
| Pioggia di 24 ore | Nei giorni passati quella misurata, altrimenti quella del modello | [radar e pluviometri della Protezione Civile](#/fonti/dpc-radar), [Open-Meteo](#/fonti/open-meteo) |
| Combustibile | Quanto brucia ciò che copre il suolo | [CORINE](#/fonti/corine) |
| Pendenza | Il fuoco corre in salita | [modello del terreno](#/fonti/cnr-irpi-dtm) |

### La catena FWI

Il **FWI** (Fire Weather Index) è l'indice canadese usato anche dal servizio
europeo EFFIS. Si calcola una volta al giorno e ogni giorno parte da quello
prima: per questo è una catena.

| Codice | Cosa dice | Memoria |
|---|---|---|
| FFMC | Quanto sono secchi aghi, foglie ed erba in superficie | meno di un giorno |
| DMC | Quanto è secco lo strato sotto | circa 12 giorni |
| DC | Quanto è secco il suolo profondo: la siccità | circa 52 giorni |
| ISI | Quanto correrebbe il fuoco: FFMC e vento | il giorno |
| BUI | Quanto c'è da bruciare: DMC e DC | il giorno |
| FWI | L'intensità del fuoco: ISI e BUI | il giorno |

```
FFMC, DMC, DC di oggi = quelli di ieri + il tempo di oggi
ISI = f(FFMC, vento)
BUI = f(DMC, DC)
FWI = f(ISI, BUI)
```

Le equazioni sono quelle pubblicate da Van Wagner nel 1987 e non si ritoccano:
stanno nel codice della catena, in fondo alla sezione. Una catena nuova parte dai
valori di primavera, FFMC {{param:wildfire.fwi.ffmc_start}}, DMC {{param:wildfire.fwi.dmc_start}} e DC {{param:wildfire.fwi.dc_start}}, e per i primi
{{param:wildfire.fwi.spinup_days}} giorni la cella dice che i codici si stanno ancora assestando. C'è una
catena per ogni nodo meteo, uno ogni {{param:wildfire.fwi.node_spacing_deg}} gradi.

### Il combustibile

| Copertura del suolo (CORINE) | Peso |
|---|---|
| Conifere | {{param:wildfire.fuel.by_clc_prefix.312}} |
| Macchia mediterranea | {{param:wildfire.fuel.by_clc_prefix.323}} |
| Bosco misto | {{param:wildfire.fuel.by_clc_prefix.313}} |
| Praterie naturali | {{param:wildfire.fuel.by_clc_prefix.321}} |
| Latifoglie | {{param:wildfire.fuel.by_clc_prefix.311}} |
| Campi coltivati | {{param:wildfire.fuel.by_clc_prefix.2}} |
| Città | {{param:wildfire.fuel.by_clc_prefix.11}} |
| Rocce nude | {{param:wildfire.fuel.by_clc_prefix.332}} |
| Acqua | {{param:wildfire.fuel.by_clc_prefix.5}} |
| Copertura sconosciuta | {{param:wildfire.fuel.default}} |

### Un esempio di incendio

| Ingresso | Valore |
|---|---|
| Codici di ieri | FFMC 88, DMC 60, DC 400 |
| Mese | agosto |
| Temperatura | 31 °C |
| Umidità dell'aria | 35 % |
| Vento | 15 km/h |
| Pioggia di 24 ore | 0 mm |
| Copertura del suolo | macchia mediterranea, cioè 0,9 |
| Pendenza | 14 gradi |

```
FFMC = 91,7    DMC = 64,3    DC = 408,6
ISI  = 11,6    BUI = 92,3    FWI = 33,5

FWI normalizzato = 33,5 / 50 = 0,670
pendenza         = 14 / 35   = 0,4
terreno          = 0,25 + 0,6 × 0,9 + 0,15 × 0,4 = 0,85

punteggio = 0,670 × 0,85 = 0,570
```

0,570 è nella classe **alto**. La stessa giornata su un campo coltivato e piano
darebbe 0,670 × 0,46 = 0,308, classe «moderato».

**Cosa non sa fare.**

- Dice quanto correrebbe un incendio **se partisse**. Non sa se partirà: quasi
  sempre la causa è una persona.
- Non vede i fuochi in corso: quelli li mostra il satellite, in un livello a
  parte.
- La copertura del suolo è del 2018, e non sa se l'erba è stata tagliata.
- I codici hanno memoria: dopo un'interruzione di più di {{param:wildfire.fwi.max_gap_days}} giorni la
  catena riparte da capo e lo dichiara.

**Per approfondire.** Il codice:
[la catena FWI](https://github.com/agent-engineering-studio/fwi-chain/blob/main/src/fwi_chain/chain.py) e
[engine.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/wildfire/engine.py).
I valori:
[wildfire.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/wildfire.yaml).
Il libro: [capitolo 4](https://agentengineering.it/limen/libro/04-i-motori/).

## Più pericoli insieme

**Un pericolo può prepararne un altro, e un comune può averne due nello stesso
giorno: due regole tengono conto del primo caso, un numero solo per comune del
secondo.**

```
priorità   = punteggio × (1 + esposizione)
attenzione = priorità più alta × (1 + {{param:cascades.attention.multi_hazard_bump}} × pericoli in più)
```

L'**esposizione** dice quanto c'è da perdere lì vicino e va da 0 a {{param:landslide.exposure.cap}}. I
«pericoli in più» sono quelli almeno «moderato» oltre al primo. Un pericolo non
misurato resta fuori dal conto; se nessuno è misurato, l'indice non c'è.

| Termine | Cosa misura | Fonte |
|---|---|---|
| Punteggio | Il valore di ogni pericolo nelle celle del comune | le tre sezioni precedenti |
| Case | Se la cella è abitata o vicina a un abitato | [CORINE](#/fonti/corine) |
| Strade e ferrovie | Quanto sono vicine | [OpenStreetMap](#/fonti/osm-reti) |
| Mesi dall'incendio | Quando il fuoco ha toccato la cella | [EFFIS](#/fonti/effis), [NASA FIRMS](#/fonti/firms) |

**I valori in uso** per l'esposizione. Le voci si sommano; fra due distanze della
stessa cosa vale solo la più vicina:

| Cosa c'è | Quanto aggiunge |
|---|---|
| Abitato nella cella | {{param:landslide.exposure.urban_here}} |
| Abitato vicino | {{param:landslide.exposure.urban_near}} |
| Strada principale entro {{param:landslide.exposure.road_strong_m}} m | {{param:landslide.exposure.road_strong}} |
| Strada principale entro {{param:landslide.exposure.road_medium_m}} m | {{param:landslide.exposure.road_medium}} |
| Ferrovia entro {{param:landslide.exposure.rail_strong_m}} m | {{param:landslide.exposure.rail_strong}} |
| Ferrovia entro {{param:landslide.exposure.rail_medium_m}} m | {{param:landslide.exposure.rail_medium}} |

### Le cascate

**Dopo un incendio la pioggia scorre invece di infiltrarsi.** Negli allagamenti
la spinta della pioggia, e solo quella, si moltiplica per:

```
1 + ({{param:cascades.post_fire_flood.max_multiplier}} − 1) × e^(−(mesi − {{param:cascades.post_fire_flood.peak_months}})² / {{param:cascades.post_fire_flood.curve_denominator}})   (1 dopo {{param:cascades.post_fire_flood.window_months}} mesi)
```

Nelle frane lo stesso incendio entra dal termine F. Le due finestre sono diverse
perché il suolo torna ad assorbire prima che ricrescano le radici.

**La stessa pioggia può far franare e allagare.** Le celle in cui almeno due
pericoli sono «alto» o più si elencano insieme, come un caso solo. È un elenco
per chi interroga Limen dagli strumenti: non cambia nessun punteggio.

### Un esempio di indice di attenzione

Un comune con frana 0,51 e incendio 0,30, tutti e due «moderato», e allagamento
non misurato. Le sue celle stanno vicino a un abitato e a meno di un chilometro
da una strada principale: esposizione 0,5 + 0,3 = 0,8.

```
priorità della frana     = 0,51 × 1,8 = 0,918
priorità dell'incendio   = 0,30 × 1,8 = 0,540
pericoli in più          = 1
attenzione = 0,918 × (1 + 0,15 × 1) = 1,056
```

L'indice può superare 1: serve a ordinare i comuni, non è un punteggio e non ha
una classe.

**Cosa non sa fare.** L'indice non dice quale pericolo guardare: per quello ci
sono i tre punteggi accanto. L'esposizione conta case e strade, non le persone
presenti in quel momento. La frana che sbarra un fiume, o altre catene di
eventi, non sono calcolate.

**Per approfondire.** Il codice:
[attention.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/cascades/attention.py) e
[rules.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/cascades/rules.py).
I valori:
[cascades.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/cascades.yaml).
Il libro: [capitolo 4](https://agentengineering.it/limen/libro/04-i-motori/).

## La previsione a 24-72 ore

**La previsione è lo stesso conto di adesso, fatto con il tempo previsto: non
c'è un algoritmo diverso per il futuro.**

```
punteggio fra H ore = formula del pericolo (terreno, tempo previsto a adesso + H)
H = 24, 48, 72
```

| Termine | Cosa misura | Fonte |
|---|---|---|
| Terreno | Lo stesso di adesso: non cambia in tre giorni | le mappe della sezione del pericolo |
| Pioggia, vento, umidità, temperatura | I valori previsti dal modello meteo | [Open-Meteo](#/fonti/open-meteo) |
| Portata dei fiumi | La portata prevista | [GloFAS](#/fonti/glofas) |
| Codici di siccità | La catena FWI portata avanti giorno per giorno sul tempo previsto | [Open-Meteo](#/fonti/open-meteo) |

**I valori in uso.** Il calcolo parte quattro volte al giorno, alle 02:20,
08:20, 14:20 e 20:20 UTC. Per ogni cella si conservano le ore future solo se
almeno «moderato»; per ogni comune con almeno una cella misurata si conservano
tutte.

**Un esempio.** Prendiamo la cella dell'esempio sulle frane. Se per le 24 ore
che finiscono dopodomani a quest'ora sono previsti 60 mm, e il resto è come lì,
il punteggio a +48 ore è 0,508, «moderato». Se la previsione dopo sei ore scende
a 40 mm, il nuovo punteggio è 0,34, «basso», e quella scadenza sparisce dalle
celle evidenziate.

**Cosa non sa fare.**

- Eredita tutti gli errori della previsione meteo, che crescono con le ore.
  Il punteggio non dice quanto è incerto.
- La pioggia già misurata dal radar entra solo nel calcolo di adesso.
- Nelle frane la pioggia del mese resta quella di oggi, quindi più giorni di
  pioggia di fila sono sottostimati.
- Negli allagamenti il valore a +24 ore guarda le 72 ore dopo quel momento: per
  la pioggia delle prossime ore vale il numero di adesso.
- Una cella senza valore futuro è «prevista sotto moderato» solo se il calcolo è
  andato a buon fine; altrimenti non è misurata.

**Per approfondire.** Il codice:
[forecast.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/agents/workflows/forecast.py) e
[forecast_history.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/agents/workflows/forecast_history.py).
Il libro: [capitolo 7, come gira](https://agentengineering.it/limen/libro/07-come-gira/) e
[capitolo 16, l'incertezza](https://agentengineering.it/limen/libro/16-incertezza/).

## L'allerta per comune

**Chi decide ragiona per comuni: per ogni comune e pericolo si prende il valore
più alto della giornata e lo si confronta con una soglia.**

```
valore del giorno = il punteggio più alto fra le celle misurate del comune, nelle ore del giorno
sopra soglia      = valore del giorno ≥ soglia
```

| Termine | Cosa misura | Fonte |
|---|---|---|
| Celle del comune | Quali quadrati appartengono al comune | [confini ISTAT](#/fonti/istat) |
| Punteggio | Il valore di adesso, o quello previsto a 24, 48 e 72 ore | le sezioni precedenti |
| Soglia | Il limite da cui comincia «moderato» | la configurazione di Limen |

**I valori in uso:**

| Pericolo | Soglia | Dopo quante ore una misura è vecchia |
|---|---|---|
| Frane | {{param:alert_rule.landslide.cutoff}} | {{param:alert_rule.max_staleness_hours.landslide}} |
| Allagamenti | {{param:alert_rule.flood.cutoff}} | {{param:alert_rule.max_staleness_hours.flood}} |
| Incendi | {{param:alert_rule.wildfire.cutoff}} | {{param:alert_rule.max_staleness_hours.wildfire}} |

Queste sono le regole di partenza. Il laboratorio di Limen può proporne una
diversa: vale solo se passa i controlli scritti prima, e se non si riesce a
leggerla si torna a queste.

**Un esempio.** Un comune ha tre celle. Per le frane, oggi, la prima è arrivata
a 0,22, la seconda a 0,41, la terza non è misurata. Il valore del giorno è 0,41,
sopra 0,35: il comune è sopra la soglia. Se nessuna delle tre fosse misurata il
comune sarebbe grigio, non «sotto la soglia».

**Cosa non sa fare.**

- Basta una cella: un comune grande e montuoso supera la soglia più spesso di
  uno piccolo.
- Un comune sopra soglia ci resta fino a mezzanotte, anche se ha smesso di
  piovere.
- Di serie gli avvisi partono ancora per cella: lo stato del comune è
  un'informazione. E in nessun caso è l'allerta ufficiale, che è nel
  [bollettino della Protezione Civile](#/fonti/dpc-bollettini).

**Per approfondire.** Il codice:
[comune_alerts.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/core/comune_alerts.py).
I valori:
[alert_rule.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/alert_rule.yaml).
Il libro: [capitolo 7](https://agentengineering.it/limen/libro/07-come-gira/) e
[capitolo 20, i Comuni](https://agentengineering.it/limen/libro/20-comuni/).

## Il machine learning in ombra

**Accanto alla formula può girare un modello che impara dagli eventi passati: si
misura di notte, in ombra, e non colora la mappa né manda avvisi.**

```
probabilità = calibrazione(alberi di decisione(dati della cella))
sulla mappa va sempre la formula, finché il modello non supera tutte le prove
```

Gli **alberi di decisione** (LightGBM) sono tante domande in fila, del tipo «la
pendenza supera 20 gradi?», imparate dagli esempi. La **calibrazione** rende
coerenti le probabilità sul campione di addestramento, dove i casi veri sono uno
su sei. Sul territorio, dove sono rarissimi, 0,20 non vuol dire 20 volte su
cento.

| Termine | Cosa misura | Fonte |
|---|---|---|
| Dati della cella | Gli stessi ingressi della formula | le sezioni precedenti |
| Movimento del suolo | I millimetri all'anno visti dal satellite, solo per le frane | [EGMS](#/fonti/egms) |
| Eventi veri | Dove e quando è successo: frane, alluvioni, incendi | [e-ITALICA](#/fonti/italica), [Copernicus EMS](#/fonti/cems-rapid-mapping), [NASA FIRMS](#/fonti/firms) |

Il modello di machine learning c'è per frane e incendi. Per gli allagamenti non
c'è ancora: lì lavora solo la formula.

**I valori in uso.** Per essere giudicato idoneo il modello deve battere la
formula e superare ognuna di queste soglie:

| Prova | Soglia |
|---|---|
| Mettere in cima i casi veri (AUC-PR) | almeno 0,55 |
| Probabilità oneste (Brier, più basso è meglio) | al massimo 0,20 |
| Eventi trovati | almeno 0,70 |
| Allarmi a vuoto | al massimo 0,30 |
| Anticipo medio | almeno 18 ore |

Le ultime tre si misurano tenendo in allerta non più territorio della formula:
altrimenti vincerebbe chi accende di più.

Deve anche trovare almeno gli eventi che trova la formula. Per le frane il limite
sugli allarmi a vuoto oggi non è raggiungibile a questa scala: nessun modello può
passare finché non si rivede.

**Un esempio.** L'Italia si divide in riquadri di mezzo grado. Il modello impara
su alcuni riquadri e si prova su altri, interi. Se imparasse da una cella e si
provasse su quella accanto, sembrerebbe bravissimo per aver solo riconosciuto il
posto. Nel luglio 2026 il modello delle frane ha girato in ombra per tre
giorni. In quei giorni nessuna fonte registrava le frane, quindi non si può dire
chi avesse ragione, e non è stato promosso.

**Cosa non sa fare.** Di serie è spento e oggi decide la formula. Impara solo da
ciò che è stato registrato, e dove le frane non si censiscono crede che non ce
ne siano. Una probabilità e un punteggio sono due scale diverse: non si
confrontano classe per classe. Metterlo in campo resta il comando di una
persona.

**Per approfondire.** Il codice:
[promozione.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/ml/promozione.py) e
[ml_engine.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/core/scoring/ml_engine.py).
Il libro: [capitolo 6, machine learning e AI](https://agentengineering.it/limen/libro/06-ml-e-ai/).

## Come si misura se funziona

**Si rigioca il passato e si guardano sempre due numeri insieme: quanti eventi
veri erano stati segnalati prima, e quanto spesso Limen segnala comunque.**

```
eventi trovati (hit rate) = eventi veri con un'allerta prima / eventi veri
tasso di base             = quota di celle e giorni in allerta comunque
rapporto                  = eventi trovati / tasso di base
falsi allarmi             = allerte senza evento / allerte
```

Chi dicesse «pericolo» ogni giorno troverebbe tutti gli eventi. Il rapporto non
dice quanto Limen fa meglio del caso: gli eventi si cercano in tre giorni, il
tasso di base ne conta uno. Un hit rate senza tasso di base non si può leggere.

| Termine | Cosa misura | Fonte |
|---|---|---|
| Frane vere | Frane da pioggia con una data | [e-ITALICA](#/fonti/italica), [FraneItalia](#/fonti/franeitalia) |
| Alluvioni vere | Aree allagate viste dal satellite | [Copernicus EMS](#/fonti/cems-rapid-mapping) |
| Incendi veri | Perimetri delle aree bruciate | [EFFIS](#/fonti/effis) |
| Tempo di allora | La previsione come fu emessa, o la rianalisi | [Open-Meteo](#/fonti/open-meteo), [rianalisi](#/fonti/rianalisi) |

**I valori misurati.** Ogni riga ha la sua data e la sua versione della formula:
un cambiamento dopo quella data qui non c'è.

| Pericolo e prova | Versione | Eventi trovati | Tasso di base | Falsi allarmi |
|---|---|---|---|---|
| Allagamenti, Emilia-Romagna, settembre-ottobre 2024, classe «alto» | 1.3.0 | 77 % | 7 % | 78 % |
| Allagamenti, Lombardia 2024-25, classe «alto» | 1.3.0 | 80 % | 8 % | 43 % |
| Incendi, cinque regioni del Sud, giugno-settembre 2025, classe «alto» | 1.1.0 | 74 % (2.624 celle su 3.568) | 40 % | oltre il 99 % |
| Frane, dodici regioni e mesi dal 2008 al 2019, per comune, classe «moderato» | 1.1 | 74 % | 9,7 % al giorno | oltre il 98 % per cella |

- Le prove sugli allagamenti usano la versione 1.3.0 della formula, non quella di
  oggi. In Emilia-Romagna gli eventi sono due soli. Nell'uso reale, a inizio
  dicembre 2026, Limen ne aveva anticipati 8 su 15.
- Gli allarmi a vuoto degli allagamenti contano solo i giorni guardati dal
  satellite.
- Negli incendi la versione in uso è la 1.1.1. Secondo la regione, è in allerta
  dal 25 al 54 % dei giorni-cella.
- Negli incendi quasi ogni allerta è «falsa» perché in un giorno pericoloso
  brucia una cella su molte migliaia.
- Nei dodici mesi con più frane, uno per regione, e con la pioggia già misurata,
  la formula trova 232 comuni colpiti su 312 (74 %), con in media il 9,7 % dei
  comuni in allerta ogni giorno; in cinque regioni si supera il 10 %. Nell'uso
  reale, fra novembre e inizio dicembre 2026, ne ha anticipate 2 su 31: non è
  ancora una prova superata.
- Il risultato delle frane cambia molto da un posto all'altro: 2 comuni su 19 nel
  Lazio del maggio 2010, 35 su 41 in Piemonte nell'aprile 2009. I rapporti
  dichiarano la versione 1, con le regole della 1.1 accese a parte.
- L'obiettivo per comune è trovare una quota di {{param:landslide.calibration.backtest.comuni.obiettivo}} degli eventi, nelle {{param:landslide.calibration.backtest.comuni.finestra_ore}} ore
  prima, con al più una quota di {{param:landslide.calibration.backtest.comuni.carico_massimo}} dei comuni-giorno in allerta. **Non è
  raggiunto.**

**Un esempio.** Su 200 incendi veri, 120 avevano la cella in «alto» nei tre
giorni prima: eventi trovati 120 / 200 = 60 %. Negli stessi mesi, in una cella e
un giorno qualunque, «alto» compariva il 20 % delle volte: rapporto 60 / 20 = 3.
Il rapporto serve a confrontare due versioni della stessa prova.

**Cosa non sa fare.**

- La verità è incompleta: il satellite non vede tutti gli allagamenti e molte
  frane non hanno data. Dove nessuno ha guardato, un'allerta è «non
  verificabile», non falsa.
- Una prova sul passato non garantisce la stagione prossima.
- Le prove usano definizioni un po' diverse da un pericolo all'altro: i numeri
  della tabella si leggono riga per riga, non in classifica.

**Per approfondire.** I rapporti completi:
[Emilia-Romagna](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_flood_it-emilia-romagna_2023-04-18_2024-10-23.md),
[Lombardia](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_flood_it-lombardia_2024-04-30_2025-09-25.md),
incendi:
[Basilicata](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-basilicata_2025-06-01_2025-09-30.md),
[Calabria](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-calabria_2025-06-01_2025-09-30.md),
[Puglia](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-puglia_2025-06-01_2025-09-30.md),
[Sardegna](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-sardegna_2025-06-01_2025-09-30.md),
[Sicilia](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-sicilia_2025-06-01_2025-09-30.md);
[frane nell'uso reale](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/limen90-audit.md);
per le frane le dodici prove, i file «relativa-cancello-0.6», sono in
[docs/misure](https://github.com/agent-engineering-studio/limen/tree/main/docs/misure).
Il codice del confronto:
[benchmark.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/core/benchmark.py).
Il libro: [capitolo 5, misurare prima di cambiare](https://agentengineering.it/limen/libro/05-misurare/).
