// Le foto Sentinel salvate (#1047): indirizzi, angoli e scelta. Il browser
// legge solo dall'API o dai dati della demo, mai da Copernicus.

import type {
  SatelliteImage,
  SatelliteKind,
  SatelliteMoment,
  SatelliteSet,
  SatelliteView,
} from "../types";
import { baseDati } from "./demo";
import { config } from "./env";
import { COLORE_IGNOTO } from "./risk-colors";

/** Le quattro classi dell'immagine dell'acqua, come le disegna il server. */
export const COLORI_ACQUA = {
  allagato: { colore: "#6fd3ee", opacita: 1 },
  abituale: { colore: "#2f62c4", opacita: 1 },
  non_osservabile: { colore: COLORE_IGNOTO, opacita: 0.85 },
  asciutto: { colore: "#f3ead2", opacita: 0.25 },
} as const;

export type Angoli = [
  [number, number],
  [number, number],
  [number, number],
  [number, number],
];

export function urlImmagine(id: string, file: string, demo: boolean = config.demo): string {
  const radice = demo
    ? `${baseDati()}satellite`
    : `${config.apiUrl.replace(/\/+$/, "")}/api/satellite/images`;
  return `${radice}/${encodeURIComponent(id)}/${encodeURIComponent(file)}`;
}

/** Gli angoli di MapLibre: alto sinistra, alto destra, basso destra, basso sinistra. */
export function angoliDi([ovest, sud, est, nord]: SatelliteSet["bounds"]): Angoli {
  return [
    [ovest, nord],
    [est, nord],
    [est, sud],
    [ovest, sud],
  ];
}

export function immagineDi(
  set: SatelliteSet,
  kind: SatelliteKind,
  moment: SatelliteMoment,
): SatelliteImage | undefined {
  return set.images.find((i) => i.kind === kind && i.moment === moment);
}

export function fileDi(
  set: SatelliteSet,
  kind: SatelliteView,
  moment: SatelliteMoment,
): string | null {
  if (kind === "water") return moment === "after" ? (set.water?.file ?? null) : null;
  return immagineDi(set, kind, moment)?.file ?? null;
}

const ORDINE: readonly (readonly [SatelliteKind, SatelliteMoment])[] = [
  ["optical", "after"],
  ["radar", "after"],
  ["optical", "before"],
  ["radar", "before"],
];

/** Con cosa si apre una serie: per un'alluvione l'acqua, se c'è. */
export function primaImmagine(
  set: SatelliteSet,
): { kind: SatelliteView; moment: SatelliteMoment } | null {
  const acqua = set.water?.file ? { kind: "water" as const, moment: "after" as const } : null;
  if (acqua && set.hazard === "flood") return acqua;
  const foto = ORDINE.find(([kind, moment]) => fileDi(set, kind, moment));
  return foto ? { kind: foto[0], moment: foto[1] } : acqua;
}
