// La legenda sempre aperta della mappa pubblica. Quella con soglie e note è
// `LegendPanel`, dietro «Altro».

import type { JSX } from "react";

import type { RiskLevel } from "../../types";
import { useHazard } from "../../lib/hazard";
import { testi, useLocale, useTesti } from "../../lib/i18n";
import { useFasceClassi } from "../LegendPanel";
import { COLORE_IGNOTO, riskClassesFor, useEtichetteRischio } from "../../lib/risk-colors";

const T = testi(
  {
    legenda: "Legenda classi di rischio",
    nonMisurato: "Non misurato",
    nonCalma: "non vuol dire calmo",
  },
  {
    legenda: "Risk class legend",
    nonMisurato: "Not measured",
    nonCalma: "does not mean calm",
  },
);

export default function LegendaZen(): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const etichette = useEtichetteRischio();
  const { selected, multi } = useHazard();
  const fasce = useFasceClassi(selected);
  const numero = (x: number): string =>
    x.toLocaleString(loc, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  // In vista «Tutti» le soglie cambiano da un pericolo all'altro: niente numeri.
  const fascia = (livello: RiskLevel): string | null => {
    const f = multi ? undefined : fasce[livello];
    return f ? `${numero(f[0])}–${numero(f[1])}` : null;
  };
  const classi = [...riskClassesFor(multi ? "landslide" : selected)].reverse();
  return (
    <ul className="zen-legenda" aria-label={t.legenda}>
      {classi.map((c) => (
        <li key={c.level}>
          <span aria-hidden style={{ background: c.color }} />
          {etichette[c.level]}
          {fascia(c.level) ? <small> {fascia(c.level)}</small> : null}
        </li>
      ))}
      <li>
        <span aria-hidden style={{ background: COLORE_IGNOTO }} />
        {t.nonMisurato}
        <small> {t.nonCalma}</small>
      </li>
    </ul>
  );
}
