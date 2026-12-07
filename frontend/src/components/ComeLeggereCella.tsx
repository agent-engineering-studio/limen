// «Come leggere una cella» (#846): un percorso breve, in passi, chiuso di
// default. Ogni passo rimanda alla sezione di `#/come-funziona` che lo
// spiega: qui non si riscrive la guida, la si indica nell'ordine giusto.

import type { JSX } from "react";

import { testi, useTesti } from "../lib/i18n";
import { CONCEPTS, guideHref } from "../lib/knowledge";
import type { ConceptId } from "../lib/knowledge";
import type { HazardType } from "../types";

interface Passo {
  readonly testo: string;
  /** Il concetto del registro, per il link alla sua sezione. */
  readonly concetto?: ConceptId;
  /** Oppure direttamente l'ancora di `#/come-funziona`. */
  readonly ancora?: string;
}

const T = testi(
  {
    titolo: "Come leggere una cella",
    approfondisci: "approfondisci",
    passi: (hazard: HazardType): Passo[] => [
      {
        testo:
          "Il colore dice quanto: è la classe del punteggio, da «nessuno» a «molto alto». È un pericolo stimato, non un'allerta.",
        ancora: "il-colore-dice-quanto-la-lettera-dice-cosa",
      },
      {
        testo:
          "Grigio vuol dire non misurato: il dato del giorno non è arrivato, e la cella non è tranquilla per questo.",
        concetto: "unmeasured",
      },
      {
        testo:
          "«Perché questo numero» scompone il punteggio: il terreno dice dove può succedere, l'innesco quando. Il «?» accanto a ogni componente dà la formula.",
        concetto: `${hazard}.score`,
      },
      {
        testo:
          "«Da dove viene» dice con quale modello, a che ora e con quali fonti è stato calcolato.",
        ancora: "il-layer-dati-gli-open-data",
      },
      {
        testo:
          "Nella lista dei comuni conta la cella peggiore, e l'indice di attenzione mette in fila i comuni da guardare per primi.",
        concetto: "attention",
      },
      {
        testo:
          "Quanto fidarsi lo dicono le verifiche: eventi presi, tasso di base e anticipo, misurati sugli eventi veri.",
        concetto: "baseRate",
      },
    ],
  },
  {
    titolo: "How to read a cell",
    approfondisci: "read more",
    passi: (hazard: HazardType): Passo[] => [
      {
        testo:
          "The colour says how much: it is the score's class, from «none» to «very high». It is an estimated hazard, not a warning.",
        ancora: "il-colore-dice-quanto-la-lettera-dice-cosa",
      },
      {
        testo:
          "Grey means not measured: the day's data did not arrive, and that does not make the cell calm.",
        concetto: "unmeasured",
      },
      {
        testo:
          "«Why this number» breaks the score down: the terrain says where it can happen, the trigger when. The «?» next to each component gives its formula.",
        concetto: `${hazard}.score`,
      },
      {
        testo:
          "«Where it comes from» says with which model, at what time and from which sources it was computed.",
        ancora: "il-layer-dati-gli-open-data",
      },
      {
        testo:
          "In the municipality list the worst cell counts, and the attention index ranks the municipalities to look at first.",
        concetto: "attention",
      },
      {
        testo:
          "How far to trust it is told by the checks: events caught, base rate and lead time, measured on real events.",
        concetto: "baseRate",
      },
    ],
  },
);

/** Le ancore che il percorso usa, per il test che le verifica sulla guida. */
export const ANCORE_PERCORSO = [
  "il-colore-dice-quanto-la-lettera-dice-cosa",
  "il-layer-dati-gli-open-data",
];

export function ComeLeggereCella({ hazard }: { readonly hazard: HazardType }): JSX.Element {
  const t = useTesti(T);
  return (
    <details className="sc-percorso">
      <summary>{t.titolo}</summary>
      <ol>
        {t.passi(hazard).map((p) => {
          const href = p.concetto
            ? guideHref(CONCEPTS[p.concetto])
            : `#/come-funziona/${p.ancora ?? ""}`;
          return (
            <li key={p.testo}>
              {p.testo} <a href={href}>{t.approfondisci}</a>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

export default ComeLeggereCella;
