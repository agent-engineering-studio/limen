// Il testo di `docs/guida/algoritmi.md` (e della sua traduzione `algoritmi.en.md`).

import type { JSX } from "react";

import { ALGORITMI_FILE, ALGORITMI_FILE_EN, ALGORITMI_MARKDOWN, ALGORITMI_MARKDOWN_EN } from "../content/algoritmi";
import { testi, useTesti } from "../lib/i18n";
import DocPage from "./DocPage";

const T = testi({ indice: "Indice degli algoritmi" }, { indice: "Contents of the algorithms" });

export default function AlgoritmiPage(): JSX.Element {
  const t = useTesti(T);
  return (
    <DocPage
      markdown={{ it: ALGORITMI_MARKDOWN, en: ALGORITMI_MARKDOWN_EN }}
      file={{ it: ALGORITMI_FILE, en: ALGORITMI_FILE_EN }}
      route="#/algoritmi"
      indice={t.indice}
    />
  );
}
