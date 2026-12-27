// Da dove la mappa prende le celle del rischio: una funzione sola, usata
// dalla mappa principale e dalle due mappe affiancate del confronto (#848),
// perché la scelta della sorgente nasconde due guasti silenziosi (sotto) e
// una seconda copia li ripeterebbe.

import type { HazardType } from "../types";
import { baseDati } from "./demo";
import { config } from "./env";
import { COLORE_IGNOTO, maplibreColorMatch, maplibreMultiHazardColorMatch } from "./risk-colors";

/** Il pericolo di `v_risk_tiles`, fissato in SQL (migrazione 028). */
const PERICOLO_DELLA_VISTA: HazardType = "landslide";

// Sotto questo zoom una cella da 1 km è sub-pixel. Otto per la vista delle
// frane: a sette la tile pesava 726 kB e il tile server andava in timeout
// (misure in `RiskMap`). Sette per `risk_at` e per la previsione: a sei una
// tile della previsione pesava 2,4 MB e 3,6 s, a sette 1 MB e mezzo secondo.
// Il passato attraversa lo storico ed è più caro dell'adesso: otto.
const CELL_MIN_ZOOM_DEFAULT = 8;
const CELL_MIN_ZOOM_OTHER = 7;
const CELL_MIN_ZOOM_PREVISIONE = 7;
const CELL_MIN_ZOOM_PASSATO = 8;

/** Gli zoom `[min, max]` degli archivi PMTiles della demo, come li scrive
 *  l'esportatore (`src/limen/demo/tile.py`). */
export const ZOOM_ARCHIVI = {
  celle: [7, 10],
  divergenza: [7, 10],
  regioni: [0, 8],
  comuni: [6, 10],
  dpc: [4, 9],
  bruciate: [6, 10],
} as const satisfies Record<string, readonly [number, number]>;

/** Il `maxzoom` di una sorgente: in demo mai oltre l'archivio, o MapLibre
 *  chiederebbe tile che non ci sono invece di ingrandire l'ultima. */
export function maxzoomSorgente(vista: keyof typeof ZOOM_ARCHIVI, installata: number): number {
  return config.demo ? Math.min(installata, ZOOM_ARCHIVI[vista][1]) : installata;
}

export interface RiskTileSource {
  /** Il percorso su pg_tileserv: vista o funzione. */
  tileLayer: string;
  /** La query string, `""` o `?…`. */
  tileQuery: string;
  /** Il layer **dentro** la tile, che non è il percorso da cui la si scarica. */
  sourceLayer: string;
  cellMinZoom: number;
  /** L'attributo che porta la classe della cella. */
  classAttribute: "risk_level" | "worst_level";
  fillColor: unknown;
  /** La sorgente mostra punteggi derivati da GloFAS: serve l'attribuzione. */
  copernicus: boolean;
}

/**
 * La sorgente delle celle per un pericolo (o la vista d'insieme) e un
 * momento: `offset` 0 è adesso, positivo le ore di previsione (24/48/72),
 * negativo le ore nel passato.
 *
 * - `v_risk_tiles` è fissata sulle frane: per ogni altro pericolo si passa da
 *   `risk_at(z,x,y,hours_ago,hazard)`, o la mappa mostrerebbe le frane sotto
 *   un'altra etichetta.
 * - `risk_at()` serializza con il nome `public.v_risk_tiles`, e
 *   `forecast_at()` con `public.v_forecast_tiles`: puntare `source-layer` al
 *   nome della funzione darebbe tile valide e una mappa vuota.
 * - La vista d'insieme del passato non esiste (`multi_hazard_at` non ha
 *   `hours_ago`): chi la chiede ha l'adesso.
 */
export function riskTileSource(
  hazard: HazardType,
  multi: boolean,
  offset: number,
): RiskTileSource {
  const copernicus = multi || hazard === "flood";
  // In demo le celle partono tutte dallo zoom minimo degli archivi.
  const minimo = (installata: number): number =>
    config.demo ? ZOOM_ARCHIVI.celle[0] : installata;
  if (offset > 0) {
    return {
      tileLayer: "public.forecast_at",
      tileQuery: `?p_horizon=${offset}${multi ? "" : `&p_hazard=${encodeURIComponent(hazard)}`}`,
      sourceLayer: "public.v_forecast_tiles",
      cellMinZoom: minimo(CELL_MIN_ZOOM_PREVISIONE),
      classAttribute: "risk_level",
      fillColor: maplibreColorMatch("risk_level", hazard),
      copernicus,
    };
  }
  if (multi) {
    return {
      tileLayer: "public.multi_hazard_at",
      tileQuery: "",
      sourceLayer: "public.v_multi_hazard",
      cellMinZoom: minimo(CELL_MIN_ZOOM_OTHER),
      classAttribute: "worst_level",
      fillColor: maplibreMultiHazardColorMatch(),
      copernicus,
    };
  }
  if (offset < 0) {
    return {
      tileLayer: "public.risk_at",
      tileQuery: `?hours_ago=${-offset}&p_hazard=${encodeURIComponent(hazard)}`,
      sourceLayer: "public.v_risk_tiles",
      cellMinZoom: minimo(CELL_MIN_ZOOM_PASSATO),
      classAttribute: "risk_level",
      fillColor: maplibreColorMatch("risk_level", hazard),
      copernicus,
    };
  }
  const vista = hazard === PERICOLO_DELLA_VISTA;
  return {
    tileLayer: vista ? "public.v_risk_tiles" : "public.risk_at",
    tileQuery: vista ? "" : `?p_hazard=${encodeURIComponent(hazard)}`,
    sourceLayer: "public.v_risk_tiles",
    cellMinZoom: minimo(vista ? CELL_MIN_ZOOM_DEFAULT : CELL_MIN_ZOOM_OTHER),
    classAttribute: "risk_level",
    fillColor: maplibreColorMatch("risk_level", hazard),
    copernicus,
  };
}

