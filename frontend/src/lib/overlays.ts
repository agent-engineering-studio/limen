// I livelli di contesto della mappa, per pericolo, in un posto solo.
//
// Il pannello e la mappa li leggevano da due elenchi separati, e lo stato
// acceso/spento viveva solo nel pannello: quando la mappa si ricostruiva —
// a ogni cambio di pericolo — i livelli tornavano spenti mentre la casella
// restava spuntata. Ora l'elenco è questo, e lo stato sta in `App`.
//
// Per ogni pericolo due livelli, la stessa coppia: dove la **pericolosità**
// è mappata ufficialmente, e dove l'evento è **già successo**. Per le frane
// erano gli unici due; alluvione e incendio avevano i dati nel database — le
// tile le pubblicava già pg_tileserv — e nessun interruttore.

import { config } from "./env";
import type { Lingua } from "./i18n";
import type { LivelloAllerta } from "../types";
import { COLORE_IGNOTO, RISK_CLASSES, RISK_LABEL_BY_LEVEL } from "./risk-colors";
import { COLORE_LIVELLO } from "./stazioni";

export type GruppoOverlay =
  | "limen"
  | "dati"
  | "ufficiale"
  | "landslide"
  | "flood"
  | "wildfire"
  | "cittadini";

export interface Overlay {
  /** Chiave dello stato acceso/spento. */
  id: string;
  gruppo: GruppoOverlay;
  label: string;
  fonte: string;
  /** I livelli MapLibre che l'interruttore accende insieme. */
  layerIds: readonly string[];
  /** Da che zoom il livello compare: sotto, la sorgente non chiede tile —
   *  peserebbero troppo, o il dato è più fine di un pixel. Il pannello lo
   *  dice quando il livello è acceso e la mappa è più lontana. */
  minzoom?: number;
  /** L'ultimo zoom a cui la sorgente chiede tile nuove a pg_tileserv: oltre,
   *  MapLibre ingrandisce quelle che ha. Non nasconde il livello. */
  maxzoom?: number;
  /** Le classi, per la legenda accanto all'interruttore. */
  classi?: readonly { colore: string; label: string }[];
  /** Nome, fonte e classi in inglese, nello stesso ordine. */
  en: { label: string; fonte: string; classi?: readonly string[] };
  /** Nome e fonte quando l'allerta per comune è pubblica (`ALERT__LEVEL=comune`,
   *  R34). Senza, o con `cell`, valgono `label` e `fonte`. */
  comune?: Record<Lingua, { label: string; fonte: string }>;
  /** Ogni quanto cambia il dato, per il catalogo dei livelli (#844). */
  cadenza: Record<Lingua, string>;
  /** La voce di `config/dati.yaml` che conta lo stesso dato, se c'è: il
   *  catalogo ne mostra la copertura letta dal database. */
  dato?: string;
  /** Unità, risoluzione e CRS, per la riga sotto l'interruttore e per il
   *  catalogo. Un campo assente si scrive «—»: mai un numero inventato. */
  scheda: SchedaOverlay;
  /** `false` quando questa build non ha la sorgente (un PMTiles non
   *  configurato, o la demo): l'interruttore sparisce, il catalogo dice «non
   *  caricato». */
  disponibile?: () => boolean;
}

export interface SchedaOverlay {
  unita?: Record<Lingua, string>;
  risoluzione?: Record<Lingua, string>;
  /** Il sistema di riferimento in cui la mappa riceve il livello: le tile
   *  (vettoriali o WMS) sono Web Mercator, il GeoJSON dell'API è WGS84. */
  crs?: string;
}

export const SCONOSCIUTO = "—";

/** La scheda di un livello nella lingua chiesta, con «—» dove non si sa. */
export function schedaOverlay(
  o: Overlay,
  lingua: Lingua,
): { unita: string; risoluzione: string; crs: string } {
  return {
    unita: o.scheda.unita?.[lingua] ?? SCONOSCIUTO,
    risoluzione: o.scheda.risoluzione?.[lingua] ?? SCONOSCIUTO,
    crs: o.scheda.crs ?? SCONOSCIUTO,
  };
}

const TILE = "EPSG:3857";
const GEOJSON = "EPSG:4326";
const CLASSE_PERICOLOSITA = { it: "classe di pericolosità", en: "hazard class" };

