import type { JSX } from "react";

import { testi, useTesti } from "../lib/i18n";

const T = testi({ titolo: "Dal dato al colore sulla mappa" }, { titolo: "From the data to the colour on the map" });

export default function CollegamentiPage(): JSX.Element {
  const t = useTesti(T);
  return (
    <article className="explainer">
      <h1>{t.titolo}</h1>
    </article>
  );
}
