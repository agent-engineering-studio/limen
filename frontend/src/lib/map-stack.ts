// L'altezza della pila degli strumenti in alto a destra (#848), come
// variabile CSS sulla mappa: l'ispettore aperto nell'angolo si mette sotto
// la pila invece di coprire lo zoom. Misurata e non scritta a mano, perché
// sul telefono gli strumenti vanno a capo e la pila cresce.

import { useEffect, useState, type CSSProperties } from "react";

export const STACK_HEIGHT_VAR = "--map-pila-alto-h";

export interface TopStack {
  /** Callback ref per la pila: la mappa si monta solo sulla dashboard. */
  ref: (el: HTMLElement | null) => void;
  /** Lo stile del contenitore della mappa: `{ "--map-pila-alto-h": "Npx" }`. */
  style: CSSProperties;
}

export function useTopStackHeight(): TopStack {
  const [pila, setPila] = useState<HTMLElement | null>(null);
  const [altezza, setAltezza] = useState(0);
  useEffect(() => {
    if (!pila) return;
    const misura = (): void => setAltezza(Math.ceil(pila.getBoundingClientRect().height));
    misura();
    const osservatore = new ResizeObserver(misura);
    osservatore.observe(pila);
    return () => osservatore.disconnect();
  }, [pila]);
  return { ref: setPila, style: { [STACK_HEIGHT_VAR]: `${altezza}px` } as CSSProperties };
}