export const MOTIVO_DEMO: Record<Lingua, string> = {
  it: "Non incluso nella demo: disponibile installando Limen",
  en: "Not included in the demo: available by installing Limen",
};

/** La demo statica non porta questo livello: pesa troppo, chiede GeoServer o
 *  è un dato dal vivo. */
const installata = (): boolean => !config.demo;

/** Perché il livello manca dalla demo, o `null` se non è la demo a toglierlo. */
export function motivoOverlayAssente(o: Overlay, lingua: Lingua): string | null {
  const incluso = o.id === "comuni-allerta" || o.id === "dpc" || o.id === "bruciate";
  return config.demo && !incluso ? MOTIVO_DEMO[lingua] : null;
}

/** Se il livello ha una sorgente in questa build. */
export function overlayDisponibile(o: Overlay): boolean {
  return o.disponibile ? o.disponibile() : true;
}

/** I livelli dei PMTiles statici di ISPRA: il loro id MapLibre sta qui perché
 *  la mappa e l'interruttore leggano lo stesso. */
export const PAI_PMTILES_LAYER_ID = "limen-pai-fill";
export const IFFI_PMTILES_LAYER_ID = "limen-iffi-circle";

const STATICO = { it: "statico: cambia quando si ricarica la fonte", en: "static: changes when the source is reloaded" };

/** Nome, fonte e classi di un livello nella lingua chiesta. */
export function testoOverlay(
  o: Overlay,
  lingua: Lingua,
  livelloAllerta: LivelloAllerta = "cell",
): {
  label: string;
  fonte: string;
  classi: readonly { colore: string; label: string }[];
} {
  const classi = o.classi ?? [];
  const comune = livelloAllerta === "comune" ? o.comune?.[lingua] : undefined;
  if (lingua === "it") return { label: o.label, fonte: o.fonte, classi, ...comune };
  return {
    label: o.en.label,
    fonte: o.en.fonte,
    classi: classi.map((c, i) => ({
      colore: c.colore,
      label: o.en.classi?.[i] ?? c.label,
    })),
    ...comune,
  };
}

/** I colori delle allerte ufficiali: quelli della Protezione Civile, non la
 *  nostra scala — sono un'altra fonte, e devono leggersi come tale. */
export const COLORE_ALLERTA: Record<number, string> = {
  0: "#4caf50",
  1: "#ffd400",
  2: "#ff8c00",
  3: "#e2001a",
};

/** I temporali del radar: fuori dalla scala del rischio e dalle allerte. */
export const COLORE_TEMPORALE = "#7fd6ff";

const fmt = (n: number, lingua: Lingua): string =>
  n.toLocaleString(lingua === "it" ? "it-IT" : "en-GB", { minimumFractionDigits: 2 });

/** Le classi della rarità della pioggia: anni di tempo di ritorno, dal basso.
 *  Sono classi di disegno, non soglie del punteggio: 2 e 20 coincidono con
 *  `pluvial.observed.rarity` di `flood.yaml` (da dove la rarità comincia a
 *  contare a dove conta tutta), 5 e 10 la scala abituale dei periodi di
 *  ritorno; 50 è il tetto della climatologia di dpc-radar. */
export const CLASSI_RARITA: readonly { da: number; colore: string; it: string; en: string }[] = [
  { da: 0, colore: "#1f3b63", it: "meno di 2 anni (ordinaria)", en: "under 2 years (ordinary)" },
  { da: 2, colore: "#2f6db5", it: "2–5 anni", en: "2–5 years" },
  { da: 5, colore: "#4fa3e0", it: "5–10 anni", en: "5–10 years" },
  { da: 10, colore: "#9fd4f5", it: "10–20 anni", en: "10–20 years" },
  { da: 20, colore: "#f0f8ff", it: "20 anni e oltre (tetto 50)", en: "20 years or more (cap 50)" },
];

/** Il colore della cella dalla proprietà `years` della tile; grigio dove
 *  `measured` è falso: senza tempo di ritorno non si sa, non è «ordinaria». */
