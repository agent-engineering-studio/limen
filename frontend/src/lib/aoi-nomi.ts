import { useEffect, useState } from "react";

import { defaultApiClient } from "./api-client";

// Il nome di una regione è quello che dà `/api/aoi` («Valle d'Aosta»), non
// l'identificativo ripulito: da «it-valle-d-aosta» l'apostrofo non si ricava.
// Una sola richiesta per pagina, condivisa da chi la chiede.

let richiesta: Promise<ReadonlyMap<string, string>> | null = null;

function carica(): Promise<ReadonlyMap<string, string>> {
  richiesta ??= Promise.resolve()
    .then(() => defaultApiClient.getAoiList())
    .then((r) => new Map(r.items.flatMap((a) => (a.name ? [[a.id, a.name] as const] : []))))
    .catch(() => {
      // Degrado: si ripiega sull'identificativo, e si riprova alla prossima.
      richiesta = null;
      return new Map<string, string>();
    });
  return richiesta;
}

/** Solo per i test: dimentica la risposta tenuta in memoria. */
export function dimenticaNomiAoi(): void {
  richiesta = null;
}

/** Il nome dall'identificativo quando l'API non risponde: «it-emilia-romagna» → «Emilia Romagna». */
export function nomeDaId(aoiId: string): string {
  return aoiId
    .replace(/^it-/, "")
    .split("-")
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1))
    .join(" ");
}

/** `nome(aoiId)`: il nome che dà l'API, o quello ricavato dall'identificativo. */
export function useNomiAoi(): (aoiId: string) => string {
  const [nomi, setNomi] = useState<ReadonlyMap<string, string>>(new Map());
  useEffect(() => {
    let vivo = true;
    void carica().then((m) => {
      if (vivo) setNomi(m);
    });
    return () => {
      vivo = false;
    };
  }, []);
  return (aoiId) => nomi.get(aoiId) ?? nomeDaId(aoiId);
}
