// Dove `#/algoritmi` spiega ogni componente: lo usa anche la scheda della cella,
// che c'è pure dove quella pagina non c'è.

import type { HazardType } from "../types";

/** La sezione di `docs/guida/algoritmi.md` che spiega ogni componente. */
const SEZIONE: Record<string, string> = {
  "landslide.s": "s-il-posto",
  "landslide.m": "m-la-pioggia",
  "landslide.e": "e-f-h-e-k",
  "landslide.f": "e-f-h-e-k",
  "landslide.h": "e-f-h-e-k",
  "landslide.k": "e-f-h-e-k",
  "flood.susceptibility": "la-suscettibilita",
  "flood.pluvial": "la-spinta-della-pioggia",
  "flood.fluvial": "la-spinta-del-fiume",
  "wildfire.fwi_norm": "la-catena-fwi",
  "wildfire.fuel": "il-combustibile",
  "wildfire.slope": "incendi",
};

/** L'indirizzo di quella sezione, o `null` se il componente non ne ha una. */
export function sezioneComponente(hazard: HazardType, key: string): string | null {
  const chiave = `${hazard}.${key}`;
  return Object.hasOwn(SEZIONE, chiave) ? `#/algoritmi/${SEZIONE[chiave]}` : null;
}
