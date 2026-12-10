// «Copertura dei dati» di un comune (#848): per ogni dato statico su cui
// poggia la scheda, la quota delle celle del comune che lo hanno e la data
// dell'ultimo caricamento nella regione. Ciò che non si sa resta «non
// disponibile»: mai uno 0 %, che si leggerebbe come un dato mancante.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { testi, useLocale, useTesti } from "../lib/i18n";
import type { ComuneLayerCoverage, ComuneLayersCoverageResponse } from "../types";

const T = testi(
  {
    titolo: "Copertura dei dati",
    caricamento: "Lettura…",
    errore: "La copertura dei dati non si legge.",
    nonDisponibile: "non disponibile",
    dato: "Dato",
    copertura: "Celle coperte",
    caricato: "Caricato",
    nota: "Quota delle celle del comune con il dato; la data è l'ultimo caricamento nella regione.",
    meno: "< 1 %",
    quasi: "> 99 %",
  },
  {
    titolo: "Data coverage",
    caricamento: "Loading…",
    errore: "Data coverage cannot be read.",
    nonDisponibile: "not available",
    dato: "Layer",
    copertura: "Cells covered",
    caricato: "Loaded",
    nota: "Share of the municipality's cells with the layer; the date is the latest load in the region.",
    meno: "< 1 %",
    quasi: "> 99 %",
  },
);

type Stato =
  | { stato: "loading" }
  | { stato: "ok"; dato: ComuneLayersCoverageResponse }
  | { stato: "error" };

function quota(c: number, t: (typeof T)["it"], loc: string): string {
  // Un dato presente su poche celle non diventa «0 %», uno che manca su
  // poche celle non diventa «100 %».
  if (c > 0 && c < 0.005) return t.meno;
  if (c < 1 && c >= 0.995) return t.quasi;
  return new Intl.NumberFormat(loc, { style: "percent", maximumFractionDigits: 0 }).format(c);
}

function Riga({ l, t, loc }: { l: ComuneLayerCoverage; t: (typeof T)["it"]; loc: string }): JSX.Element {
  return (
    <tr>
      <th scope="row">{l.name}</th>
      <td>{l.coverage === null ? <span className="ws-muto">{t.nonDisponibile}</span> : quota(l.coverage, t, loc)}</td>
      <td>
        {l.loaded_at === null ? (
          <span className="ws-muto">{t.nonDisponibile}</span>
        ) : (
          <time dateTime={l.loaded_at} title={l.version ?? undefined}>
            {new Date(l.loaded_at).toLocaleDateString(loc, { dateStyle: "medium" })}
          </time>
        )}
      </td>
    </tr>
  );
}

export default function CoperturaDati({ istat }: { istat: string }): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const [s, setS] = useState<Stato>({ stato: "loading" });
  useEffect(() => {
    const ctrl = new AbortController();
    setS({ stato: "loading" });
    defaultApiClient
      .getComuneLayersCoverage(istat, ctrl.signal)
      .then((dato) => setS({ stato: "ok", dato }))
      .catch(() => {
        if (!ctrl.signal.aborted) setS({ stato: "error" });
      });
    return () => ctrl.abort();
  }, [istat]);
  return (
    <section className="ws-copertura" aria-labelledby={`ws-copertura-${istat}`}>
      <h4 id={`ws-copertura-${istat}`}>{t.titolo}</h4>
      {s.stato === "loading" && <p role="status">{t.caricamento}</p>}
      {s.stato === "error" && <p className="ws-avviso">{t.errore}</p>}
      {s.stato === "ok" && (
        <>
          <table className="ws-tabella">
            <thead>
              <tr>
                <th scope="col">{t.dato}</th>
                <th scope="col">{t.copertura}</th>
                <th scope="col">{t.caricato}</th>
              </tr>
            </thead>
            <tbody>
              {s.dato.layers.map((l) => (
                <Riga key={l.id} l={l} t={t} loc={loc} />
              ))}
            </tbody>
          </table>
          <p className="installazione-nota">{t.nota}</p>
        </>
      )}
    </section>
  );
}
