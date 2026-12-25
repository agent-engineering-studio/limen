// La testata del sito pubblico (intestazione, riga dei dati, pericoli). Sulla
// mappa sta sopra la mappa: la sua altezza, che cambia con gli avvisi, va ai
// comandi in `--zen-testa`.

import { useEffect, useRef } from "react";
import type { JSX, ReactNode } from "react";

export default function TestataZen({ children }: { children: ReactNode }): JSX.Element {
  const radice = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = radice.current;
    const guscio = el?.parentElement;
    if (!el || !guscio) return;
    const misura = new ResizeObserver(() => {
      guscio.style.setProperty("--zen-testa", `${el.offsetHeight}px`);
    });
    misura.observe(el);
    return () => misura.disconnect();
  }, []);
  return (
    <div className="zen-testata" ref={radice}>
      {children}
    </div>
  );
}
