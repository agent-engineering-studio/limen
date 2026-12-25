// Il testo di `docs/guida/algoritmi.md` (e della sua traduzione `algoritmi.en.md`).

import type { JSX } from "react";

import { ALGORITMI_FILE, ALGORITMI_FILE_EN, ALGORITMI_MARKDOWN, ALGORITMI_MARKDOWN_EN } from "../content/algoritmi";
import { testi, useTesti } from "../lib/i18n";
import DocPage from "./DocPage";

// L'anno dell'attribuzione Copernicus è quello corrente, come sulla mappa.
const conAnno = (testo: string): string =>
  testo.replaceAll("{{anno}}", String(new Date().getFullYear()));
const MARKDOWN = { it: conAnno(ALGORITMI_MARKDOWN), en: conAnno(ALGORITMI_MARKDOWN_EN) };

const T = testi({ indice: "Indice degli algoritmi" }, { indice: "Contents of the algorithms" });

export default function AlgoritmiPage(): JSX.Element {
  const t = useTesti(T);
  return (
    <DocPage
      markdown={MARKDOWN}
      file={{ it: ALGORITMI_FILE, en: ALGORITMI_FILE_EN }}
      route="#/algoritmi"
      indice={t.indice}
    />
  );
}
