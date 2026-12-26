# The algorithms

**Every colour on the Limen map comes from a calculation you can redo by hand.
This page writes that calculation down, hazard by hazard: the formula, where
each term comes from, the values in use, an example, and what it cannot do.**

Weights and thresholds are not copied here by hand: when the site is built they
are read from the configuration files the calculation itself uses. In the file on
GitHub, in place of those values, you see the parameter name in double braces.

> Limen works alongside the official alert and does not replace it. It is not an
> official alert: that comes from the Protezione Civile (Italy's civil-protection
> department) and the Regions.

## How to read a score

**A score is a number from 0 to 1 that says how serious the situation is in a
square one kilometre on a side, the cell. It is not a probability: 0.50 does not
mean "one chance in two".**

```
class = the band the score falls in
band  = [lower limit included, upper limit excluded)
```

The three hazards share the same scale and have different bands, because the
three numbers come from different calculations. A 0.45 is "moderate" for
landslides and "high" for flooding.

| Term | What it measures | Source |
|---|---|---|
| Cell | A square about 1 km on a side, the unit of the calculation | [ISTAT boundaries](#/fonti/istat) |
| Score | The estimated seriousness, from 0 to 1 | the formula of the hazard, in the sections below |
| Measured | Whether the data that change every day arrived | [rain and weather](#/fonti/open-meteo), [river discharge](#/fonti/glofas) |

**The values in use.** The limit from which each class starts:

| Class | Landslides | Flooding | Wildfires |
|---|---|---|---|
| None | {{param:landslide.classes.none.0}} | {{param:flood.classes.none.0}} | {{param:wildfire.classes.none.0}} |
| Low | {{param:landslide.classes.low.0}} | {{param:flood.classes.low.0}} | {{param:wildfire.classes.low.0}} |
| Moderate | {{param:landslide.classes.moderate.0}} | {{param:flood.classes.moderate.0}} | {{param:wildfire.classes.moderate.0}} |
| High | {{param:landslide.classes.high.0}} | {{param:flood.classes.high.0}} | {{param:wildfire.classes.high.0}} |
| Very high | {{param:landslide.classes.very_high.0}} | {{param:flood.classes.very_high.0}} | {{param:wildfire.classes.very_high.0}} |

### Not measured does not mean no hazard

If the day's data are missing, a formula that multiplies gives zero, the same
zero as a quiet day. To keep the two cases apart the calculation carries a second
value, "measured", yes or no:

- **landslides**: the rain is needed. If even one of the hours that count is
  missing, all the rain of the cell counts as "not read". Without a reference
  rain, one hour read is enough for the cell to count as measured;
- **flooding**: at least one of rain and river discharge is needed;
- **wildfires**: the weather index of the day is needed.

A cell that is not measured is grey on the map and stays out of the
municipality's figures.

**An example.** Two cells score 0.00 for flooding. In the first, 5 mm of rain are
forecast: it is measured, class "none". In the second, neither rain nor discharge
arrived: it is grey, and nothing is known about it.

**What it cannot do.** The score does not say how many people are in danger, does
not give the time of the event and does not hold for a single house or road. The
scores of two different hazards are not comparable: compare the classes.

**To go further.** The code of the classes:
[base.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/base.py).
The book (in Italian): [chapter 4, from data to score](https://agentengineering.it/limen/libro/04-i-motori/).

## Landslides

**A landslide starts when a fragile slope gets more rain than it is used to: the
score adds up the place and the moment, and without rain that is heavy for that
place it stops at "low".**

```
score = {{param:landslide.weights.static}} × S + {{param:landslide.weights.meteo}} × M + {{param:landslide.weights.seismic}} × E + {{param:landslide.weights.fire}} × F + {{param:landslide.weights.hydrology}} × H

if trigger ≤ {{param:landslide.cancello_innesco.soglia}}: score = at most {{param:landslide.cancello_innesco.tetto}}
```

S, M, E, F and H go from 0 to 1. If the cell has a movement sensor, K is added.

| Term | What it measures | Source |
|---|---|---|
| S, the place | How prone the slope is | [recorded landslides](#/fonti/ispra-iffi), [PAI hazard](#/fonti/ispra-pai), [slope](#/fonti/cnr-irpi-dtm), [rock](#/fonti/mase-geologia) |
| M, the rain | How much water arrived and how much was already there | [Open-Meteo](#/fonti/open-meteo), [ERA5 reanalysis](#/fonti/rianalisi) |
| E, the earthquake | Recent shaking | [INGV](#/fonti/ingv-terremoti) |
| F, the fire | How much a past wildfire weighs | [EFFIS](#/fonti/effis), [NASA FIRMS](#/fonti/firms) |
| H, the water | Whether the cell is in a floodable area, and whether a flood is expected | [hydraulic hazard](#/fonti/ispra-idraulica), [GloFAS](#/fonti/glofas), [waves](#/fonti/open-meteo-marine) |
| K, the movement | How much the slope is moving | sensors installed on site, if any |

### S, the place

```
S = {{param:landslide.static.weights.iffi_density}} × nearby landslides + {{param:landslide.static.weights.slope}} × slope
  + {{param:landslide.static.weights.pai}} × PAI + {{param:landslide.static.weights.litho_weight}} × rock

nearby landslides = landslides recorded within 500 m / {{param:landslide.static.iffi_density_saturation}}   (at most 1)
slope             = degrees / {{param:landslide.static.slope_saturation_deg}}                              (at most 1)
```

- **PAI** is the official landslide hazard class: attention area 0.2, P1 0.4,
  P2 0.6, P3 0.8, P4 1.
- **Rock** is a weight per type: {{param:landslide.static.lithology.classes.Argille}} for clays,
  {{param:landslide.static.lithology.classes.Calcari e dolomie}} for limestones and dolomites,
  {{param:landslide.static.lithology.default}} for anything not listed.
- A missing value counts as 0, and the cell card says so.

### M, the rain

```
M = {{param:landslide.meteo.weights.caine}} × trigger + {{param:landslide.meteo.weights.api}} × rain of the month + {{param:landslide.meteo.weights.soil}} × wet soil
  + {{param:landslide.snow.weight}} × rain on snow                             (at most 1)
```

**The trigger** compares the rain with what the place is used to:

```
trigger = rain of the last {{param:landslide.cumulata.window_hours}} hours / reference rain of the place   (at most 1)
```

The reference rain is the amount exceeded at that point one time in a thousand
over the years 1995-2007. So 60 mm weigh a lot where they are rare and little
where they are normal.

**Caine's threshold** is the trigger used until November 2026 and remains the
fallback for cells with no reference rain. For each duration D in hours it gives
the rain intensity above which landslides start to happen:

```
threshold (mm/h) = α × D^(−β)
trigger          = log10(rain intensity) − log10(threshold)   (between 0 and 1)
```

| Area | α | β |
|---|---|---|
| North | {{param:landslide.caine.macroregions.northern_italy.alpha}} | {{param:landslide.caine.macroregions.northern_italy.beta}} |
| Centre, with Abruzzo and Molise | {{param:landslide.caine.macroregions.central_italy.alpha}} | {{param:landslide.caine.macroregions.central_italy.beta}} |
| South and islands | {{param:landslide.caine.macroregions.southern_italy.alpha}} | {{param:landslide.caine.macroregions.southern_italy.beta}} |
| Other areas | {{param:landslide.caine.macroregions.italy_default.alpha}} | {{param:landslide.caine.macroregions.italy_default.beta}} |

The curves come from the dated landslides of the
[e-ITALICA](#/fonti/italica) catalogue. One rain event ends, and another begins,
after {{param:landslide.caine.event_reconstruction.no_rain_break_hours}} dry hours.

**The other three terms:**

```
rain of the month = sigmoid((30-day index − {{param:landslide.api.baseline.fallback_mm}}) / {{param:landslide.api.sigmoid_sigma_mm}})
wet soil          = sigmoid({{param:landslide.soil.sigmoid_steepness}} × (moisture − {{param:landslide.soil.sigmoid_center}}))
rain on snow      = 24-hour rain / {{param:landslide.snow.ros_rain_scale_mm}}   (only with at least {{param:landslide.snow.ros_min_depth_m}} m of snow)

sigmoid(x) = 1 / (1 + e^(−x))
```

The **sigmoid** is an S-shaped curve that turns any number into a value between 0
and 1, and is 0.5 at its centre. The 30-day index adds up the rain, giving less
weight to distant days: each day that passes keeps {{param:landslide.api.decay_k}} of it. If the
index or the moisture is missing, the term is 0.5.

### The trigger gate

With a trigger up to {{param:landslide.cancello_innesco.soglia}} the score does not exceed
{{param:landslide.cancello_innesco.tetto}}, so it stays "low". Without this rule a fragile slope with
damp autumn soil became "moderate" by itself, with no rain to explain it. The gate
does not apply to cells with no reference rain, nor to those with a recent
earthquake or a movement sensor.

### E, F, H and K

```
E = sigmoid((shaking − {{param:landslide.seismic.pga_threshold_g}}) / {{param:landslide.seismic.pga_scale_g}}), rescaled to start from 0 at a shaking of {{param:landslide.seismic.pga_min_g}} g
shaking = ground acceleration (in g) × e^(−days / {{param:landslide.seismic.tau_days}})

F = e^(−(months − {{param:landslide.post_fire.peak_months}})² / {{param:landslide.post_fire.curve_denominator}}) × severity   (0 after {{param:landslide.post_fire.window_months_max}} months)
severity = from {{param:landslide.post_fire.severity_floor}} to 1, according to the fire power seen by the satellite

H = hydraulic class + {{param:landslide.flood_forecast.hazard_uplift}} × hydraulic class × the strongest of rain, river and sea   (at most 1)

with a sensor: score = {{param:landslide.kinematic.weights.k}} × K + (1 − {{param:landslide.kinematic.weights.k}}) × the previous score
```

- **E** counts earthquakes of magnitude {{param:landslide.seismic.min_magnitude}} or more in the last
  {{param:landslide.seismic.lookback_days}} days. By default the download of earthquakes is off, and
  then E is 0: in the test on the 2016-17 sequence it had not helped find a
  single extra landslide.
- **F** is a bell curve: a burnt slope loses roots and strength, and the worst
  moment comes after {{param:landslide.post_fire.peak_months}} months.
- **K** reads speed and acceleration. With an acceleration of at least
  {{param:landslide.kinematic.acceleration_alarm_mmd2}} mm per day per day the cell sends a notice in any case. The same applies to a
  speed of at least 10 mm per day.

### A landslide example

A cell in Basilicata, made up for the calculation:

| Input | Value |
|---|---|
| Landslides recorded within 500 m | 4 |
| Slope | 27 degrees |
| PAI class | P3, that is 0.8 |
| Rock | clays, that is 0.85 |
| Reference rain of the place | 80 mm |
| Rain in the last 24 hours | 60 mm, steady |
| 30-day rain index | 120 mm |
| Soil moisture | 0.38 |
| Earthquakes, wildfires, floodable area, sensors | none |

```
nearby landslides = 4 / 8   = 0.5
slope             = 27 / 45 = 0.6
S = 0.375 × 0.5 + 0.3 × 0.6 + 0.225 × 0.8 + 0.1 × 0.85 = 0.6325

trigger           = 60 / 80                    = 0.75
rain of the month = sigmoid((120 − 80) / 60)    = 0.661
wet soil          = sigmoid(12 × (0.38 − 0.30)) = 0.723
M = 0.45 × 0.75 + 0.3 × 0.661 + 0.25 × 0.723 = 0.717

score = 0.35 × 0.6325 + 0.4 × 0.717 = 0.508
```

The trigger, 0.75, is above 0.6: the gate is open and the class is **moderate**.

With 40 mm instead of 60 the trigger drops to 0.5. M is 0.604 and the sum would
be 0.463, but the gate is closed: the score becomes 0.34, class **low**.

If that cell had no reference rain, Caine would be used: 60 mm in 24 hours are
2.5 mm/h against a threshold of 1.13 mm/h, and the trigger would be 0.346.

**What it cannot do.**

- The rain comes from a weather model with a coarse grid: a narrow storm may not
  be there. The 30-day index and the moisture are a single value per region.
- The landslide inventory is not complete everywhere: few recorded landslides may
  mean few surveys.
- It sees landslides caused by rain. It does not anticipate a rockfall under a
  clear sky.
- It has not yet passed the test of facts: the figures are in "How we measure
  whether it works".

**To go further.** The code:
[engine.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/engine.py).
The values:
[landslide.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/landslide.yaml).
The book (in Italian): [chapter 4](https://agentengineering.it/limen/libro/04-i-motori/) and
[chapter 13, the mathematics](https://agentengineering.it/limen/libro/13-matematica/).

## Flooding

**A place floods if it is prone to flooding and if the water arrives: the score
multiplies how floodable the cell is by the stronger push between the rain and
the river.**

```
score = the larger of
        rain susceptibility × rain push
        river susceptibility × river push
```

Inside the official map the two susceptibilities are equal, and the formula
becomes "susceptibility × maximum of rain and river". We take the **maximum**,
not the sum: two modest signals do not make a severe flood.

| Term | What it measures | Source |
|---|---|---|
| Susceptibility | How floodable the cell is according to the official maps | [ISPRA hydraulic hazard](#/fonti/ispra-idraulica) |
| Forecast rain | The millimetres expected in the next {{param:flood.pluvial.window_hours}} hours | [Open-Meteo](#/fonti/open-meteo) |
| Rain already fallen | The millimetres measured in the last {{param:flood.pluvial.observed.hours}} hours | [Protezione Civile radar and rain gauges](#/fonti/dpc-radar) |
| Soil moisture | How much water the ground can still absorb | [Open-Meteo](#/fonti/open-meteo) |
| Sealed soil | The share of asphalt and concrete on the land of the cell, without the sea | [Imperviousness](#/fonti/imperviousness) |
| Discharge | The river's peak in the next 7 days, against its ordinary high flow | [GloFAS](#/fonti/glofas) |
| Recent wildfire | Months since the last fire in the cell | [EFFIS](#/fonti/effis), [NASA FIRMS](#/fonti/firms) |

### Susceptibility

The class of the ISPRA map becomes a number: P1 0.4, P2 0.6, P3 0.8. A cell
outside the map is {{param:flood.susceptibility.unmapped}} and not zero, because "not studied" does not
mean "not floodable". Below {{param:flood.susceptibility.floor}} the score is 0.

Outside the map, for rain only, the value rises in flat towns, where a cloudburst
floods streets and underpasses:

```
rain susceptibility = {{param:flood.susceptibility.unmapped}} + ({{param:flood.pluvial_susceptibility.max}} − {{param:flood.susceptibility.unmapped}}) × town × flat
town = sealed soil / {{param:flood.pluvial_susceptibility.impervious_full}}   (at most 1)
flat = 1 − slope in degrees / {{param:flood.pluvial_susceptibility.flat_slope_deg}}   (at least 0)
```

### The rain push

```
ramp     = (rain − {{param:flood.pluvial.threshold_mm}}) / ({{param:flood.pluvial.saturation_mm}} − {{param:flood.pluvial.threshold_mm}})   (between 0 and 1)
wetness  = moisture / {{param:flood.pluvial.wet_soil}}   (at most 1; 0.5 if unknown)
damping  = {{param:flood.pluvial.dry_soil_factor}} + (1 − {{param:flood.pluvial.dry_soil_factor}}) × wetness
concrete = 1 + ({{param:flood.imperviousness.max_multiplier}} − 1) × sealed soil
push     = ramp × damping × concrete   (at most 1)
```

The rain that enters the ramp is the larger of two readings: the forecast over
the whole window, or the rain already fallen plus the forecast for the hours
left. Without the second, a cloudburst in progress would drop out of the
calculation while it falls.

**How rare** the fallen rain is at that point also counts: the push rises to 1
between {{param:flood.pluvial.observed.rarity.from_years}} and {{param:flood.pluvial.observed.rarity.full_years}} years of return period, that is how often such rain
happens there. A recent wildfire raises the push: the rule is in "Several hazards
together".

### The river push

```
ratio = forecast peak / ordinary high flow of that point of the river
push  = (ratio − {{param:flood.fluvial.normal_ratio}}) / ({{param:flood.fluvial.saturation_ratio}} − {{param:flood.fluvial.normal_ratio}})   (between 0 and 1)
```

The **ordinary high flow** is the discharge the river stays below for a share of
{{param:flood.fluvial.reference_percentile}} of the days, over {{param:flood.fluvial.reference_window_days}} days of data at that same point. So the Po
and a small stream are each judged by their own yardstick. Where the reference is
missing the river is "unknown", not "low".

### A flooding example

| Input | Value |
|---|---|
| Hydraulic class | P3, that is 0.8 |
| Forecast rain in 72 hours | 90 mm |
| Soil moisture | 0.28 |
| Sealed soil | 0.2 |
| Forecast discharge | 4 times the ordinary high flow |
| Rain already fallen, recent wildfires | none |

```
ramp     = (90 − 40) / (120 − 40)  = 0.625
wetness  = 0.28 / 0.35             = 0.8
damping  = 0.45 + 0.55 × 0.8       = 0.89
concrete = 1 + 0.6 × 0.2           = 1.12
rain     = 0.625 × 0.89 × 1.12     = 0.623

river    = (4 − 1.6) / (10 − 1.6)  = 0.286

score    = 0.8 × 0.623             = 0.498
```

The rain wins. 0.498 is in the **high** class.

**What it cannot do.**

- It does not know where the water channels itself: under the same rain it also
  lights up cells that will stay dry. That is the reason for the many false
  alarms.
- It looks ahead up to three days: it can be high under a clear sky.
- It knows nothing about broken levees, dams, blocked drains or pumps.
- The radar sees poorly in the mountains, and may miss a cloudburst.

> This score is not a flood warning: warnings are up to the national and regional
> authorities. Contains modified Copernicus Emergency Management Service
> information, {{anno}}.

**To go further.** The code:
[engine.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/flood/engine.py) and
[trigger.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/flood/trigger.py).
The values:
[flood.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/flood.yaml).
The book (in Italian): [chapter 4](https://agentengineering.it/limen/libro/04-i-motori/).

## Wildfires

**The weather decides, the terrain modulates: the score starts from the fire
weather index and lowers it where there is little to burn or the ground is
flat.**

```
score = normalised FWI × ({{param:wildfire.weights.base}} + {{param:wildfire.weights.fuel}} × fuel + {{param:wildfire.weights.slope}} × slope)

normalised FWI = FWI / {{param:wildfire.fwi.normalisation_max}}                 (at most 1)
slope          = degrees / {{param:wildfire.slope.saturation_deg}}             (at most 1)
```

It is a multiplication: under a January downpour no pine forest should look
dangerous. The fixed share {{param:wildfire.weights.base}} is the fire that comes from outside, and
the three weights add up to 1.

| Term | What it measures | Source |
|---|---|---|
| Temperature, humidity, wind | The weather at {{param:wildfire.fwi.ora_osservazione_utc}} UTC, solar noon in Italy | [Open-Meteo](#/fonti/open-meteo) |
| 24-hour rain | For past days the measured rain, otherwise the model's | [Protezione Civile radar and rain gauges](#/fonti/dpc-radar), [Open-Meteo](#/fonti/open-meteo) |
| Fuel | How well the land cover burns | [CORINE](#/fonti/corine) |
| Slope | Fire runs uphill | [terrain model](#/fonti/cnr-irpi-dtm) |

### The FWI chain

The **FWI** (Fire Weather Index) is the Canadian index also used by the European
service EFFIS. It is computed once a day and each day starts from the previous
one: that is why it is a chain.

| Code | What it says | Memory |
|---|---|---|
| FFMC | How dry needles, leaves and grass are on the surface | less than a day |
| DMC | How dry the layer below is | about 12 days |
| DC | How dry the deep soil is: drought | about 52 days |
| ISI | How fast the fire would run: FFMC and wind | the day |
| BUI | How much there is to burn: DMC and DC | the day |
| FWI | The intensity of the fire: ISI and BUI | the day |

```
today's FFMC, DMC, DC = yesterday's + today's weather
ISI = f(FFMC, wind)
BUI = f(DMC, DC)
FWI = f(ISI, BUI)
```

The equations are those published by Van Wagner in 1987 and are not adjusted:
they are in the code of the chain, at the end of the section. A new chain starts
from the spring values, FFMC {{param:wildfire.fwi.ffmc_start}}, DMC {{param:wildfire.fwi.dmc_start}} and DC {{param:wildfire.fwi.dc_start}}, and for the first
{{param:wildfire.fwi.spinup_days}} days the cell says that the codes are still settling. There is one chain
per weather node, one every {{param:wildfire.fwi.node_spacing_deg}} degrees.

### The fuel

| Land cover (CORINE) | Weight |
|---|---|
| Conifers | {{param:wildfire.fuel.by_clc_prefix.312}} |
| Mediterranean scrub | {{param:wildfire.fuel.by_clc_prefix.323}} |
| Mixed forest | {{param:wildfire.fuel.by_clc_prefix.313}} |
| Natural grassland | {{param:wildfire.fuel.by_clc_prefix.321}} |
| Broadleaved forest | {{param:wildfire.fuel.by_clc_prefix.311}} |
| Farmland | {{param:wildfire.fuel.by_clc_prefix.2}} |
| Towns | {{param:wildfire.fuel.by_clc_prefix.11}} |
| Bare rock | {{param:wildfire.fuel.by_clc_prefix.332}} |
| Water | {{param:wildfire.fuel.by_clc_prefix.5}} |
| Unknown cover | {{param:wildfire.fuel.default}} |

### A wildfire example

| Input | Value |
|---|---|
| Yesterday's codes | FFMC 88, DMC 60, DC 400 |
| Month | August |
| Temperature | 31 °C |
| Air humidity | 35% |
| Wind | 15 km/h |
| 24-hour rain | 0 mm |
| Land cover | Mediterranean scrub, that is 0.9 |
| Slope | 14 degrees |

```
FFMC = 91.7    DMC = 64.3    DC = 408.6
ISI  = 11.6    BUI = 92.3    FWI = 33.5

normalised FWI = 33.5 / 50 = 0.670
slope          = 14 / 35   = 0.4
terrain        = 0.25 + 0.6 × 0.9 + 0.15 × 0.4 = 0.85

score = 0.670 × 0.85 = 0.570
```

0.570 is in the **high** class. The same day on flat farmland would give
0.670 × 0.46 = 0.308, class "moderate".

**What it cannot do.**

- It says how a wildfire would spread **if it started**. It does not know whether
  one will start: the cause is almost always a person.
- It does not see fires in progress: the satellite shows those, in a separate
  layer.
- The land cover dates from 2018, and does not know whether the grass was cut.
- The codes have a memory: after a gap of more than {{param:wildfire.fwi.max_gap_days}} days the chain
  starts again from scratch and says so.

**To go further.** The code:
[the FWI chain](https://github.com/agent-engineering-studio/fwi-chain/blob/main/src/fwi_chain/chain.py) and
[engine.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/scoring/wildfire/engine.py).
The values:
[wildfire.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/wildfire.yaml).
The book (in Italian): [chapter 4](https://agentengineering.it/limen/libro/04-i-motori/).

## Several hazards together

**One hazard can prepare another, and a municipality can have two on the same
day: two rules handle the first case, a single number per municipality the
second.**

```
priority  = score × (1 + exposure)
attention = highest priority × (1 + {{param:cascades.attention.multi_hazard_bump}} × extra hazards)
```

**Exposure** says how much there is to lose nearby and goes from 0 to {{param:landslide.exposure.cap}}. The
"extra hazards" are those at least "moderate" beyond the first. A hazard that is
not measured stays out of the calculation; if none is measured, there is no index.

| Term | What it measures | Source |
|---|---|---|
| Score | The value of each hazard in the municipality's cells | the three previous sections |
| Homes | Whether the cell is built up or near a built-up area | [CORINE](#/fonti/corine) |
| Roads and railways | How close they are | [OpenStreetMap](#/fonti/osm-reti) |
| Months since the wildfire | When the fire touched the cell | [EFFIS](#/fonti/effis), [NASA FIRMS](#/fonti/firms) |

**The values in use** for exposure. The items add up; between two distances of
the same thing only the closer one counts:

| What is there | How much it adds |
|---|---|
| Built-up area in the cell | {{param:landslide.exposure.urban_here}} |
| Built-up area nearby | {{param:landslide.exposure.urban_near}} |
| Main road within {{param:landslide.exposure.road_strong_m}} m | {{param:landslide.exposure.road_strong}} |
| Main road within {{param:landslide.exposure.road_medium_m}} m | {{param:landslide.exposure.road_medium}} |
| Railway within {{param:landslide.exposure.rail_strong_m}} m | {{param:landslide.exposure.rail_strong}} |
| Railway within {{param:landslide.exposure.rail_medium_m}} m | {{param:landslide.exposure.rail_medium}} |

### Cascades

**After a wildfire the rain runs off instead of soaking in.** In flooding the
rain push, and only that, is multiplied by:

```
1 + ({{param:cascades.post_fire_flood.max_multiplier}} − 1) × e^(−(months − {{param:cascades.post_fire_flood.peak_months}})² / {{param:cascades.post_fire_flood.curve_denominator}})   (1 after {{param:cascades.post_fire_flood.window_months}} months)
```

In landslides the same wildfire enters through the term F. The two windows differ
because the soil absorbs water again before the roots grow back.

**The same rain can cause both a landslide and a flood.** Cells where at least
two hazards are "high" or above are listed together, as one case. It is a list
for those who query Limen through its tools: it changes no score.

### An attention index example

A municipality with landslide 0.51 and wildfire 0.30, both "moderate", and
flooding not measured. Its cells are near a built-up area and less than one
kilometre from a main road: exposure 0.5 + 0.3 = 0.8.

```
landslide priority = 0.51 × 1.8 = 0.918
wildfire priority  = 0.30 × 1.8 = 0.540
extra hazards      = 1
attention = 0.918 × (1 + 0.15 × 1) = 1.056
```

The index can exceed 1: it is there to rank municipalities, it is not a score and
has no class.

**What it cannot do.** The index does not say which hazard to look at: the three
scores next to it do. Exposure counts homes and roads, not the people present at
that moment. A landslide that dams a river, or other chains of events, are not
computed.

**To go further.** The code:
[attention.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/cascades/attention.py) and
[rules.py](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/cascades/rules.py).
The values:
[cascades.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/hazards/cascades.yaml).
The book (in Italian): [chapter 4](https://agentengineering.it/limen/libro/04-i-motori/).

## The 24-72 hour forecast

**The forecast is the same calculation as now, done with the forecast weather:
there is no different algorithm for the future.**

```
score in H hours = hazard formula (terrain, weather forecast for now + H)
H = 24, 48, 72
```

| Term | What it measures | Source |
|---|---|---|
| Terrain | The same as now: it does not change in three days | the maps in the hazard's section |
| Rain, wind, humidity, temperature | The values forecast by the weather model | [Open-Meteo](#/fonti/open-meteo) |
| River discharge | The forecast discharge | [GloFAS](#/fonti/glofas) |
| Drought codes | The FWI chain carried forward day by day on the forecast weather | [Open-Meteo](#/fonti/open-meteo) |

**The values in use.** The calculation starts four times a day, at 02:20, 08:20,
14:20 and 20:20 UTC. For each cell the future hours are kept only if at least
"moderate"; for each municipality with at least one measured cell they are all
kept.

**An example.** Take the cell of the landslide example. If 60 mm are forecast for
the 24 hours ending the day after tomorrow at this time, and the rest is as
there, the score at +48 hours is 0.508, "moderate". If six hours later the
forecast drops to 40 mm, the new score is 0.34, "low", and that time disappears
from the highlighted cells.

**What it cannot do.**

- It inherits all the errors of the weather forecast, which grow with the hours.
  The score does not say how uncertain it is.
- Rain already measured by the radar enters only the calculation of now.
- For landslides the rain of the month stays at today's value, so several rainy
  days in a row are underestimated.
- For flooding the +24 hour value looks at the 72 hours after that moment: for
  rain in the next few hours, use the current figure.
- A cell with no future value is "forecast below moderate" only if the
  calculation succeeded; otherwise it is not measured.

**To go further.** The code:
[forecast.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/agents/workflows/forecast.py) and
[forecast_history.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/agents/workflows/forecast_history.py).
The book (in Italian): [chapter 7, how it runs](https://agentengineering.it/limen/libro/07-come-gira/) and
[chapter 16, uncertainty](https://agentengineering.it/limen/libro/16-incertezza/).

## The alert per municipality

**Decisions are made by municipality (comune): for each municipality and hazard
we take the highest value of the day and compare it with a threshold.**

```
value of the day = the highest score among the municipality's measured cells, over the hours of the day
above threshold  = value of the day ≥ threshold
```

| Term | What it measures | Source |
|---|---|---|
| Cells of the municipality | Which squares belong to the municipality | [ISTAT boundaries](#/fonti/istat) |
| Score | The value of now, or the one forecast at 24, 48 and 72 hours | the previous sections |
| Threshold | The limit from which "moderate" starts | Limen's configuration |

**The values in use:**

| Hazard | Threshold | Hours after which a measurement is old |
|---|---|---|
| Landslides | {{param:alert_rule.landslide.cutoff}} | {{param:alert_rule.max_staleness_hours.landslide}} |
| Flooding | {{param:alert_rule.flood.cutoff}} | {{param:alert_rule.max_staleness_hours.flood}} |
| Wildfires | {{param:alert_rule.wildfire.cutoff}} | {{param:alert_rule.max_staleness_hours.wildfire}} |

These are the starting rules. Limen's laboratory can propose a different one: it
counts only if it passes checks written beforehand, and if it cannot be read the
system goes back to these.

**An example.** A municipality has three cells. For landslides, today, the first
reached 0.22, the second 0.41, the third is not measured. The value of the day is
0.41, above 0.35: the municipality is above the threshold. If none of the three
were measured the municipality would be grey, not "below the threshold".

**What it cannot do.**

- One cell is enough: a large, mountainous municipality exceeds the threshold
  more often than a small one.
- A municipality above the threshold stays there until midnight, even if the rain
  has stopped.
- By default notices still go out per cell: the state of the municipality is
  information. And in no case is it the official alert, which is in the
  [Protezione Civile bulletin](#/fonti/dpc-bollettini).

**To go further.** The code:
[comune_alerts.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/core/comune_alerts.py).
The values:
[alert_rule.yaml](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/config/alert_rule.yaml).
The book (in Italian): [chapter 7](https://agentengineering.it/limen/libro/07-come-gira/) and
[chapter 20, municipalities](https://agentengineering.it/limen/libro/20-comuni/).

## Machine learning in the shadow

**Next to the formula a model that learns from past events can run: it is
measured at night, in the shadow, and neither colours the map nor sends
notices.**

```
probability = calibration(decision trees(cell data))
the map always shows the formula, until the model passes every test
```

**Decision trees** (LightGBM) are many questions in a row, such as "is the slope
above 20 degrees?", learned from examples. **Calibration** makes probabilities
consistent on the training sample, where one case in six is real. On the ground,
where they are very rare, 0.20 does not mean 20 times out of a hundred.

| Term | What it measures | Source |
|---|---|---|
| Cell data | The same inputs as the formula | the previous sections |
| Ground movement | Millimetres per year seen by satellite, for landslides only | [EGMS](#/fonti/egms) |
| Real events | Where and when it happened: landslides, floods, wildfires | [e-ITALICA](#/fonti/italica), [Copernicus EMS](#/fonti/cems-rapid-mapping), [NASA FIRMS](#/fonti/firms) |

The machine learning model exists for landslides and wildfires. There is none for
flooding yet: there only the formula works.

**The values in use.** To be judged suitable the model must beat the formula and
pass each of these thresholds:

| Test | Threshold |
|---|---|
| Putting real cases at the top (AUC-PR) | at least 0.55 |
| Honest probabilities (Brier, lower is better) | at most 0.20 |
| Events found | at least 0.70 |
| False alarms | at most 0.30 |
| Mean lead time | at least 18 hours |

The last three are measured with no more territory on alert than the formula:
otherwise whoever lights up more would win.

It must also find at least the events the formula finds. For landslides the
false-alarm limit cannot be reached at this scale today: no model can pass until
it is revised.

**An example.** Italy is divided into squares of half a degree. The model learns
on some squares and is tested on others, whole. If it learned from one cell and
were tested on the one next to it, it would look brilliant just for having
recognised the place. In July 2026 the landslide model ran in the shadow for
three days. No source was recording landslides in those days, so nobody can say
which was right, and it was not promoted.

**What it cannot do.** It is off by default and today the formula decides. It
learns only from what was recorded, and where landslides are not surveyed it
believes there are none. A probability and a score are two different scales: they
are not compared class by class. Putting it into service remains a command given
by a person.

**To go further.** The code:
[promozione.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/ml/promozione.py) and
[ml_engine.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/core/scoring/ml_engine.py).
The book (in Italian): [chapter 6, machine learning and AI](https://agentengineering.it/limen/libro/06-ml-e-ai/).

## How we measure whether it works

**We replay the past and always look at two numbers together: how many real events
had been flagged beforehand, and how often Limen flags anyway.**

```
events found (hit rate) = real events with an alert before / real events
base rate               = share of cells and days on alert anyway
ratio                   = events found / base rate
false alarms            = alerts with no event / alerts
```

Someone who said "danger" every day would find every event. The ratio does not
say how much better than chance Limen does: events are searched over three days,
the base rate counts one. A hit rate without a base rate cannot be read.

| Term | What it measures | Source |
|---|---|---|
| Real landslides | Rain-triggered landslides with a date | [e-ITALICA](#/fonti/italica), [FraneItalia](#/fonti/franeitalia) |
| Real floods | Flooded areas seen by satellite | [Copernicus EMS](#/fonti/cems-rapid-mapping) |
| Real wildfires | Perimeters of burnt areas | [EFFIS](#/fonti/effis) |
| Weather at the time | The forecast as it was issued, or the reanalysis | [Open-Meteo](#/fonti/open-meteo), [reanalysis](#/fonti/rianalisi) |

**The measured values.** Each row has its own date and its own version of the
formula: a change made after that date is not included here.

| Hazard and test | Version | Events found | Base rate | False alarms |
|---|---|---|---|---|
| Flooding, Emilia-Romagna, September-October 2024, class "high" | 1.3.0 | 77% | 7% | 78% |
| Flooding, Lombardia 2024-25, class "high" | 1.3.0 | 80% | 8% | 43% |
| Wildfires, five southern regions, June-September 2025, class "high" | 1.1.0 | 74% (2,624 cells out of 3,568) | 40% | over 99% |
| Landslides, twelve regions and months from 2008 to 2019, per municipality, class "moderate" | 1.1 | 74% | 9.7% per day | over 98% per cell |

- The flood tests use version 1.3.0 of the formula, not today's. In
  Emilia-Romagna there are only two events. In real use, by early December 2026,
  Limen had anticipated 8 out of 15.
- Flood false alarms count only the days watched by the satellite.
- For wildfires the version in use is 1.1.1. Depending on the region, 25 to 54%
  of cell-days are on alert.
- In wildfires almost every alert is "false" because on a dangerous day one cell
  in many thousands burns.
- In the twelve months with the most landslides, one per region, and with rain
  already measured, the formula finds 232 of 312 affected municipalities (74%),
  with on average 9.7% of municipalities on alert each day; five regions exceed
  10%. In real use, between November and early December 2026, it anticipated 2
  out of 31: the test is not passed yet.
- The landslide result changes a lot from place to place: 2 municipalities out of
  19 in Lazio in May 2010, 35 out of 41 in Piemonte in April 2009. The reports
  declare version 1, with the 1.1 rules switched on separately.
- The target per municipality is to find a share of {{param:landslide.calibration.backtest.comuni.obiettivo}} of the events, in the {{param:landslide.calibration.backtest.comuni.finestra_ore}} hours
  before, with at most a share of {{param:landslide.calibration.backtest.comuni.carico_massimo}} of municipality-days on alert. **It has not
  been reached.**

**An example.** Out of 200 real wildfires, 120 had their cell at "high" in the
three days before: events found 120 / 200 = 60%. In the same months, in any cell
on any day, "high" appeared 20% of the time: ratio 60 / 20 = 3. The ratio is for
comparing two versions of the same test.

**What it cannot do.**

- The truth is incomplete: the satellite does not see every flood and many
  landslides have no date. Where nobody looked, an alert is "not verifiable", not
  false.
- A test on the past does not guarantee next season.
- The tests use slightly different definitions from one hazard to another: read
  the figures in the table row by row, not as a ranking.

**To go further.** The full reports:
[Emilia-Romagna](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_flood_it-emilia-romagna_2023-04-18_2024-10-23.md),
[Lombardia](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_flood_it-lombardia_2024-04-30_2025-09-25.md),
wildfires:
[Basilicata](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-basilicata_2025-06-01_2025-09-30.md),
[Calabria](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-calabria_2025-06-01_2025-09-30.md),
[Puglia](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-puglia_2025-06-01_2025-09-30.md),
[Sardegna](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-sardegna_2025-06-01_2025-09-30.md),
[Sicilia](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/backtest_wildfire_it-sicilia_2025-06-01_2025-09-30.md);
[landslides in real use](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/limen90-audit.md);
for landslides the twelve tests, the files named "relativa-cancello-0.6", are in
[docs/misure](https://github.com/agent-engineering-studio/limen/tree/main/docs/misure).
The code of the comparison:
[benchmark.py](https://github.com/agent-engineering-studio/limen/blob/main/src/limen/core/benchmark.py).
The book (in Italian): [chapter 5, measuring before changing](https://agentengineering.it/limen/libro/05-misurare/).
