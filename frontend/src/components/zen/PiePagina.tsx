// Il piè di pagina del sito pubblico: attribuzioni e collegamenti.

import type { JSX } from "react";

import { BMC_PAGINA } from "../../lib/buymeacoffee";
import { AVVISO_DI_PIENA, copernicusModificato, meteoEcmwf } from "../../lib/attribuzioni";
import { testi, useLingua, useTesti } from "../../lib/i18n";
import { LinkDemo } from "../FasciaDemo";

const T = testi(
  {
    dati: "Dati ISPRA, ISTAT, ECMWF e altri",
    fonti: "fonti e licenze",
    privacy: "Dati personali",
    partecipa: "Come partecipare",
    sostieni: "Sostieni Limen",
  },
  {
    dati: "Data from ISPRA, ISTAT, ECMWF and others",
    fonti: "sources and licences",
    privacy: "Personal data",
    partecipa: "How to take part",
    sostieni: "Support Limen",
  },
);

export default function PiePagina(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  return (
    <footer className="zen-pie">
      <p>
        {copernicusModificato(undefined, lingua)}. {t.dati}: <a href="#/fonti">{t.fonti}</a>.
      </p>
      <p>
        {AVVISO_DI_PIENA[lingua]} {meteoEcmwf(undefined, lingua)}
      </p>
      <p className="zen-pie-link">
        <LinkDemo />
        <a href="#/partecipare">{t.partecipa}</a>
        <a href="#/privacy">{t.privacy}</a>
        <a href={BMC_PAGINA} target="_blank" rel="noreferrer">
          {t.sostieni}
        </a>
      </p>
    </footer>
  );
}
