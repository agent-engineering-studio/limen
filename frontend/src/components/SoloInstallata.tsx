// Quello che la demo non può fare perché serve un server: si descrive, e si
// rimanda a installare Limen.

import type { JSX } from "react";

import { LINK_INSTALLA } from "../lib/demo";
import { testi, useTesti } from "../lib/i18n";

const T = testi({ installa: "Installa Limen" }, { installa: "Install Limen" });

export function InstallaLimen(): JSX.Element {
  const t = useTesti(T);
  return (
    <a href={LINK_INSTALLA} target="_blank" rel="noreferrer">
      {t.installa}
    </a>
  );
}

/** Al posto di una pagina, o di un suo blocco intero. */
export default function SoloInstallata({
  titolo,
  descrizione,
}: {
  titolo: string;
  descrizione: string;
}): JSX.Element {
  return (
    <section className="solo-installata">
      <h2>{titolo}</h2>
      <p>{descrizione}</p>
      <p>
        <InstallaLimen />
      </p>
    </section>
  );
}

/** Per un dettaglio dentro una pagina che funziona. */
export function RigaSoloInstallata({ testo }: { testo: string }): JSX.Element {
  return (
    <p className="riga-demo">
      {testo} <InstallaLimen />
    </p>
  );
}