export function coloreRarita(): unknown[] {
  const step: unknown[] = ["step", ["get", "years"], CLASSI_RARITA[0]?.colore];
  for (const c of CLASSI_RARITA.slice(1)) step.push(c.da, c.colore);
  return ["case", ["==", ["get", "measured"], false], COLORE_IGNOTO, step];
}

/** Le classi della quota sul fondo valle, in metri dal basso. Sono classi di
 *  disegno, non soglie: nessun motore la legge (il blocco `terrain` di
 *  `flood.yaml` è commentato). 5 e 15 m stanno attorno alle mediane misurate
 *  in #469 dentro le aree P3 (4 m le celle allagate, 15 m quelle asciutte), 50
 *  vicino al `cut_m` proposto (52 m); 150 separa i rilievi. */
export const CLASSI_FONDO_VALLE: readonly { da: number; colore: string; it: string; en: string }[] = [
  { da: 0, colore: "#0b6e8a", it: "meno di 5 m (fondo valle)", en: "under 5 m (valley floor)" },
  { da: 5, colore: "#3f9aa0", it: "5–15 m", en: "5–15 m" },
  { da: 15, colore: "#8fbf9a", it: "15–50 m", en: "15–50 m" },
  { da: 50, colore: "#d9c98c", it: "50–150 m", en: "50–150 m" },
  { da: 150, colore: "#f2ead0", it: "150 m e oltre (versanti e rilievi)", en: "150 m or more (slopes and ridges)" },
];

/** Il colore della cella dalla proprietà `height_m`; grigio dove `measured` è
 *  falso: senza quota non si sa, non è «fondo valle». */
export function coloreFondoValle(): unknown[] {
  const step: unknown[] = ["step", ["get", "height_m"], CLASSI_FONDO_VALLE[0]?.colore];
  for (const c of CLASSI_FONDO_VALLE.slice(1)) step.push(c.da, c.colore);
  return ["case", ["==", ["get", "measured"], false], COLORE_IGNOTO, step];
}

/** Le classi della copertura: la quota dei dati statici per cella del
 *  catalogo che la cella ha (`share` 0–1, le 12 colonne contate anche dalla
 *  copertura per comune). Classi di disegno, non soglie di nessun punteggio:
 *  come la rampa del rischio, vivono qui. «Nessun dato» è una risposta (la
 *  cella non ha niente), non un «non so»: ha il suo colore, non il grigio. */
export const CLASSI_COPERTURA: readonly { da: number; colore: string; it: string; en: string }[] = [
  { da: 0, colore: "#23402c", it: "nessun dato", en: "no data" },
  { da: 0.01, colore: "#3f7f4f", it: "meno della metà", en: "less than half" },
  { da: 0.5, colore: "#6fae73", it: "metà o più", en: "half or more" },
  { da: 0.75, colore: "#a9d6a2", it: "quasi tutti (75 % o più)", en: "almost all (75 % or more)" },
  { da: 1, colore: "#eaf7e4", it: "tutti i dati", en: "all the data" },
];

/** Il colore della cella dalla proprietà `share` della tile. */
export function coloreCopertura(): unknown[] {
  const step: unknown[] = ["step", ["get", "share"], CLASSI_COPERTURA[0]?.colore];
  for (const c of CLASSI_COPERTURA.slice(1)) step.push(c.da, c.colore);
  return step;
}

/** Le cinque classi con il loro intervallo, più il grigio «non misurato». */
const CLASSI_COMUNI_ALLERTA = [
  ...RISK_CLASSES.map((c) => ({
    colore: c.color,
    label: `${c.label} (${fmt(c.range[0], "it")}–${fmt(c.range[1], "it")})`,
  })),
  { colore: COLORE_IGNOTO, label: "non misurato" },
];

