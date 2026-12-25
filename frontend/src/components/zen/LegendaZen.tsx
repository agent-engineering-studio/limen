// La legenda sempre aperta della mappa pubblica. Quella con soglie e note è
// `LegendPanel`, dietro «Altro».

import type { JSX } from "react";

import { useHazard } from "../../lib/hazard";
import { testi, useTesti } from "../../lib/i18n";
import { COLORE_IGNOTO, riskClassesFor, useEtichetteRischio } from "../../lib/risk-colors";

const T = testi(
  { legenda: "Legenda classi di rischio", nonMisurato: "Non misurato" },
  { legenda: "Risk class legend", nonMisurato: "Not measured" },
);

export default function LegendaZen(): JSX.Element {
  const t = useTesti(T);
  const etichette = useEtichetteRischio();
  const { selected, multi } = useHazard();
  const classi = [...riskClassesFor(multi ? "landslide" : selected)].reverse();
  return (
    <ul className="zen-legenda" aria-label={t.legenda}>
      {classi.map((c) => (
        <li key={c.level}>
          <span aria-hidden style={{ background: c.color }} />
          {etichette[c.level]}
        </li>
      ))}
      <li>
        <span aria-hidden style={{ background: COLORE_IGNOTO }} />
        {t.nonMisurato}
      </li>
    </ul>
  );
}
