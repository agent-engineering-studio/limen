// Il libro contestuale (#846): per ogni concetto che la UI mostra, una
// spiegazione breve, la formula quando c'è, e dove leggerne di più.
//
// Le formule sono **simboliche**: nessun peso né soglia è scritto qui. I
// numeri vivono in `config/hazards/<pericolo>.yaml`, e ogni formula elenca le
// chiavi YAML che usa: `knowledge.test.ts` fallisce se una di quelle chiavi
// sparisce, così una formula non può restare a descrivere un motore che non
// c'è più. Le formule ricalcano i motori di limen-core
// (`limen_core.scoring.engine`, `.flood.engine`, `.wildfire.engine`,
// `limen_core.cascades.attention`).
//
// I link vanno a due posti: la sezione di `#/come-funziona` (stessa ancora
// in italiano e in inglese, perché `DocPage` usa le ancore italiane) e il
// capitolo del libro pubblicato, che è solo in italiano. Le ancore sono
// verificate dal test contro i Markdown del repository.

import { config } from "./env";
import type { Lingua } from "./i18n";

export type HazardFile = "landslide" | "flood" | "wildfire" | "cascades";

/** Una chiave dello YAML di un pericolo, con il percorso a punti. */
export interface YamlKey {
  readonly file: HazardFile;
  readonly path: string;
}

export interface BookRef {
  /** Il file del capitolo in `docs/book/`, senza `.md`. */
  readonly chapter: string;
  /** L'ancora del titolo, come la genera Zensical (Python-Markdown `toc`). */
  readonly anchor: string;
}

export interface Concept {
  readonly title: Record<Lingua, string>;
  readonly short: Record<Lingua, string>;
  /** Testo semplice, letto così com'è anche da uno screen reader. */
  readonly formula?: Record<Lingua, string>;
  readonly yaml?: readonly YamlKey[];
  /** L'ancora della sezione di `#/come-funziona`. */
  readonly guide: string;
  readonly book?: BookRef;
}

const y = (file: HazardFile, ...paths: string[]): YamlKey[] =>
  paths.map((path) => ({ file, path }));

