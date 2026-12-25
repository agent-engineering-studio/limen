import type { JSX } from "react";

import { testi, useTesti } from "../lib/i18n";

const T = testi({ titolo: "Wiki" }, { titolo: "Wiki" });

export default function WikiPage(): JSX.Element {
  const t = useTesti(T);
  return (
    <article className="explainer">
      <h1>{t.titolo}</h1>
    </article>
  );
}
