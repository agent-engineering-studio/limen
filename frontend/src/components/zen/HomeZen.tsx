// La home del sito pubblico: cos'è Limen e due inviti, nessun conteggio.

import type { JSX } from "react";

import { testi, useTesti } from "../../lib/i18n";
import PiePagina from "./PiePagina";

const T = testi(
  {
    titolo: "Dove può franare, allagarsi o bruciare.",
    cosa:
      "Limen guarda il territorio un chilometro quadrato alla volta e stima quanto è " +
      "esposto a tre pericoli. Usa dati pubblici e formule che puoi leggere.",
    allerta: "Affianca l'allerta della Protezione Civile. Non la sostituisce.",
    mappa: "Apri la mappa",
    come: "Leggi come funziona",
  },
  {
    titolo: "Where the land can slide, flood or burn.",
    cosa:
      "Limen looks at the territory one square kilometre at a time and estimates how " +
      "exposed it is to three hazards. It uses public data and formulas you can read.",
    allerta: "It works alongside the Civil Protection warnings. It does not replace them.",
    mappa: "Open the map",
    come: "Read how it works",
  },
);

export default function HomeZen(): JSX.Element {
  const t = useTesti(T);
  return (
    <div className="home">
      <section className="zen-colonna">
        <h1>{t.titolo}</h1>
        <p>{t.cosa}</p>
        <p>{t.allerta}</p>
        <p className="zen-inviti">
          <a href="#/dashboard">{t.mappa}</a>
          <a href="#/come-funziona">{t.come}</a>
        </p>
      </section>
      <PiePagina />
    </div>
  );
}
