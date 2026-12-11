// L'altezza della pila degli strumenti in alto a destra (#848), come
// variabile CSS sulla mappa: l'ispettore aperto nell'angolo si mette sotto
// la pila invece di coprire lo zoom. Misurata e non scritta a mano, perché
// sul telefono gli strumenti vanno a capo e la pila cresce.
//
// Lo stesso per l'angolo delle attribuzioni di MapLibre: con l'avviso
// Copernicus e quello ECMWF va a capo su due o tre righe, e legenda e
// timeline, scritte a 32 px dal fondo, lo coprivano. La licenza CEMS chiede
// che quell'avviso si legga, quindi la pila in basso sale di quanto è alto.

import { useEffect, useState, type CSSProperties } from "react";

export const STACK_HEIGHT_VAR = "--map-pila-alto-h";
export const ATTRIBUTION_HEIGHT_VAR = "--map-attrib-h";

export interface TopStack {
  /** Callback ref per l'elemento da misurare: la mappa si monta solo sulla dashboard. */
  ref: (el: HTMLElement | null) => void;
  /** Lo stile del contenitore della mappa: `{ "--map-pila-alto-h": "Npx" }`. */
  style: CSSProperties;
}

function useAltezza(variabile: string): TopStack {
  const [el, setEl] = useState<HTMLElement | null>(null);
  const [altezza, setAltezza] = useState(0);
  useEffect(() => {
    if (!el) {
      setAltezza(0);
      return;
    }
    const misura = (): void => setAltezza(Math.ceil(el.getBoundingClientRect().height));
    misura();
    const osservatore = new ResizeObserver(misura);
    osservatore.observe(el);
    return () => osservatore.disconnect();
  }, [el]);
  return { ref: setEl, style: { [variabile]: `${altezza}px` } as CSSProperties };
}

export function useTopStackHeight(): TopStack {
  return useAltezza(STACK_HEIGHT_VAR);
}

export function useAttributionHeight(): TopStack {
  return useAltezza(ATTRIBUTION_HEIGHT_VAR);
}