export const OVERLAYS: readonly Overlay[] = [
  {
    // I comuni sopra la soglia della regola per comune (#884): la calcola
    // limen-core e la legge l'API. Non è un'allerta ufficiale: sta in un
    // gruppo suo. Si chiama «in allerta» solo con `ALERT__LEVEL=comune`
    // (`comune`, R34); di default è informativo.
    id: "comuni-allerta",
    gruppo: "limen",
    label: "Comuni sopra la soglia di riferimento (Limen, oggi)",
    fonte:
      "Limen, regola per comune a titolo informativo: non è un'allerta e non sostituisce gli avvisi ufficiali",
    comune: {
      it: {
        label: "Comuni in allerta (Limen, oggi)",
        fonte: "Limen, regola d'allerta per comune; non sostituisce gli avvisi ufficiali",
      },
      en: {
        label: "Municipalities in alert (Limen, today)",
        fonte: "Limen, per-municipality alert rule; does not replace official warnings",
      },
    },
    scheda: {
      unita: { it: "indice 0–1", en: "index 0–1" },
      risoluzione: { it: "per comune", en: "per municipality" },
      crs: GEOJSON,
    },
    layerIds: ["ovl-comuni-allerta"],
    classi: CLASSI_COMUNI_ALLERTA,
    en: {
      label: "Municipalities above the reference threshold (Limen, today)",
      fonte:
        "Limen, per-municipality rule for information only: not an alert, does not replace official warnings",
      classi: [
        ...RISK_CLASSES.map(
          (c) =>
            `${RISK_LABEL_BY_LEVEL.en[c.level]} (${fmt(c.range[0], "en")}–${fmt(c.range[1], "en")})`,
        ),
        "not measured",
      ],
    },
    cadenza: {
      it: "a ogni giro orario di monitoraggio",
      en: "on every hourly monitoring sweep",
    },
  },
  {
    // Quanti dei dati statici per cella del catalogo la cella ha: le stesse 12
    // colonne della copertura per comune di `/api/layers/coverage?istat=`,
    // servite da `data_coverage_at` (migrazione 137). Dice dove la mappa
    // lavora con meno dati, non quanto è pericoloso il posto.
    id: "copertura",
    disponibile: installata,
    gruppo: "dati",
    label: "Qualità della copertura dei dati",
    fonte:
      "Limen: quota dei 12 dati statici per cella del catalogo (config/dati.yaml) che la cella ha",
    scheda: {
      unita: { it: "quota dei dati presenti (0–1)", en: "share of the data present (0–1)" },
      risoluzione: { it: "cella 1 km", en: "1 km cell" },
      crs: TILE,
    },
    layerIds: ["ovl-copertura-fill"],
    // Ogni cella della finestra, anche quelle senza dato: a zoom 7 una tile ne
    // legge decine di migliaia (revisione della migrazione 137).
    minzoom: 8,
    maxzoom: 14,
    classi: CLASSI_COPERTURA.map((c) => ({ colore: c.colore, label: c.it })),
    en: {
      label: "Data coverage quality",
      fonte: "Limen: share of the catalogue's 12 per-cell static data (config/dati.yaml) the cell has",
      classi: CLASSI_COPERTURA.map((c) => c.en),
    },
    cadenza: STATICO,
  },
  {
    id: "dpc",
    gruppo: "ufficiale",
    label: "Allerte Protezione Civile (oggi)",
    fonte: "DPC, bollettino di criticità nazionale (CC-BY 4.0)",
    scheda: {
      unita: { it: "livello di allerta", en: "warning level" },
      risoluzione: { it: "zona di allerta", en: "warning zone" },
      crs: TILE,
    },
    layerIds: ["ovl-dpc-fill", "ovl-dpc-line"],
    // 187 zone: leggere, e si leggono da lontano. Da vicino un confine di zona
    // non guadagna niente oltre lo zoom 10.
    maxzoom: 10,
    classi: [
      { colore: COLORE_ALLERTA[1] ?? "", label: "gialla" },
      { colore: COLORE_ALLERTA[2] ?? "", label: "arancione" },
      { colore: COLORE_ALLERTA[3] ?? "", label: "rossa" },
    ],
    en: {
      label: "Civil Protection warnings (today)",
      fonte: "DPC, national criticality bulletin (CC-BY 4.0)",
      classi: ["yellow", "orange", "red"],
    },
    cadenza: {
      it: "ogni giorno (bollettino entro le 16), controllato ogni ora",
      en: "daily (bulletin by 4 pm), checked hourly",
    },
  },
  {
    // I temporali dell'ultimo fotogramma radar (#643): li scrive la sveglia del
    // worker, l'API li legge dal database — nessuna richiesta al DPC per pagina.
    id: "temporali",
    disponibile: installata,
    gruppo: "ufficiale",
    label: "Temporali dal radar (adesso)",
    fonte: "DPC, radar SRI (CC BY-SA 4.0), letto con dpc-radar",
    scheda: {
      unita: { it: "km² (area del nucleo)", en: "km² (core area)" },
      risoluzione: { it: "radar 1 km", en: "radar 1 km" },
      crs: GEOJSON,
    },
    layerIds: ["ovl-temporali", "ovl-temporali-moto"],
    classi: [
      { colore: COLORE_TEMPORALE, label: "nucleo di pioggia forte" },
      { colore: COLORE_TEMPORALE, label: "dove sarà fra un'ora" },
    ],
    en: {
      label: "Storms from radar (now)",
      fonte: "DPC, SRI radar (CC BY-SA 4.0), read with dpc-radar",
      classi: ["core of heavy rain", "where it will be in an hour"],
    },
    cadenza: {
      it: "a ogni fotogramma letto dal nowcast del worker",
      en: "on every frame read by the worker's nowcast",
    },
  },
  {
    id: "pai",
    disponibile: installata,
    gruppo: "landslide",
    label: "Pericolosità frana (PAI)",
    fonte: "ISPRA",
    scheda: { unita: CLASSE_PERICOLOSITA, crs: TILE },
    layerIds: ["wms-pai-layer"],
    // Il mosaico nazionale è disegnato da GeoServer a ogni tile: a scala
    // nazionale sono milioni di poligoni per un'immagine in cui una zona da
    // qualche centinaio di metri non arriva al pixel (≈ 450 m/px a zoom 8).
    minzoom: 8,
    en: { label: "Landslide hazard (PAI)", fonte: "ISPRA" },
    cadenza: STATICO,
    dato: "pai_frana",
  },
  {
    id: "iffi",
    disponibile: installata,
    gruppo: "landslide",
    label: "Frane censite (IFFI)",
    fonte: "ISPRA",
    scheda: { crs: TILE },
    layerIds: ["wms-iffi-layer"],
    // Come la versione PMTiles: le frane censite sono per lo più sotto il
    // chilometro, sotto lo zoom 8 non si vedrebbero.
    minzoom: 8,
    en: { label: "Mapped landslides (IFFI)", fonte: "ISPRA" },
    cadenza: STATICO,
    dato: "iffi",
  },
  {
    // Gli stessi dati ISPRA dei due livelli WMS qui sopra, da un PMTiles
    // statico invece che da GeoServer: compaiono solo se la build lo indica.
    id: "pai-pmtiles",
    gruppo: "landslide",
    label: "Pericolosità frana (PAI, PMTiles)",
    fonte: "ISPRA IdroGEO, mosaico PAI (CC BY 4.0)",
    scheda: { unita: CLASSE_PERICOLOSITA, crs: TILE },
    layerIds: [PAI_PMTILES_LAYER_ID],
    minzoom: 8,
    en: { label: "Landslide hazard (PAI, PMTiles)", fonte: "ISPRA IdroGEO, PAI mosaic (CC BY 4.0)" },
    cadenza: STATICO,
    dato: "pai_frana",
    disponibile: () => installata() && Boolean(config.paiPmtilesUrl),
  },
  {
    id: "iffi-pmtiles",
    gruppo: "landslide",
    label: "Frane censite (IFFI, PMTiles)",
    fonte: "ISPRA IdroGEO, inventario IFFI (CC BY-SA 4.0)",
    scheda: { crs: TILE },
    layerIds: [IFFI_PMTILES_LAYER_ID],
    minzoom: 8,
    en: { label: "Mapped landslides (IFFI, PMTiles)", fonte: "ISPRA IdroGEO, IFFI inventory (CC BY-SA 4.0)" },
    cadenza: STATICO,
    dato: "iffi",
    disponibile: () => installata() && Boolean(config.iffiPmtilesUrl),
  },
  {
    id: "idraulica",
    disponibile: installata,
    gruppo: "flood",
    label: "Pericolosità idraulica",
    fonte: "ISPRA, mosaico PGRA",
    scheda: {
      unita: { it: "classe P1–P3", en: "class P1–P3" },
      crs: TILE,
    },
    layerIds: ["ovl-idraulica-fill", "ovl-idraulica-line"],
    // Da 10: a zoom 8 una tile pesa 1,1 MB e la versione non suddivisa va
    // in timeout. A 10 sono 350 KB in 0,15 s, a 12 40 KB in 36 ms.
    minzoom: 10,
    maxzoom: 14,
    classi: [
      { colore: "#08519c", label: "P3 alta" },
      { colore: "#3182bd", label: "P2 media" },
      { colore: "#9ecae1", label: "P1 bassa" },
    ],
    en: {
      label: "Hydraulic hazard",
      fonte: "ISPRA, PGRA mosaic",
      classi: ["P3 high", "P2 medium", "P1 low"],
    },
    cadenza: STATICO,
    dato: "idraulica",
  },
  {
    id: "alluvioni",
    disponibile: installata,
    gruppo: "flood",
    label: "Alluvioni osservate",
    fonte: "Copernicus EMS, 2023-2026",
    scheda: { crs: TILE },
    layerIds: ["ovl-alluvioni-fill", "ovl-alluvioni-line"],
    minzoom: 8,
    maxzoom: 14,
    en: { label: "Observed floods", fonte: "Copernicus EMS, 2023-2026" },
    cadenza: {
      it: "a ogni nuova attivazione Copernicus EMS caricata",
      en: "on every new Copernicus EMS activation loaded",
    },
  },
  {
    // Il tempo di ritorno della pioggia caduta, cella per cella: lo calcola il
    // giro orario dell'alluvione dal radar DPC (`pluvial.observed.rarity`) e lo
    // serve `rain_rarity_at` (migrazione 136). Niente climatologia nuova.
    id: "rarita",
    disponibile: installata,
    gruppo: "flood",
    label: "Rarità della pioggia caduta (adesso)",
    fonte:
      "Limen dal radar DPC «Merging» (CC BY-SA 4.0): tempo di ritorno nel posto, climatologia radar 2018-2025 di dpc-radar",
    scheda: {
      unita: { it: "anni (tempo di ritorno, tetto 50)", en: "years (return period, cap 50)" },
      risoluzione: { it: "cella 1 km", en: "1 km cell" },
      crs: TILE,
    },
    layerIds: ["ovl-rarita-fill"],
    // Celle da 1 km, e ogni cella della finestra porta un valore o il grigio:
    // a zoom 7 una tile ne porta ~24.000 (più di 1 MB), la raffica di tile
    // superava i 10 s di pg_tileserv (migrazione 138). Da 8, come fondo valle
    // e copertura.
    minzoom: 8,
    maxzoom: 14,
    classi: [
      ...CLASSI_RARITA.map((c) => ({ colore: c.colore, label: c.it })),
      { colore: COLORE_IGNOTO, label: "non misurato" },
    ],
    en: {
      label: "Rarity of the rain fallen (now)",
      fonte:
        "Limen from the DPC «Merging» radar (CC BY-SA 4.0): return period at the place, dpc-radar's 2018-2025 radar climatology",
      classi: [...CLASSI_RARITA.map((c) => c.en), "not measured"],
    },
    cadenza: {
      it: "a ogni giro orario dell'alluvione",
      en: "on every hourly flood sweep",
    },
  },
  {
    // Quanti metri la cella sta sopra il punto più basso entro ~3 km
    // (`quota_sul_fondo_m`, passo «quota_sul_fondo» del bootstrap statico),
    // servita da `valley_height_at` (migrazione 137). È l'approssimazione
    // dell'HAND che Limen calcola, non l'HAND sul reticolo: il nome lo dice.
    id: "fondo-valle",
    disponibile: installata,
    gruppo: "flood",
    label: "Quota sul fondo valle (≈ HAND)",
    fonte:
      "Limen dal DTM IRPI-CNR 5 m: quota media della cella meno la più bassa entro ~3 km; approssima l'altezza sul drenaggio (HAND)",
    scheda: {
      unita: { it: "metri sopra il fondo valle", en: "metres above the valley floor" },
      risoluzione: { it: "cella 1 km", en: "1 km cell" },
      crs: TILE,
    },
    layerIds: ["ovl-fondo-valle-fill"],
    // Ogni cella della finestra, anche quelle senza dato: a zoom 7 una tile ne
    // legge decine di migliaia (revisione della migrazione 137).
    minzoom: 8,
    maxzoom: 14,
    classi: [
      ...CLASSI_FONDO_VALLE.map((c) => ({ colore: c.colore, label: c.it })),
      { colore: COLORE_IGNOTO, label: "non calcolato" },
    ],
    en: {
      label: "Height above the valley floor (≈ HAND)",
      fonte:
        "Limen from the IRPI-CNR 5 m DTM: mean cell elevation minus the lowest within ~3 km; approximates height above nearest drainage (HAND)",
      classi: [...CLASSI_FONDO_VALLE.map((c) => c.en), "not computed"],
    },
    cadenza: STATICO,
    dato: "quota_sul_fondo",
  },
  {
    id: "bruciate",
    gruppo: "wildfire",
    label: "Aree bruciate",
    fonte: "EFFIS, 2012-2026",
    scheda: {
      risoluzione: { it: "incendi da circa 30 ha", en: "fires from about 30 ha" },
      crs: TILE,
    },
    layerIds: ["ovl-bruciate-fill", "ovl-bruciate-line"],
    // Pochi perimetri da 30 ha in su: leggeri anche da lontano.
    minzoom: 6,
    maxzoom: 14,
    en: { label: "Burnt areas", fonte: "EFFIS, 2012-2026" },
    cadenza: {
      it: "con la sincronizzazione dei perimetri EFFIS",
      en: "with the EFFIS perimeter sync",
    },
    dato: "perimetri_effis",
  },
  {
    // Dall'API e non da pg_tileserv (#255): la posizione di un privato esce
    // già arrotondata, e il ruolo delle tile non deve vedere i dispositivi.
    id: "stazioni",
    disponibile: installata,
    gruppo: "cittadini",
    label: "Stazioni dei cittadini",
    fonte: "Limen, misure CC BY 4.0",
    scheda: {
      risoluzione: {
        it: "puntuale; di terzi arrotondata a 0,01°",
        en: "point; third-party rounded to 0.01°",
      },
      crs: GEOJSON,
    },
    layerIds: ["ovl-stazioni"],
    classi: [
      { colore: COLORE_LIVELLO[0], label: "osservatore" },
      { colore: COLORE_LIVELLO[1], label: "verificata" },
      { colore: COLORE_LIVELLO[2], label: "ente" },
    ],
    en: {
      label: "Citizen stations",
      fonte: "Limen, measurements CC BY 4.0",
      classi: ["observer", "verified", "institution"],
    },
    cadenza: {
      it: "a ogni misura inviata dalle stazioni",
      en: "on every measurement the stations send",
    },
  },
];

