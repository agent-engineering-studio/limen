// Come una pagina sta dentro la SPA: la colonna di testo e, per quelle non
// ancora tradotte, la nota in testa.

import type { JSX } from "react";

import { testi, useTesti } from "../lib/i18n";

const T = testi(
  { soloItaliano: "" },
  {
    soloItaliano:
      "This page is available in Italian only for now. The English version is on its way.",
  },
);

/** In inglese lo si dice in testa, invece di lasciare il lettore davanti a un
 *  muro d'italiano senza ragione. */
function SoloItaliano(): JSX.Element | null {
  const t = useTesti(T);
  return t.soloItaliano ? (
    <p className="nota-lingua" role="note" lang="en">
      {t.soloItaliano}
    </p>
  ) : null;
}

type Pagina = () => JSX.Element | null;

export const inColonna = (Contenuto: Pagina): Pagina =>
  function InColonna() {
    return (
      <div className="explainer-area">
        <Contenuto />
      </div>
    );
  };

export const soloInItaliano = (Contenuto: Pagina): Pagina =>
  function SoloInItaliano() {
    return (
      <div className="explainer-area">
        <SoloItaliano />
        <Contenuto />
      </div>
    );
  };