export const CONCEPTS = {
  "landslide.score": {
    title: { it: "Punteggio frana", en: "Landslide score" },
    short: {
      it: "Una somma pesata: il posto (S) e la pioggia (M) contano di più, terremoto (E), fuoco (F) e acqua (H) aggiungono la loro quota. Senza un innesco atteso il terreno da solo non supera il tetto del cancello.",
      en: "A weighted sum: the place (S) and the rain (M) count most, earthquake (E), fire (F) and water (H) add their share. Without an expected trigger the terrain alone does not rise above the gate's cap.",
    },
    formula: {
      it: "punteggio = w_S·S + w_M·M + w_E·E + w_F·F + w_H·H\ncon un sensore di spostamento: w_K·K + (1 − w_K)·(somma sopra)\nsenza innesco (innesco ≤ soglia, E = 0): min(punteggio, tetto)",
      en: "score = w_S·S + w_M·M + w_E·E + w_F·F + w_H·H\nwith a displacement sensor: w_K·K + (1 − w_K)·(sum above)\nno trigger (trigger ≤ threshold, E = 0): min(score, cap)",
    },
    yaml: [
      ...y(
        "landslide",
        "weights.static",
        "weights.meteo",
        "weights.seismic",
        "weights.fire",
        "weights.hydrology",
        "kinematic.weights.k",
        "cancello_innesco.soglia",
        "cancello_innesco.tetto",
      ),
    ],
    guide: "frane-una-somma-pesata",
    book: {
      chapter: "04-i-motori",
      anchor: "la-frana-un-versante-fragile-che-riceve-troppa-pioggia",
    },
  },
  "landslide.s": {
    title: { it: "S · il posto", en: "S · the place" },
    short: {
      it: "Quanto il versante è predisposto a cedere: frane già censite (IFFI) entro 500 m, pendenza, classe di pericolosità PAI e litologia. Non cambia con il tempo.",
      en: "How prone the slope is to fail: catalogued landslides (IFFI) within 500 m, slope, PAI hazard class and lithology. It does not change with the weather.",
    },
    formula: {
      it: "S = a·min(frane IFFI / n_sat, 1) + b·min(pendenza / pendenza_sat, 1) + c·PAI + d·litologia",
      en: "S = a·min(IFFI landslides / n_sat, 1) + b·min(slope / slope_sat, 1) + c·PAI + d·lithology",
    },
    yaml: y(
      "landslide",
      "static.weights.iffi_density",
      "static.weights.slope",
      "static.weights.pai",
      "static.weights.litho_weight",
      "static.iffi_density_saturation",
      "static.slope_saturation_deg",
      "static.lithology.default",
    ),
    guide: "frane-una-somma-pesata",
    book: {
      chapter: "04-i-motori",
      anchor: "la-frana-un-versante-fragile-che-riceve-troppa-pioggia",
    },
  },
  "landslide.m": {
    title: { it: "M · la pioggia", en: "M · the rain" },
    short: {
      it: "L'innesco: la pioggia delle ultime 24 ore rispetto a quella eccezionale per quel punto (o alla soglia di Caine dove manca il riferimento), la pioggia dei giorni prima e l'umidità del suolo.",
      en: "The trigger: the last 24 hours of rain against what is exceptional at that point (or Caine's threshold where no reference exists), the rain of the days before and soil moisture.",
    },
    formula: {
      it: "M = a·innesco + b·pioggia antecedente + c·umidità del suolo\ninnesco = pioggia 24 h / riferimento del nodo (q999), oppure eccesso sulla curva di Caine",
      en: "M = a·trigger + b·antecedent rain + c·soil moisture\ntrigger = 24 h rain / node reference (q999), or excess over Caine's curve",
    },
    yaml: y(
      "landslide",
      "meteo.weights.caine",
      "meteo.weights.api",
      "meteo.weights.soil",
      "cumulata.window_hours",
      "cumulata.saturazione",
      "api.horizon_days",
      "api.decay_k",
      "soil.sigmoid_center",
    ),
    guide: "frane-una-somma-pesata",
    book: { chapter: "04-i-motori", anchor: "la-soglia-di-pioggia" },
  },
  "landslide.e": {
    title: { it: "E · il terremoto", en: "E · the earthquake" },
    short: {
      it: "Lo scuotimento al suolo dei terremoti recenti abbastanza forti, che si spegne nei giorni successivi.",
      en: "The ground shaking of recent, strong enough earthquakes, fading over the following days.",
    },
    formula: {
      it: "PGA = Σ PGA_evento · e^(−Δt / τ)\nE = sigmoide((PGA − PGA_soglia) / PGA_scala)",
      en: "PGA = Σ PGA_event · e^(−Δt / τ)\nE = sigmoid((PGA − PGA_threshold) / PGA_scale)",
    },
    yaml: y(
      "landslide",
      "seismic.tau_days",
      "seismic.min_magnitude",
      "seismic.lookback_days",
      "seismic.pga_threshold_g",
      "seismic.pga_scale_g",
    ),
    guide: "frane-una-somma-pesata",
    book: { chapter: "04-i-motori", anchor: "terremoti-incendi-sensori" },
  },
  "landslide.f": {
    title: { it: "F · il fuoco", en: "F · the fire" },
    short: {
      it: "Un versante bruciato perde le radici che lo tengono: l'effetto cresce fino a qualche mese dopo l'incendio e si spegne oltre la finestra.",
      en: "A burnt slope loses the roots that hold it: the effect grows for a few months after the fire and ends past the window.",
    },
    formula: {
      it: "F = e^(−(mesi − picco)² / denominatore), 0 oltre la finestra",
      en: "F = e^(−(months − peak)² / denominator), 0 past the window",
    },
    yaml: y(
      "landslide",
      "post_fire.peak_months",
      "post_fire.curve_denominator",
      "post_fire.window_months_max",
    ),
    guide: "frane-una-somma-pesata",
    book: { chapter: "04-i-motori", anchor: "terremoti-incendi-sensori" },
  },
  "landslide.h": {
    title: { it: "H · l'acqua", en: "H · the water" },
    short: {
      it: "La pericolosità idraulica della zona (mosaico ISPRA), spinta dalla pioggia prevista, dalla piena dei fiumi e dalle mareggiate.",
      en: "The area's hydraulic hazard (ISPRA mosaic), pushed up by forecast rain, river floods and storm surges.",
    },
    formula: {
      it: "H = min(classe idraulica + spinta della previsione, 1)",
      en: "H = min(hydraulic class + forecast push, 1)",
    },
    yaml: y("landslide", "flood_forecast.hazard_uplift", "flood_forecast.discharge_ratio_center"),
    guide: "frane-una-somma-pesata",
    book: { chapter: "04-i-motori", anchor: "terremoti-incendi-sensori" },
  },
  "landslide.k": {
    title: { it: "K · il movimento", en: "K · the movement" },
    short: {
      it: "Solo dove un sensore misura lo spostamento del versante: la velocità e l'accelerazione dicono se sta già scivolando.",
      en: "Only where a sensor measures the slope's displacement: velocity and acceleration say whether it is already sliding.",
    },
    formula: {
      it: "K = sigmoide((velocità − v_soglia) / σ_v)",
      en: "K = sigmoid((velocity − v_threshold) / σ_v)",
    },
    yaml: y("landslide", "kinematic.v_threshold_mmd", "kinematic.sigma_v", "kinematic.weights.k"),
    guide: "frane-una-somma-pesata",
    book: { chapter: "04-i-motori", anchor: "terremoti-incendi-sensori" },
  },
  "flood.score": {
    title: { it: "Punteggio allagamento", en: "Flooding score" },
    short: {
      it: "Il posto per la spinta più forte: la suscettibilità moltiplica il maggiore fra pioggia e fiume. È un massimo, non una somma: due segnali moderati non ne fanno uno severo.",
      en: "The place times the strongest push: susceptibility multiplies the larger of rain and river. A maximum, not a sum: two moderate signals do not make a severe one.",
    },
    formula: {
      it: "punteggio = suscettibilità × max(pioggia, fiume)\n0 se la suscettibilità è sotto la soglia minima",
      en: "score = susceptibility × max(rain, river)\n0 if susceptibility is below the floor",
    },
    yaml: y("flood", "susceptibility.unmapped", "susceptibility.floor"),
    guide: "allagamenti-il-posto-per-la-spinta-piu-forte",
    book: {
      chapter: "04-i-motori",
      anchor: "lalluvione-un-posto-allagabile-e-lacqua-che-arriva",
    },
  },
  "flood.susceptibility": {
    title: { it: "Suscettibilità", en: "Susceptibility" },
    short: {
      it: "Quanto la cella è allagabile secondo il mosaico ISPRA. Fuori dalle zone studiate vale un minimo prudente, non zero: «non studiato» non è «non allagabile».",
      en: "How floodable the cell is according to the ISPRA mosaic. Outside the studied areas it takes a cautious minimum, not zero: «not studied» is not «not floodable».",
    },
    formula: {
      it: "suscettibilità = classe ISPRA, oppure il valore di ripiego fuori mappa",
      en: "susceptibility = ISPRA class, or the fallback value off the map",
    },
    yaml: y("flood", "susceptibility.unmapped", "susceptibility.floor"),
    guide: "allagamenti-il-posto-per-la-spinta-piu-forte",
    book: {
      chapter: "04-i-motori",
      anchor: "lalluvione-un-posto-allagabile-e-lacqua-che-arriva",
    },
  },
  "flood.pluvial": {
    title: { it: "Pioggia", en: "Rain" },
    short: {
      it: "La pioggia della finestra (prevista, o già caduta più prevista nelle ore che restano: vale la maggiore) fra la soglia e la saturazione; smorzata dal suolo asciutto, amplificata dal suolo cementato.",
      en: "The window's rain (forecast, or already fallen plus forecast over the hours left: the larger counts) between threshold and saturation; damped by dry soil, amplified by sealed ground.",
    },
    formula: {
      it: "pioggia = rampa(mm; soglia, saturazione) × (f_secco + (1 − f_secco)·umidità) × impermeabilizzazione",
      en: "rain = ramp(mm; threshold, saturation) × (f_dry + (1 − f_dry)·wetness) × imperviousness",
    },
    yaml: y(
      "flood",
      "pluvial.threshold_mm",
      "pluvial.saturation_mm",
      "pluvial.window_hours",
      "pluvial.wet_soil",
      "pluvial.dry_soil_factor",
      "imperviousness.max_multiplier",
    ),
    guide: "allagamenti-il-posto-per-la-spinta-piu-forte",
    book: { chapter: "04-i-motori", anchor: "la-minaccia-della-pioggia" },
  },
  "flood.fluvial": {
    title: { it: "Fiume", en: "River" },
    short: {
      it: "La portata prevista (GloFAS) divisa per la piena ordinaria di quel corso d'acqua. Un fiume senza riferimento è «non so», non «basso».",
      en: "The forecast discharge (GloFAS) divided by that watercourse's ordinary high flow. A river with no reference is «unknown», not «low».",
    },
    formula: {
      it: "fiume = rampa(Q / Q_riferimento; rapporto ordinario, saturazione)",
      en: "river = ramp(Q / Q_reference; ordinary ratio, saturation)",
    },
    yaml: y(
      "flood",
      "fluvial.normal_ratio",
      "fluvial.saturation_ratio",
      "fluvial.reference_percentile",
    ),
    guide: "allagamenti-il-posto-per-la-spinta-piu-forte",
    book: { chapter: "04-i-motori", anchor: "la-minaccia-del-fiume" },
  },
  "wildfire.score": {
    title: { it: "Punteggio incendio", en: "Wildfire score" },
    short: {
      it: "Il tempo decide, il terreno modula: l'indice meteo (FWI) moltiplica il terreno. Con tempo umido nessuna pineta risulta pericolosa. È il pericolo potenziale, non la probabilità che parta un fuoco.",
      en: "The weather decides, the terrain modulates: the weather index (FWI) multiplies the terrain. In wet weather no pine forest scores as dangerous. It is the potential hazard, not the probability that a fire starts.",
    },
    formula: {
      it: "punteggio = FWI_norm × (w_base + w_comb·combustibile + w_pend·pendenza)",
      en: "score = FWI_norm × (w_base + w_fuel·fuel + w_slope·slope)",
    },
    yaml: y("wildfire", "weights.base", "weights.fuel", "weights.slope"),
    guide: "incendio-il-tempo-modulato-dal-terreno",
    book: {
      chapter: "04-i-motori",
      anchor: "lincendio-il-tempo-decide-il-bosco-modula",
    },
  },
  "wildfire.fwi": {
    title: { it: "FWI · il tempo", en: "FWI · the weather" },
    short: {
      it: "Il Fire Weather Index (Van Wagner 1987), lo stesso di Copernicus EFFIS: una catena giornaliera di codici di umidità dei combustibili, più il vento, normalizzata sul valore «estremo».",
      en: "The Fire Weather Index (Van Wagner 1987), the same as Copernicus EFFIS: a daily chain of fuel-moisture codes, plus wind, normalised on the «extreme» value.",
    },
    formula: {
      it: "FWI_norm = min(FWI / FWI_max, 1)",
      en: "FWI_norm = min(FWI / FWI_max, 1)",
    },
    yaml: y("wildfire", "fwi.normalisation_max", "fwi.node_spacing_deg", "fwi.max_gap_days"),
    guide: "incendio-il-tempo-modulato-dal-terreno",
    book: {
      chapter: "04-i-motori",
      anchor: "il-tempo-da-incendio-una-catena-di-giorni",
    },
  },
  "wildfire.fuel": {
    title: { it: "Combustibile", en: "Fuel" },
    short: {
      it: "Quanto brucia la copertura del suolo (CORINE): un valore per classe, tarato sugli incendi veri.",
      en: "How readily the land cover (CORINE) burns: one value per class, calibrated on real fires.",
    },
    formula: {
      it: "combustibile = valore della classe CORINE, o il valore di ripiego",
      en: "fuel = value of the CORINE class, or the default value",
    },
    yaml: y("wildfire", "fuel.default", "fuel.by_clc_prefix"),
    guide: "incendio-il-tempo-modulato-dal-terreno",
    book: {
      chapter: "04-i-motori",
      anchor: "i-pesi-del-combustibile-ritoccati-sugli-incendi-veri",
    },
  },
  "wildfire.slope": {
    title: { it: "Pendenza", en: "Slope" },
    short: {
      it: "Il fuoco risale il pendio: la propagazione cresce con la pendenza, fino alla saturazione.",
      en: "Fire runs uphill: spread grows with slope, up to saturation.",
    },
    formula: {
      it: "pendenza = min(gradi / gradi_sat, 1)",
      en: "slope = min(degrees / degrees_sat, 1)",
    },
    yaml: y("wildfire", "slope.saturation_deg"),
    guide: "incendio-il-tempo-modulato-dal-terreno",
    book: {
      chapter: "04-i-motori",
      anchor: "lincendio-il-tempo-decide-il-bosco-modula",
    },
  },
  unmeasured: {
    title: { it: "Non misurato", en: "Not measured" },
    short: {
      it: "Il dato che quel pericolo richiede non è arrivato. Per un motore che moltiplica l'assenza darebbe zero, indistinguibile da una cella calma: per questo è grigio, ed esce da ogni conteggio. Grigio non vuol dire tranquillo.",
      en: "The data this hazard needs did not arrive. For a multiplying engine its absence would give zero, indistinguishable from a calm cell: that is why it is grey, and left out of every count. Grey does not mean calm.",
    },
    guide: "grigio-non-vuol-dire-tranquillo",
    book: {
      chapter: "04-i-motori",
      anchor: "una-regola-sola-per-tutti-e-tre-misurato-prima-di-colorare",
    },
  },
  attention: {
    title: { it: "Indice di attenzione", en: "Attention index" },
    short: {
      it: "Un numero per comune che dice quali guardare per primi: il pericolo peggiore pesato per l'esposizione, con un incremento se più pericoli sono almeno moderati. I pericoli non misurati restano fuori; se nessuno è misurato, l'indice è «non misurato», mai zero.",
      en: "One number per municipality saying which to look at first: the worst hazard weighted by exposure, with a bump when several hazards are at least moderate. Unmeasured hazards stay out; if none is measured the index is «not measured», never zero.",
    },
    formula: {
      it: "priorità = punteggio × (1 + esposizione)\nattenzione = max(priorità) × (1 + incremento·(n_oltre_soglia − 1))",
      en: "priority = score × (1 + exposure)\nattention = max(priority) × (1 + bump·(n_over_threshold − 1))",
    },
    yaml: [
      ...y("cascades", "attention.multi_hazard_bump", "attention.min_level"),
      ...y("landslide", "exposure.urban_here"),
    ],
    guide: "la-lista-dei-comuni",
    book: {
      chapter: "04-i-motori",
      anchor: "un-numero-per-comune-lindice-di-attenzione",
    },
  },
  leadTime: {
    title: { it: "Anticipo", en: "Lead time" },
    short: {
      it: "Quante ore prima di un evento vero Limen aveva già acceso il suo comune: il traguardo è almeno «Moderato» nelle 72 ore prima.",
      en: "How many hours before a real event Limen had already lit up its municipality: the target is at least «Moderate» within the 72 hours before.",
    },
    formula: {
      it: "anticipo = ora dell'evento − prima ora con il comune almeno «Moderato»",
      en: "lead time = event time − first hour with the municipality at least «Moderate»",
    },
    guide: "come-si-misura-una-previsione-di-disastri",
    book: { chapter: "05-misurare", anchor: "rigiocare-il-passato" },
  },
  baseRate: {
    title: { it: "Tasso di base", en: "Base rate" },
    short: {
      it: "Quanto spesso il sistema segnala comunque. Un tasso di successo senza tasso di base non si legge: chi accende tutto prende ogni evento senza dire niente.",
      en: "How often the system raises a flag anyway. A hit rate without a base rate is unreadable: whoever lights everything catches every event and says nothing.",
    },
    formula: {
      it: "tasso di base = giorni-comune segnalati / giorni-comune totali\ncapacità di distinguere = tasso di successo / tasso di base",
      en: "base rate = flagged municipality-days / all municipality-days\ndiscrimination = hit rate / base rate",
    },
    guide: "come-si-misura-una-previsione-di-disastri",
    book: { chapter: "05-misurare", anchor: "lindovino-che-non-sbaglia-mai" },
  },
  eventsAtlas: {
    title: { it: "Atlante degli eventi", en: "Events atlas" },
    short: {
      it: "Ogni evento vero del registro, colto o mancato, con le sue fonti e il denominatore. Un caso dice luogo, periodo, fonti disponibili prima della previsione ed esito; un archivio di casi non è da solo un campione rappresentativo.",
      en: "Every real event in the register, caught or missed, with its sources and the denominator. A case states place, period, sources available before the forecast and outcome; an archive of cases is not by itself a representative sample.",
    },
    guide: "i-dati-di-verita-per-sapere-se-funziona",
    book: { chapter: "18-atlante-eventi", anchor: "come-si-legge-un-caso" },
  },
  weatherRun: {
    title: { it: "Corsa di un modello meteo", en: "Weather model run" },
    short: {
      it: "Ogni modello riparte più volte al giorno da una fotografia dell'atmosfera: ogni partenza è una corsa, che arriva ore dopo la sua inizializzazione. Una corsa che non arriva più è un modello fermo, non «niente pioggia».",
      en: "Each model restarts several times a day from a snapshot of the atmosphere: each start is a run, which arrives hours after its initialisation. A run that stops arriving is a stalled model, not «no rain».",
    },
    guide: "i-dati-veloci-cosa-sta-succedendo",
    book: { chapter: "22-meteo-autonomo", anchor: "la-corsa" },
  },
} as const satisfies Record<string, Concept>;

export type ConceptId = keyof typeof CONCEPTS;

export function concept(id: ConceptId): Concept {
  return CONCEPTS[id];
}

/** Il concetto di un componente della scheda, se il registro lo conosce. */
export function componentConcept(hazard: string, key: string): ConceptId | null {
  const chiave = `${hazard}.${key === "fwi_norm" ? "fwi" : key}`;
  return chiave in CONCEPTS ? (chiave as ConceptId) : null;
}

export function guideHref(c: Concept): string {
  return `#/come-funziona/${c.guide}`;
}

export function bookHref(ref: BookRef, base: string = config.bookUrl): string {
  return `${base}${ref.chapter}/#${ref.anchor}`;
}
