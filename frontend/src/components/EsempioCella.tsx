// Una cella vera della fotografia sotto il titolo di un pericolo, con il link
// che la apre sulla mappa. Solo sul sito pubblico: la scelta la scrive
// `limen export-demo` nel manifest, e una voce che non torna non si mostra.

import type { JSX } from "react";

import { fileCella, useManifest } from "../lib/demo";
import type { EsempioCellaDemo } from "../lib/demo";
import { testi, useLocale, useTesti } from "../lib/i18n";
import { useEtichetteRischio } from "../lib/risk-colors";
import type { HazardType } from "../types";

const T = testi(
  {
    cella: (score: string, classe: string) =>
      `Una cella vera della fotografia: punteggio ${score}, «${classe}».`,
    apri: "Aprila sulla mappa",
  },
  {
    cella: (score: string, classe: string) =>
      `A real cell from the snapshot: score ${score}, "${classe}".`,
    apri: "Open it on the map",
  },
);

/** La voce del manifest, o `null` se manca qualcosa per mostrarla. */
function valida(voce: unknown, classi: Record<string, string>): EsempioCellaDemo | null {
  if (typeof voce !== "object" || voce === null) return null;
  const { cell_id, lon, lat, score, level } = voce as Partial<EsempioCellaDemo>;
  if (typeof cell_id !== "string" || typeof level !== "string") return null;
  if (!Object.hasOwn(classi, level)) return null;
  if (typeof score !== "number" || !(score >= 0 && score <= 1)) return null;
  if (typeof lon !== "number" || !(Math.abs(lon) <= 180)) return null;
  if (typeof lat !== "number" || !(Math.abs(lat) <= 90)) return null;
  try {
    fileCella(cell_id);
  } catch {
    return null;
  }
  return { cell_id, lon, lat, score, level };
}

export default function EsempioCella({ hazard }: { hazard: HazardType }): JSX.Element | null {
  const t = useTesti(T);
  const loc = useLocale();
  const classi = useEtichetteRischio();
  const esempio = valida(useManifest()?.esempi?.[hazard], classi);
  if (!esempio) return null;
  const score = esempio.score.toLocaleString(loc, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const href =
    `#/dashboard?hazard=${hazard}&cella=${encodeURIComponent(esempio.cell_id)}` +
    `&lon=${esempio.lon}&lat=${esempio.lat}` +
    // L'area: cambiando pericolo la mappa rinasce, e deve rinascere sulla cella.
    `&centro=${esempio.lon},${esempio.lat}&z=13`;
  return (
    <p className="esempio-cella">
      {t.cella(score, classi[esempio.level].toLocaleLowerCase(loc))} <a href={href}>{t.apri}</a>
    </p>
  );
}
