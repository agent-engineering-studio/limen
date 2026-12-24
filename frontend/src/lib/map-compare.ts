// Il confronto affiancato (#848): due mappe, ognuna con il suo pericolo e il
// suo momento, che si muovono insieme. Qui le parti pure — il formato del
// link e l'aggancio delle due camere — così si provano senza WebGL.

import type { HazardType } from "../types";
import { config } from "./env";

export const COMPARE_HAZARDS: readonly HazardType[] = ["landslide", "flood", "wildfire"];

/** Le ore nel passato che `risk_at(…, hours_ago, …)` serve. Poche e larghe:
 *  ogni tile del passato attraversa lo storico, ed è più cara dell'adesso. */
export const COMPARE_PAST: readonly number[] = [-48, -24, -6];

/** Le scadenze della previsione per cella, le stesse della timeline. */
export const COMPARE_FORECAST: readonly number[] = [24, 48, 72];

/** Tutti i momenti che un lato può mostrare, dal più vecchio al più lontano. */
export const COMPARE_OFFSETS: readonly number[] = [
  // La demo è una fotografia: non porta lo storico.
  ...(config.demo ? [] : COMPARE_PAST),
  0,
  ...COMPARE_FORECAST,
];

export interface CompareSide {
  hazard: HazardType;
  /** 0 adesso, positivo ore di previsione, negativo ore nel passato. */
  offset: number;
}

export type CompareState = readonly [CompareSide, CompareSide];

/** «now», «-24», «+24»: il momento come sta nel link. */
export function formatOffset(offset: number): string {
  if (offset === 0) return "now";
  return offset > 0 ? `+${offset}` : String(offset);
}

/** Il momento di un link, o `null` se non è uno di quelli offerti. */
export function parseOffset(raw: string): number | null {
  // `URLSearchParams` legge il `+` di un frammento come uno spazio.
  const s = raw.replace(/^ /, "+");
  if (s === "now") return 0;
  if (!/^[+-]\d{1,3}$/.test(s)) return null;
  const n = Number(s);
  // Un link condiviso da un'installazione, con le ore passate, apre l'adesso.
  if (config.demo && COMPARE_PAST.includes(n)) return 0;
  return COMPARE_OFFSETS.includes(n) && n !== 0 ? n : null;
}

/** `landslide@now|flood@+24` → i due lati; qualunque altra cosa → `null`,
 *  e la mappa resta una sola invece di aprire un confronto a metà. */
export function parseCompare(raw: string | null): CompareState | null {
  if (raw === null) return null;
  const lati = raw.split("|");
  if (lati.length !== 2) return null;
  const out: CompareSide[] = [];
  for (const lato of lati) {
    const [h = "", o = ""] = lato.split("@");
    const offset = parseOffset(o);
    if (!COMPARE_HAZARDS.includes(h as HazardType) || offset === null) return null;
    out.push({ hazard: h as HazardType, offset });
  }
  return [out[0] as CompareSide, out[1] as CompareSide];
}

export function serializeCompare(c: CompareState): string {
  return c.map((s) => `${s.hazard}@${formatOffset(s.offset)}`).join("|");
}

/** Il confronto che si apre dal pulsante: lo stesso pericolo, adesso a
 *  sinistra e fra 24 ore a destra — la domanda più comune, «come cambia». */
export function defaultCompare(hazard: HazardType | null): CompareState {
  const h = hazard ?? "landslide";
  return [
    { hazard: h, offset: 0 },
    { hazard: h, offset: 24 },
  ];
}

export interface Camera {
  center: [number, number];
  zoom: number;
  bearing: number;
}

/** La parte di una mappa MapLibre che l'aggancio usa. */
export interface SyncableMap {
  on(type: "move", fn: () => void): unknown;
  off(type: "move", fn: () => void): unknown;
  getCenter(): { lng: number; lat: number };
  getZoom(): number;
  getBearing(): number;
  jumpTo(c: Camera): unknown;
}

export function cameraOf(m: SyncableMap): Camera {
  const c = m.getCenter();
  return { center: [c.lng, c.lat], zoom: m.getZoom(), bearing: m.getBearing() };
}

const EPS = 1e-9;

export function sameCamera(a: Camera, b: Camera): boolean {
  return (
    Math.abs(a.center[0] - b.center[0]) < EPS &&
    Math.abs(a.center[1] - b.center[1]) < EPS &&
    Math.abs(a.zoom - b.zoom) < EPS &&
    Math.abs(a.bearing - b.bearing) < EPS
  );
}

/**
 * Lega le camere di due mappe nei due sensi. `jumpTo` sull'altra mappa
 * emette a sua volta `move`, in modo sincrono: senza il segnaposto `copiando`
 * le due si rimbalzerebbero il movimento all'infinito. `jumpTo` e non
 * `easeTo`: l'altra mappa segue il gesto, non lo rianima (movimento ridotto
 * compreso). Restituisce la funzione che le slega.
 */
export function linkCameras(a: SyncableMap, b: SyncableMap): () => void {
  let copiando = false;
  const segui = (da: SyncableMap, verso: SyncableMap) => (): void => {
    if (copiando) return;
    const c = cameraOf(da);
    if (sameCamera(c, cameraOf(verso))) return;
    copiando = true;
    try {
      verso.jumpTo(c);
    } finally {
      copiando = false;
    }
  };
  const ab = segui(a, b);
  const ba = segui(b, a);
  a.on("move", ab);
  b.on("move", ba);
  return () => {
    a.off("move", ab);
    b.off("move", ba);
  };
}
