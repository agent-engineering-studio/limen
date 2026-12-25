// Il testo di `docs/guida/installare.md` (e della sua traduzione `installare.en.md`).

import type { JSX } from "react";

import { INSTALLARE_FILE, INSTALLARE_FILE_EN, INSTALLARE_MARKDOWN, INSTALLARE_MARKDOWN_EN } from "../content/installare";
import { testi, useTesti } from "../lib/i18n";
import DocPage from "./DocPage";

const T = testi({ indice: "Indice dell'installazione" }, { indice: "Installation contents" });

export default function InstallarePage(): JSX.Element {
  const t = useTesti(T);
  return (
    <DocPage
      markdown={{ it: INSTALLARE_MARKDOWN, en: INSTALLARE_MARKDOWN_EN }}
      file={{ it: INSTALLARE_FILE, en: INSTALLARE_FILE_EN }}
      route="#/installare"
      indice={t.indice}
    />
  );
}