/** Il livello è acceso su una mappa troppo lontana per vederlo. */
export function sottoZoomMinimo(o: Overlay, zoom: number | undefined): boolean {
  return o.minzoom !== undefined && zoom !== undefined && zoom < o.minzoom;
}

/** Lo zoom della sorgente MapLibre che serve i livelli di `id`. */
export function zoomSorgente(id: string): { minzoom?: number; maxzoom?: number } {
  const o = OVERLAYS.find((x) => x.id === id);
  return {
    ...(o?.minzoom !== undefined ? { minzoom: o.minzoom } : {}),
    ...(o?.maxzoom !== undefined ? { maxzoom: o.maxzoom } : {}),
  };
}

/** Lo zoom minimo di un livello MapLibre, dall'interruttore che lo accende. */
export function zoomLivello(layerId: string): { minzoom?: number } {
  const o = OVERLAYS.find((x) => x.layerIds.includes(layerId));
  return o?.minzoom !== undefined ? { minzoom: o.minzoom } : {};
}

export const NOME_GRUPPO: Record<Lingua, Record<GruppoOverlay, string>> = {
  it: {
    limen: "Limen, per comune",
    dati: "Dati di Limen, per cella",
    ufficiale: "Allertamento ufficiale",
    landslide: "Frane",
    flood: "Allagamenti",
    wildfire: "Incendi",
    cittadini: "Rete dei sensori",
  },
  en: {
    limen: "Limen, per municipality",
    dati: "Limen's data, per cell",
    ufficiale: "Official warnings",
    landslide: "Landslides",
    flood: "Floods",
    wildfire: "Wildfires",
    cittadini: "Sensor network",
  },
};
