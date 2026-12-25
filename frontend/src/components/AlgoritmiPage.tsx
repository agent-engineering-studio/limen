// Il testo di `docs/guida/algoritmi.md` (e della sua traduzione `algoritmi.en.md`).

import type { JSX } from "react";

import { ALGORITMI_FILE, ALGORITMI_FILE_EN, ALGORITMI_MARKDOWN, ALGORITMI_MARKDOWN_EN } from "../content/algoritmi";
import { PERICOLI, SEZIONE_PERICOLO } from "../lib/collegamenti";
import { config } from "../lib/env";
import { testi, useTesti } from "../lib/i18n";
import DocPage from "./DocPage";
import EsempioCella from "./EsempioCella";

const T = testi({ indice: "Indice degli algoritmi" }, { indice: "Contents of the algorithms" });

function esempio(ancora: string): JSX.Element | null {
  const hazard = PERICOLI.find((p) => SEZIONE_PERICOLO[p] === ancora);
  return hazard ? <EsempioCella hazard={hazard} /> : null;
}

export default function AlgoritmiPage(): JSX.Element {
  const t = useTesti(T);
  return (
    <DocPage
      markdown={{ it: ALGORITMI_MARKDOWN, en: ALGORITMI_MARKDOWN_EN }}
      file={{ it: ALGORITMI_FILE, en: ALGORITMI_FILE_EN }}
      route="#/algoritmi"
      indice={t.indice}
      dopoTitolo={config.demo ? esempio : undefined}
    />
  );
}
