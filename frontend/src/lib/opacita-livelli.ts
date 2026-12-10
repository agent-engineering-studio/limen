// L'opacità dei livelli di contesto (#844): un cursore per livello acceso.
//
// Il cursore è un fattore sull'opacità disegnata nello stile, non un valore
// assoluto: al 100 % il livello è com'era (la pericolosità idraulica al 45 %,
// le stazioni spente sbiadite), e abbassandolo resta proporzionato. Un valore
// assoluto avrebbe appiattito le opacità per classe delle stazioni.

import { OVERLAYS } from "./overlays";

/** Le proprietà di opacità di ciascun tipo di livello MapLibre. */
export const PROPRIETA_OPACITA: Readonly<Record<string, readonly string[]>> = {
  raster: ["raster-opacity"],
  fill: ["fill-opacity"],
  line: ["line-opacity"],
  circle: ["circle-opacity", "circle-stroke-opacity"],
  symbol: ["icon-opacity", "text-opacity"],
};

export const OPACITA_PIENA = 100;

/** Le opacità di partenza dello stile, per livello e proprietà. Assente:
 *  il default di MapLibre, 1. */
export type BasiOpacita = ReadonlyMap<string, Readonly<Record<string, unknown>>>;

interface LivelloStile {
  id: string;
  type: string;
  paint?: unknown;
}

export function basiOpacita(layers: readonly LivelloStile[]): BasiOpacita {
  const out = new Map<string, Record<string, unknown>>();
  for (const l of layers) {
    const props = PROPRIETA_OPACITA[l.type];
    if (!props) continue;
    const paint = (l.paint ?? {}) as Record<string, unknown>;
    out.set(l.id, Object.fromEntries(props.map((p) => [p, paint[p]])));
  }
  return out;
}

/** L'opacità di base moltiplicata per `fattore` (0–1). Un'espressione resta
 *  tale, dentro un prodotto. */
export function opacitaScalata(base: unknown, fattore: number): unknown {
  if (base === undefined) return fattore;
  if (typeof base === "number") return Math.round(base * fattore * 1000) / 1000;
  if (fattore === 1) return base;
  return ["*", fattore, base];
}

/** Il fattore di un livello MapLibre, da 0 a 1, dalle opacità per overlay. */
export function fattoreDi(layerId: string, opacita: ReadonlyMap<string, number>): number {
  const o = OVERLAYS.find((x) => x.layerIds.includes(layerId));
  return (o ? (opacita.get(o.id) ?? OPACITA_PIENA) : OPACITA_PIENA) / 100;
}

/** Lo stile di un livello con l'opacità già scalata: la mappa si ricostruisce
 *  a ogni cambio di pericolo, e nasce già con il cursore dove l'ha lasciato. */
export function conOpacita<L extends LivelloStile>(layer: L, fattore: number): L {
  const props = PROPRIETA_OPACITA[layer.type];
  if (!props || fattore === 1) return layer;
  const paint = { ...((layer.paint ?? {}) as Record<string, unknown>) };
  for (const p of props) paint[p] = opacitaScalata(paint[p], fattore);
  return { ...layer, paint };
}

/** Ciò che serve della mappa: si prova senza MapLibre. */
export interface MappaOpacita {
  getLayer(id: string): { type: string } | undefined;
  setPaintProperty(id: string, prop: string, value: unknown): unknown;
}

/** Applica l'opacità di un overlay (0–100) a tutti i suoi livelli MapLibre. */
export function applicaOpacita(
  map: MappaOpacita,
  layerIds: readonly string[],
  percento: number,
  basi: BasiOpacita,
): void {
  const fattore = percento / 100;
  for (const id of layerIds) {
    const layer = map.getLayer(id);
    if (!layer) continue;
    for (const p of PROPRIETA_OPACITA[layer.type] ?? []) {
      map.setPaintProperty(id, p, opacitaScalata(basi.get(id)?.[p], fattore));
    }
  }
}
