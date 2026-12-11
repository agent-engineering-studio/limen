import type { JSX } from "react";

import { testi, useLingua, useTesti } from "../lib/i18n";
import {
  NOME_GRUPPO,
  OVERLAYS,
  overlayDisponibile,
  schedaOverlay,
  sottoZoomMinimo,
  testoOverlay,
} from "../lib/overlays";
import { OPACITA_PIENA } from "../lib/opacita-livelli";
import { useComuneAllerteDisponibili, useLivelloAllerta } from "../lib/comune-alerts-layer";
import type { GruppoOverlay } from "../lib/overlays";

export interface OverlayControlProps {
  readonly attivi: ReadonlySet<string>;
  readonly onToggle: (id: string) => void;
  /** Opacità per livello, in percento; un livello assente è al 100. */
  readonly opacita?: ReadonlyMap<string, number>;
  /** Senza, il cursore dell'opacità non compare. */
  readonly onOpacita?: (id: string, valore: number) => void;
  /** Lo zoom della mappa: un livello acceso sotto il suo zoom minimo non
   *  disegna niente, e il pannello deve dirlo. */
  readonly zoom?: number;
}

const GRUPPI: GruppoOverlay[] = ["limen", "dati", "ufficiale", "landslide", "flood", "wildfire", "cittadini"];

const T = testi(
  {
    gruppo: "Livelli di contesto",
    livelli: "Livelli",
    fonte: (f: string) => `Fonte: ${f}`,
    daZoom: (z: number) => ` · da zoom ${z}`,
    avvicinati: (z: number) => `Avvicinati per vedere questo livello (da zoom ${z})`,
    catalogo: "Catalogo dei livelli: fonti, copertura, freschezza",
    comuniNonDisponibili: "Allerte per comune non disponibili",
    comuniNonDisponibiliCell: "Dati per comune non disponibili",
    unita: "Unità",
    risoluzione: "Risoluzione",
    opacita: "Opacità",
    opacitaDi: (l: string) => `Opacità di ${l}`,
  },
  {
    gruppo: "Context layers",
    livelli: "Layers",
    fonte: (f: string) => `Source: ${f}`,
    daZoom: (z: number) => ` · from zoom ${z}`,
    avvicinati: (z: number) => `Zoom in to see this layer (from zoom ${z})`,
    catalogo: "Layer catalogue: sources, coverage, freshness",
    comuniNonDisponibili: "Municipality alerts unavailable",
    comuniNonDisponibiliCell: "Municipality data unavailable",
    unita: "Unit",
    risoluzione: "Resolution",
    opacita: "Opacity",
    opacitaDi: (l: string) => `Opacity of ${l}`,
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
            const attivo = props.attivi.has(o.id);
            const scheda = schedaOverlay(o, lingua);
            const opacita = props.opacita?.get(o.id) ?? OPACITA_PIENA;
            return (
              <div key={o.id} className="overlay-voce">
                <label title={t.fonte(testo.fonte)}>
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
                {attivo && o.minzoom !== undefined && sottoZoomMinimo(o, props.zoom) ? (
                  <span className="overlay-avvicinati" role="status" data-testid={`avvicinati-${o.id}`}>
                    {t.avvicinati(o.minzoom)}
                  </span>
                ) : null}
                {attivo ? (
                  <div className="overlay-dettaglio">
                    <span className="overlay-scheda" data-testid={`scheda-${o.id}`}>
                      {t.unita}: {scheda.unita} · {t.risoluzione}: {scheda.risoluzione} · CRS:{" "}
                      {scheda.crs}
                    </span>
                    {props.onOpacita ? (
                      <span className="overlay-opacita">
                        <span aria-hidden>{t.opacita}</span>
                        <input
                          type="range"
                          min={0}
                          max={100}
                          step={5}
                          value={opacita}
                          aria-label={t.opacitaDi(testo.label)}
                          aria-valuetext={`${opacita} %`}
                          onChange={(e) => props.onOpacita?.(o.id, Number(e.currentTarget.value))}
                        />
                        <output className="mono">{opacita} %</output>
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </div>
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
