// La colonna dei comuni accanto alla mappa (#848): si chiude in una barra
// sottile e si riapre. Sul telefono è il foglio in basso, chiuso di default
// perché la mappa resti la prima cosa. Aperta o chiusa, la scelta fa il giro
// dell'URL come i livelli: un link condiviso riapre la stessa mappa.

import { useEffect, type JSX, type ReactNode, type RefObject } from "react";
import type * as maplibregl from "maplibre-gl";

import { testi, useTesti } from "../lib/i18n";
import { useMapState } from "../lib/map-state";

export const SIDE_PANEL_ID = "foglio-pannello";

const T = testi(
  {
    pannello: "Pannello laterale",
    apriPannello: "Mostra comuni e quadro nazionale",
    chiudiPannello: "Nascondi il pannello",
  },
  {
    pannello: "Side panel",
    apriPannello: "Show municipalities and national overview",
    chiudiPannello: "Hide the panel",
  },
);

interface Props {
  mapRef: RefObject<maplibregl.Map | null>;
  children: ReactNode;
}

export default function MapSidePanel({ mapRef, children }: Props): JSX.Element {
  const t = useTesti(T);
  const { panelOpen, setPanelOpen } = useMapState();

  // La mappa misura il suo contenitore solo alla finestra che cambia: la
  // colonna che si apre o si chiude la lascerebbe stirata. Subito, per chi
  // ha chiesto meno movimento e non ha transizione, e a transizione finita.
  useEffect(() => {
    const id = requestAnimationFrame(() => mapRef.current?.resize());
    return () => cancelAnimationFrame(id);
  }, [panelOpen, mapRef]);

  return (
    <aside
      id={SIDE_PANEL_ID}
      className={`sidebar ${panelOpen ? "is-aperto" : "is-chiuso"}`}
      aria-label={t.pannello}
      onTransitionEnd={(e) => {
        if (e.target === e.currentTarget) mapRef.current?.resize();
      }}
    >
      <button
        type="button"
        className="foglio-maniglia"
        aria-expanded={panelOpen}
        aria-controls={SIDE_PANEL_ID}
        onClick={() => setPanelOpen(!panelOpen)}
      >
        <span className="foglio-tacca" aria-hidden />
        <span className="pannello-freccia" aria-hidden>
          {panelOpen ? "‹" : "›"}
        </span>
        <span className="pannello-testo">
          {panelOpen ? t.chiudiPannello : t.apriPannello}
        </span>
      </button>
      {children}
    </aside>
  );
}
