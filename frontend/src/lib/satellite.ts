// Le foto Sentinel salvate (#1047): indirizzi, angoli e scelta. Il browser
// legge solo dall'API o dai dati della demo, mai da Copernicus.

import type { SatelliteImage, SatelliteKind, SatelliteMoment, SatelliteSet } from "../types";
import { baseDati } from "./demo";
import { config } from "./env";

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

const ORDINE: readonly (readonly [SatelliteKind, SatelliteMoment])[] = [
  ["optical", "after"],
  ["radar", "after"],
  ["optical", "before"],
  ["radar", "before"],
];

export function primaImmagine(set: SatelliteSet): SatelliteImage | null {
  for (const [kind, moment] of ORDINE) {
    const i = immagineDi(set, kind, moment);
    if (i?.file) return i;
  }
  return null;
}