const PERICOLI: readonly string[] = ["landslide", "flood", "wildfire"];
const SCADENZE: readonly string[] = ["24", "48", "72"];
const VISTE_SEMPLICI: Readonly<Record<string, string>> = {
  "public.v_region_tiles": "regioni",
  "public.v_comune_tiles": "comuni",
  "public.v_dpc_allerte_oggi": "dpc",
  "public.v_fire_perimeters": "bruciate",
  "public.v_shadow_divergence_tiles": "divergenza",
};

/** L'archivio della demo che risponde a un layer di pg_tileserv. Ciò che non
 *  è stato esportato è un errore: mai la richiesta di un file che non esiste. */
function nomeArchivio(layer: string, query: string): string {
  const p = new URLSearchParams(query.replace(/^\?/, ""));
  const pericolo = p.get("p_hazard");
  const noto = pericolo !== null && PERICOLI.includes(pericolo);
  const semplice = VISTE_SEMPLICI[layer];
  if (semplice) return semplice;
  if (layer === "public.v_risk_tiles") return `celle_${PERICOLO_DELLA_VISTA}_0`;
  if (layer === "public.risk_at" && noto && (p.get("hours_ago") ?? "0") === "0") {
    return `celle_${pericolo}_0`;
  }
  if (layer === "public.forecast_at") {
    const h = p.get("p_horizon") ?? "";
    if (SCADENZE.includes(h) && (pericolo === null || noto)) return `celle_${pericolo ?? "multi"}_${h}`;
  }
  if (layer === "public.multi_hazard_at") return "celle_multi_0";
  throw new Error(`layer non incluso nella demo: ${layer}${query}`);
}

/** L'indirizzo delle tile di un layer, nel formato di MapLibre: l'unico posto
 *  che lo compone. In demo punta all'archivio PMTiles della fotografia. */
export function urlTile(tileserv: string, layer: string, query = ""): string {
  if (config.demo) {
    return `pmtiles://${baseDati()}tiles/${nomeArchivio(layer, query)}.pmtiles/{z}/{x}/{y}`;
  }
  return `${tileserv.replace(/\/+$/, "")}/${layer}/{z}/{x}/{y}.pbf${query}`;
}

/** L'URL delle tile di una sorgente. */
export function riskTileUrl(tileserv: string, src: Pick<RiskTileSource, "tileLayer" | "tileQuery">): string {
  return urlTile(tileserv, src.tileLayer, src.tileQuery);
}

const TRASPARENTE = "rgba(0,0,0,0)";

/** Il colore del comune. `v_comune_tiles` porta solo il pericolo peggiore fra i
 *  misurati: con un pericolo solo scelto si colora se è quello, e mai dove si
 *  vedono già le celle, o un incendio tingerebbe la mappa delle frane.
 *
 *  `unmeasured_hazards` dice quali pericoli non sono misurati: il comune è
 *  grigio se manca quello scelto o, nella vista d'insieme, se ne manca uno e
 *  gli altri sono calmi. Una classe da Moderato in su resta colorata. Le tile
 *  scritte prima della colonna non hanno l'attributo e restano come prima. */
export function coloreComune(
  hazard: HazardType,
  multi: boolean,
  cellMinZoom: number,
): unknown {
  const classe = maplibreColorMatch("worst_class");
  const nonMisurati = ["coalesce", ["get", "unmeasured_hazards"], ""];
  if (multi) {
    const calmoInParte = [
      "all",
      ["!=", nonMisurati, ""],
      ["!", ["in", ["get", "worst_class"], ["literal", ["Moderate", "High", "VeryHigh"]]]],
    ];
    return ["case", calmoInParte, COLORE_IGNOTO, classe];
  }
  const senzaMisura = ["in", hazard, nonMisurati];
  const altro = [
    "all",
    ["!=", ["get", "worst_hazard"], hazard],
    ["in", ["get", "worst_class"], ["literal", ["Low", "Moderate", "High", "VeryHigh"]]],
  ];
  // Dove le celle non sono mai state calcolate non c'è niente da vedere sopra:
  // il comune resta grigio, non vuoto.
  const sottoLeCelle = ["case", ["==", ["get", "measured"], false], COLORE_IGNOTO, TRASPARENTE];
  return [
    "step",
    ["zoom"],
    ["case", senzaMisura, COLORE_IGNOTO, altro, TRASPARENTE, classe],
    cellMinZoom,
    sottoLeCelle,
  ];
}
