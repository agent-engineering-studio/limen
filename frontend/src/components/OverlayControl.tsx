import type { JSX } from "react";

import { testi, useLingua, useTesti } from "../lib/i18n";
import { NOME_GRUPPO, OVERLAYS, overlayDisponibile, testoOverlay } from "../lib/overlays";
import { useComuneAllerteDisponibili, useLivelloAllerta } from "../lib/comune-alerts-layer";
import type { GruppoOverlay } from "../lib/overlays";

export interface OverlayControlProps {
  readonly attivi: ReadonlySet<string>;
  readonly onToggle: (id: string) => void;
}

const GRUPPI: GruppoOverlay[] = ["limen", "ufficiale", "landslide", "flood", "wildfire", "cittadini"];

const T = testi(
  {
    gruppo: "Livelli di contesto",
    livelli: "Livelli",
    fonte: (f: string) => `Fonte: ${f}`,
    daZoom: (z: number) => ` · da zoom ${z}`,
    catalogo: "Catalogo dei livelli: fonti, copertura, freschezza",
    comuniNonDisponibili: "Allerte per comune non disponibili",
    comuniNonDisponibiliCell: "Dati per comune non disponibili",
  },
  {
    gruppo: "Context layers",
    livelli: "Layers",
    fonte: (f: string) => `Source: ${f}`,
    daZoom: (z: number) => ` · from zoom ${z}`,
    catalogo: "Layer catalogue: sources, coverage, freshness",
    comuniNonDisponibili: "Municipality alerts unavailable",
    comuniNonDisponibiliCell: "Municipality data unavailable",
  },
);

/** Gli interruttori dei livelli di contesto, per pericolo.
 *
 *  Controllato: lo stato sta in `App`, che lo passa anche alla mappa. Qui
 *  si disegna e basta — è ciò che impedisce alla casella di dire «acceso»
 *  mentre la mappa, appena ricostruita, l'ha spento. */
export function OverlayControl(props: OverlayControlProps): JSX.Element {
  const { lingua } = useLingua();
  const t = useTesti(T);
  const comuniDisponibili = useComuneAllerteDisponibili();
  const livelloAllerta = useLivelloAllerta();
  return (
    <div className="overlay-control" role="group" aria-label={t.gruppo}>
      <span className="eyebrow" style={{ marginBottom: 4 }}>
        {t.livelli}
      </span>
      {GRUPPI.map((g) => (
        <div key={g} className="overlay-gruppo">
          <span className="overlay-gruppo-nome">{NOME_GRUPPO[lingua][g]}</span>
          {OVERLAYS.filter((o) => o.gruppo === g && overlayDisponibile(o)).map((o) => {
            const testo = testoOverlay(o, lingua, livelloAllerta);
            return (
              <label key={o.id} title={t.fonte(testo.fonte)}>
                <input
                  type="checkbox"
                  checked={props.attivi.has(o.id)}
                  onChange={() => props.onToggle(o.id)}
                />{" "}
                {testo.label}
                {o.minzoom !== undefined && o.minzoom > 6 ? (
                  <small className="overlay-zoom">{t.daZoom(o.minzoom)}</small>
                ) : null}
                {o.id === "comuni-allerta" && props.attivi.has(o.id) && !comuniDisponibili ? (
                  <span className="overlay-classi" role="alert" data-testid="comuni-allerta-errore">
                    {livelloAllerta === "comune" ? t.comuniNonDisponibili : t.comuniNonDisponibiliCell}
                  </span>
                ) : null}
                {testo.classi.length > 0 && props.attivi.has(o.id) && comuniDisponibili ? (
                  <span className="overlay-classi">
                    {testo.classi.map((c) => (
                      <span key={c.colore}>
                        <i style={{ background: c.colore }} aria-hidden /> {c.label}
                      </span>
                    ))}
                  </span>
                ) : null}
              </label>
            );
          })}
        </div>
      ))}
      <a className="overlay-catalogo" href="#/livelli">
        {t.catalogo}
      </a>
    </div>
  );
}

export default OverlayControl;
