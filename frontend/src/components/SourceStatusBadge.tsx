// Lo stato di una fonte esterna in un'etichetta piccola (#848): la stessa nella
// tabella di `#/fonti` e nella scheda della cella. Sempre una parola, non solo
// un colore, e mai la scala del rischio: una fonte giù non è un pericolo alto.
// «—» è una fonte senza notizie, mai «Risponde».

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { testi, useTesti } from "../lib/i18n";
import type { HazardType, SourceHealth, SourceStatus } from "../types";

const T = testi(
  {
    stato: {
      ok: "Risponde",
      stale: "In ritardo",
      error: "In errore",
      unknown: "—",
    } satisfies Record<SourceStatus, string>,
    ignoto: "stato non noto: nessuna chiamata registrata",
    ritardo: (min: number) =>
      `nessun dato nuovo da più di ${durata(min, "it")}`,
    cellaTitolo: "Fonti di questo pericolo",
    cella: {
      stale: (nome: string) => `fonte in ritardo: ${nome}`,
      error: (nome: string) => `fonte in errore: ${nome}`,
    },
    cellaNota: "Il punteggio può non avere il dato più recente. Dettagli in",
    cellaLink: "Fonti",
  },
  {
    stato: {
      ok: "Answering",
      stale: "Late",
      error: "Failing",
      unknown: "—",
    } satisfies Record<SourceStatus, string>,
    ignoto: "status unknown: no call recorded",
    ritardo: (min: number) => `no new data for more than ${durata(min, "en")}`,
    cellaTitolo: "Sources of this hazard",
    cella: {
      stale: (nome: string) => `source late: ${nome}`,
      error: (nome: string) => `source failing: ${nome}`,
    },
    cellaNota: "The score may lack the latest data. Details under",
    cellaLink: "Sources",
  },
);

function durata(min: number, lingua: "it" | "en"): string {
  if (min % 1440 === 0) {
    const g = min / 1440;
    return lingua === "it"
      ? `${g} ${g === 1 ? "giorno" : "giorni"}`
      : `${g} ${g === 1 ? "day" : "days"}`;
  }
  if (min % 60 === 0) {
    const h = min / 60;
    return lingua === "it"
      ? `${h} ${h === 1 ? "ora" : "ore"}`
      : `${h} ${h === 1 ? "hour" : "hours"}`;
  }
  return `${min} min`;
}

/** La classe del semaforo: «in ritardo» è giallo, «ignoto» resta neutro. */
export const SEMAFORO: Record<SourceStatus, string> = {
  ok: "verde",
  stale: "giallo",
  error: "rosso",
  unknown: "ignoto",
};

export function SourceStatusBadge({
  status,
  staleAfterMinutes,
}: {
  status: SourceStatus;
  staleAfterMinutes?: number | null;
}): JSX.Element {
  const t = useTesti(T);
  const spiega =
    status === "unknown"
      ? t.ignoto
      : status === "stale" && staleAfterMinutes
        ? t.ritardo(staleAfterMinutes)
        : undefined;
  return (
    <span
      className={`fonte-badge semaforo-${SEMAFORO[status]}`}
      data-stato={status}
      title={spiega}
      aria-label={spiega ? `${t.stato[status]} (${spiega})` : undefined}
    >
      <span className="semaforo-etichetta">{t.stato[status]}</span>
    </span>
  );
}

/** Le fonti dinamiche che alimentano il punteggio del pericolo e non stanno
 * bene: in errore o in ritardo. La verifica a posteriori (`validation`) e i
 * dati statici non muovono il punteggio di oggi e restano fuori. */
export function fontiCheNonStannoBene(
  fonti: readonly SourceHealth[],
  hazard: HazardType,
): SourceHealth[] {
  return fonti.filter(
    (f) =>
      !f.static &&
      (f.status === "error" || f.status === "stale") &&
      f.feeds.some((a) => a.hazard === hazard && a.component !== "validation"),
  );
}

// Una lettura per minuto basta a tutte le schede aperte: lo stato delle fonti
// si aggiorna al battito del worker, non a ogni clic.
const VALIDITA_MS = 60_000;
let letta: { quando: number; fonti: Promise<SourceHealth[]> } | null = null;

function fontiRecenti(): Promise<SourceHealth[]> {
  const adesso = Date.now();
  if (!letta || adesso - letta.quando > VALIDITA_MS) {
    const fonti = defaultApiClient
      .getSourcesHealth()
      .then((r) => (Array.isArray(r?.sources) ? r.sources : []));
    // Una lettura fallita non resta in memoria: la prossima scheda riprova.
    fonti.catch(() => {
      letta = null;
    });
    letta = { quando: adesso, fonti };
  }
  return letta.fonti;
}

/** Solo per i test: dimentica la lettura in memoria. */
export function dimenticaFonti(): void {
  letta = null;
}

/** Nella scheda della cella: niente quando tutte le fonti del pericolo stanno
 * bene, o quando la salute non si legge (non si sa, e non si inventa). */
export function CellSourcesNotice({
  hazard,
}: {
  hazard: HazardType;
}): JSX.Element | null {
  const t = useTesti(T);
  const [fonti, setFonti] = useState<SourceHealth[]>([]);
  useEffect(() => {
    let vivo = true;
    fontiRecenti()
      .then((f) => {
        if (vivo) setFonti(f);
      })
      .catch(() => {
        if (vivo) setFonti([]);
      });
    return () => {
      vivo = false;
    };
  }, []);
  const male = fontiCheNonStannoBene(fonti, hazard);
  if (male.length === 0) return null;
  return (
    <div className="cella-fonti" role="note" aria-label={t.cellaTitolo}>
      <ul>
        {male.map((f) => (
          <li key={f.id}>
            <span
              className={`fonte-badge semaforo-${SEMAFORO[f.status]}`}
              data-stato={f.status}
            >
              <span className="semaforo-etichetta">
                {f.status === "error"
                  ? t.cella.error(f.name)
                  : t.cella.stale(f.name)}
              </span>
            </span>
          </li>
        ))}
      </ul>
      <small>
        {t.cellaNota} <a href="#/fonti">{t.cellaLink}</a>.
      </small>
    </div>
  );
}

export default SourceStatusBadge;
