// Copia l'indirizzo di un punto della pagina (una scheda, una sezione).

import { useState } from "react";
import type { JSX } from "react";

import { testi, useTesti } from "../lib/i18n";

const T = testi(
  {
    copia: "Copia link",
    copiato: "Link copiato",
    copiaManuale: "Copia l'indirizzo dalla barra del browser",
  },
  {
    copia: "Copy link",
    copiato: "Link copied",
    copiaManuale: "Copy the address from the browser bar",
  },
);

export interface CopiaLinkProps {
  /** La rotta da copiare, es. `#/fonti/firms`. */
  rotta: string;
  /** Il nome accessibile, se il pulsante mostra solo un segno. */
  nome?: string;
  /** Ciò che il pulsante mostra al posto di «Copia link». */
  segno?: string;
}

export default function CopiaLink({ rotta, nome, segno }: CopiaLinkProps): JSX.Element {
  const t = useTesti(T);
  const [esito, setEsito] = useState<"copiato" | "manuale" | null>(null);
  const copia = async (): Promise<void> => {
    const { origin, pathname, search } = window.location;
    try {
      await navigator.clipboard.writeText(`${origin}${pathname}${search}${rotta}`);
      setEsito("copiato");
    } catch {
      // Senza clipboard (http fuori da localhost) il link resta nella barra.
      window.location.hash = rotta;
      setEsito("manuale");
    }
  };
  return (
    <>
      <button type="button" aria-label={nome} title={nome} onClick={() => void copia()}>
        {segno ?? t.copia}
      </button>
      <span role="status">
        {esito === "copiato" ? t.copiato : null}
        {esito === "manuale" ? t.copiaManuale : null}
      </span>
    </>
  );
}
