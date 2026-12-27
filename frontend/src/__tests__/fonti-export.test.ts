// `lib/fonti-export.ts` è la parte di `lib/fonti.ts` che serve agli export:
// sta a parte perché l'installazione non porti con sé i testi di `#/fonti`.

import { expect, it } from "vitest";

import { FONTI } from "../lib/fonti";
import { FONTI_EXPORT } from "../lib/fonti-export";
import type { Lingua } from "../lib/i18n";

const attese = (lingua: Lingua) =>
  FONTI.filter((f) => f.ruolo === "calcolo" || f.id === "istat").map((f) => ({
    holder: f.ente,
    dataset: f.dataset[lingua],
    licence: f.licenza,
    attribution: f.attribuzione?.[lingua] ?? null,
    url: f.url,
  }));

it("ha le stesse fonti, licenze e attribuzioni di `#/fonti`", () => {
  expect(FONTI_EXPORT).toEqual({ it: attese("it"), en: attese("en") });
});
