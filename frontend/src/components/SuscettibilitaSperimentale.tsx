// La suscettibilità senza IFFI accanto alla S di produzione (#815).
//
// Sperimentale e in sola lettura: il numero sulla mappa non la legge. Il
// punteggio a rapporto di frequenza non ha una scala assoluta, quindi si
// confrontano due posizioni nella regione (percentili), non due numeri.
// Senza un modello salvato per la regione il blocco non compare.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { locale, testi, useLingua, useTesti } from "../lib/i18n";
import type { SusceptibilityExperimentalResponse } from "../types";

const T = testi(
  {
    titolo: "Suscettibilità senza IFFI",
    badge: "sperimentale, non usata nel punteggio",
    senzaIffi: "Senza inventario IFFI",
    produzione: "S di produzione",
    percentile: (p: string) => `${p}° percentile della regione`,
    nonCalcolabile: "nessuno strato noto per questa cella",
    ignoti: "Strati ignoti (non pesano):",
    validazione: (m: string, s: string, verita: string) =>
      `AUC fuori piega nella regione: senza IFFI ${m}, S ${s} (verità: ${verita}).`,
    verita: { iffi: "inventario IFFI", events: "frane datate" } as Record<
      string,
      string
    >,
    stimato: (d: string) => `Modello stimato il ${d}.`,
    fattori: {
      slope: "pendenza",
      lithology: "litologia",
      land_cover: "uso del suolo",
      twi: "indice topografico di umidità",
    } as Record<string, string>,
  },
  {
    titolo: "Susceptibility without IFFI",
    badge: "experimental, not used in the score",
    senzaIffi: "Without the IFFI inventory",
    produzione: "Production S",
    percentile: (p: string) => `${p}th percentile of the region`,
    nonCalcolabile: "no known layer for this cell",
    ignoti: "Unknown layers (they carry no weight):",
    validazione: (m: string, s: string, verita: string) =>
      `Out-of-fold AUC in the region: without IFFI ${m}, S ${s} (truth: ${verita}).`,
    verita: { iffi: "IFFI inventory", events: "dated landslides" } as Record<
      string,
      string
    >,
    stimato: (d: string) => `Model fitted on ${d}.`,
    fattori: {
      slope: "slope",
      lithology: "lithology",
      land_cover: "land cover",
      twi: "topographic wetness index",
    } as Record<string, string>,
  },
);

function numero(
  n: number | null | undefined,
  loc: string,
  decimali: number,
): string {
  return n == null
    ? "—"
    : n.toLocaleString(loc, {
        maximumFractionDigits: decimali,
        minimumFractionDigits: decimali,
      });
}

export function SuscettibilitaSperimentaleVista({
  dati,
}: {
  dati: SusceptibilityExperimentalResponse;
}): JSX.Element | null {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = locale(lingua);
  const m = dati.model;
  if (!m) return null;
  return (
    <section
      className="cn-blocco suscettibilita-sperimentale"
      aria-label={`${t.titolo}: ${t.badge}`}
    >
      <span className="eyebrow">
        {t.titolo} · <strong>{t.badge}</strong>
      </span>
      <dl className="ss-confronto">
        <dt>{t.senzaIffi}</dt>
        <dd>
          {m.score == null
            ? t.nonCalcolabile
            : t.percentile(numero(m.percentile, loc, 0))}
        </dd>
        <dt>{t.produzione}</dt>
        <dd>
          <span className="mono">{numero(dati.s_static, loc, 2)}</span>
          {m.s_percentile != null
            ? ` · ${t.percentile(numero(m.s_percentile, loc, 0))}`
            : ""}
        </dd>
      </dl>
      {m.unknown.length > 0 ? (
        <p className="cn-nota">
          {t.ignoti} {m.unknown.map((f) => t.fattori[f] ?? f).join(", ")}
        </p>
      ) : null}
      <p className="cn-nota">
        {t.validazione(
          numero(m.auc.no_iffi, loc, 2),
          numero(m.auc.s_static, loc, 2),
          t.verita[m.truth] ?? m.truth,
        )}{" "}
        {t.stimato(new Date(m.fitted_at).toLocaleDateString(loc))}
      </p>
    </section>
  );
}

/** Il blocco nella scheda della cella: chiede l'anteprima, tace se non c'è. */
export default function SuscettibilitaSperimentale({
  cellId,
}: {
  cellId: string;
}): JSX.Element | null {
  const [dati, setDati] = useState<SusceptibilityExperimentalResponse | null>(
    null,
  );
  useEffect(() => {
    setDati(null);
    const ctrl = new AbortController();
    defaultApiClient
      .getCellSusceptibilityExperimental(cellId, ctrl.signal)
      .then(setDati)
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [cellId]);
  return dati ? <SuscettibilitaSperimentaleVista dati={dati} /> : null;
}
