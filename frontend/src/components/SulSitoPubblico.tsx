// Una pagina che l'installazione non ha: si va sul sito pubblico, e il link
// resta se il passaggio non riesce.

import { useEffect } from "react";
import type { JSX } from "react";

import { testi, useTesti } from "../lib/i18n";

const T = testi(
  {
    testo: "Questa pagina è sul sito pubblico di Limen.",
    apri: "Apri il sito pubblico",
    mappa: "Torna alla mappa",
  },
  {
    testo: "This page is on the public Limen site.",
    apri: "Open the public site",
    mappa: "Back to the map",
  },
);

export default function SulSitoPubblico({
  indirizzo,
  vai = (url) => window.location.replace(url),
}: {
  indirizzo: string;
  vai?: (url: string) => void;
}): JSX.Element {
  const t = useTesti(T);
  // `vai` cambia a ogni disegno: conta solo l'indirizzo.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => vai(indirizzo), [indirizzo]);
  return (
    <section className="solo-installata">
      <p>{t.testo}</p>
      <p>
        <a href={indirizzo}>{t.apri}</a> · <a href="#/dashboard">{t.mappa}</a>
      </p>
    </section>
  );
}
