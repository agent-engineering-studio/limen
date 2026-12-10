// Lo storico di una fonte (#848, migrazione 134): un quadratino per giorno
// (ora italiana), dal più vecchio a oggi. Ogni giorno dice a parole e con un
// segno se la fonte ha dato dati, errori, entrambi, o se nessuno l'ha chiamata:
// un giorno senza chiamate è «—», mai «ok». Non usa la scala del rischio. I
// conteggi sono battiti del worker con quell'esito, non chiamate.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { testi, useLocale, useTesti } from "../lib/i18n";
import type { SourceHealthDay } from "../types";

export const GIORNI_STORICO = 7;

export type EsitoGiorno = "ok" | "errore" | "misto" | "vuoto";

export function esitoGiorno(g: SourceHealthDay): EsitoGiorno {
  if (g.ok > 0 && g.errors > 0) return "misto";
  if (g.errors > 0) return "errore";
  if (g.ok > 0) return "ok";
  return "vuoto";
}

const SEGNO: Record<EsitoGiorno, string> = {
  ok: "✓",
  errore: "✕",
  misto: "±",
  vuoto: "—",
};

const T = testi(
  {
    titolo: (n: number) => `Ultimi ${n} giorni`,
    esito: {
      ok: "dati",
      errore: "solo errori",
      misto: "dati ed errori",
      vuoto: "nessuna chiamata",
    } as Record<EsitoGiorno, string>,
    conteggi: (ok: number, err: number) =>
      `${ok} battiti con dati, ${err} con errori`,
    nonLeggibile: "storico non disponibile",
  },
  {
    titolo: (n: number) => `Last ${n} days`,
    esito: {
      ok: "data",
      errore: "errors only",
      misto: "data and errors",
      vuoto: "no calls",
    } as Record<EsitoGiorno, string>,
    conteggi: (ok: number, err: number) =>
      `${ok} heartbeats with data, ${err} with errors`,
    nonLeggibile: "history not available",
  },
);

export default function SourceHistoryTimeline({
  source,
}: {
  source: string;
}): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const [giorni, setGiorni] = useState<SourceHealthDay[] | null>(null);
  const [errore, setErrore] = useState(false);

  useEffect(() => {
    const ctrl = new AbortController();
    defaultApiClient
      .getSourceHealthHistory(source, GIORNI_STORICO, ctrl.signal)
      .then((r) => {
        setGiorni(r.days);
        setErrore(false);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setErrore(true);
      });
    return () => ctrl.abort();
  }, [source]);

  if (errore || (giorni !== null && giorni.length === 0)) {
    return <span className="installazione-nota">{t.nonLeggibile}</span>;
  }
  if (giorni === null) return <span className="installazione-nota">…</span>;

  return (
    <ol className="salute-storico" aria-label={t.titolo(GIORNI_STORICO)}>
      {giorni.map((g) => {
        const esito = esitoGiorno(g);
        const data = new Date(`${g.day}T12:00:00Z`).toLocaleDateString(loc, {
          weekday: "short",
          day: "numeric",
          month: "numeric",
        });
        const testo = `${data}: ${t.esito[esito]} (${t.conteggi(g.ok, g.errors)})`;
        return (
          <li
            key={g.day}
            className={`storico-giorno storico-${esito}`}
            data-giorno={g.day}
            data-esito={esito}
            title={testo}
            aria-label={testo}
          >
            <span aria-hidden="true">{SEGNO[esito]}</span>
          </li>
        );
      })}
    </ol>
  );
}
