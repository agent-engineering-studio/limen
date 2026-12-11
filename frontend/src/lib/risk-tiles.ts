// Da dove la mappa prende le celle del rischio: una funzione sola, usata
// dalla mappa principale e dalle due mappe affiancate del confronto (#848),
// perché la scelta della sorgente nasconde due guasti silenziosi (sotto) e
// una seconda copia li ripeterebbe.

import type { HazardType } from "../types";
import { maplibreColorMatch, maplibreMultiHazardColorMatch } from "./risk-colors";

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
  if (offset > 0) {
    return {
      tileLayer: "public.forecast_at",
      tileQuery: `?p_horizon=${offset}${multi ? "" : `&p_hazard=${encodeURIComponent(hazard)}`}`,
      sourceLayer: "public.v_forecast_tiles",
      cellMinZoom: CELL_MIN_ZOOM_PREVISIONE,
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
      cellMinZoom: CELL_MIN_ZOOM_OTHER,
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
      cellMinZoom: CELL_MIN_ZOOM_PASSATO,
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
    cellMinZoom: vista ? CELL_MIN_ZOOM_DEFAULT : CELL_MIN_ZOOM_OTHER,
    classAttribute: "risk_level",
    fillColor: maplibreColorMatch("risk_level", hazard),
    copernicus,
  };
}

/** L'URL delle tile di una sorgente, nel formato di MapLibre. */
export function riskTileUrl(tileserv: string, src: Pick<RiskTileSource, "tileLayer" | "tileQuery">): string {
  return `${tileserv.replace(/\/+$/, "")}/${src.tileLayer}/{z}/{x}/{y}.pbf${src.tileQuery}`;
}
