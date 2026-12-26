// La barra della situazione sotto la testata della mappa (#840): un chip per
// pericolo con la classe più alta raggiunta, l'ora dell'ultimo calcolo e lo
// stato delle fonti. Tutto da payload che esistono già —
// `/api/report/national` e `/api/installazione/salute` — nessun endpoint
// nuovo.
//
// I chip sono anche il selettore del pericolo: sul telefono la colonna con il
// selettore completo sta in un pannello chiuso, e la scelta del pericolo deve
// restare a un tocco dalla mappa.

import { useCallback, useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { useHazard, useNomePericolo } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import { isStale, relativeTime } from "../lib/panel-state";
import { verdictFromTotals, type VerdictTone } from "../lib/verdict";
import type { HazardType, NationalHazardBlock, SaluteStato } from "../types";
import { LETTERE } from "./HazardSelector";
import { config } from "../lib/env";

const ORDINE: HazardType[] = ["landslide", "flood", "wildfire"];

type StatoChip = VerdictTone;

const T = testi(
  {
    tutti: "Tutti",
    nomi: { landslide: "Frane", flood: "Allagamenti", wildfire: "Incendi" } satisfies Record<HazardType, string>,
    regione: "Situazione",
    pericoli: "Classe più alta per pericolo",
    classe: {
      alert: "alta o superiore",
      watch: "moderata",
      quiet: "sotto soglia",
      unknown: "non calcolato",
    } satisfies Record<StatoChip, string>,
    fermo: "dato fermo",
    senzaDati: "senza dati",
    datiParziali: "dati parziali",
    caricamento: "in caricamento",
    ultimoCalcolo: "Ultimo calcolo",
    mai: "—",
    fonti: "Stato fonti",
    fontiOk: "in funzione",
    fontiErrore: (n: number) => (n === 1 ? "1 in errore" : `${n} in errore`),
    fontiParziali: "dati parziali",
    fontiIgnote: "—",
    fontiTitolo: "Fonti, quote e celle non misurate",
    nonDisponibile: "Quadro non disponibile",
    riprova: "Riprova",
    stima: "Pericolo stimato, non allerta ufficiale",
  },
  {
    tutti: "All",
    nomi: { landslide: "Landslides", flood: "Floods", wildfire: "Wildfires" },
    regione: "Situation",
    pericoli: "Highest class per hazard",
    classe: {
      alert: "high or above",
      watch: "moderate",
      quiet: "below threshold",
      unknown: "not computed",
    },
    fermo: "stale data",
    senzaDati: "no data",
    datiParziali: "partial data",
    caricamento: "loading",
    ultimoCalcolo: "Last computed",
    mai: "—",
    fonti: "Source status",
    fontiOk: "working",
    fontiErrore: (n: number) => `${n} failing`,
    fontiParziali: "partial data",
    fontiIgnote: "—",
    fontiTitolo: "Sources, quotas and unmeasured cells",
    nonDisponibile: "Overview unavailable",
    riprova: "Retry",
    stima: "Estimated hazard, not an official warning",
  },
);

/** La classe di un pericolo nella barra. Senza un calcolo è «non calcolato»,
 *  mai «sotto soglia»: un pericolo che non gira non è un pericolo calmo. */
export function hazardChipState(b: Pick<NationalHazardBlock, "totals" | "computed_at">): StatoChip {
  if (b.computed_at === null) return "unknown";
  return verdictFromTotals(b.totals).tone;
}

export type SourceTone = "ok" | "partial" | "error";

/** In errore vince su parziale: una fonte ferma spiega le celle non misurate,
 *  non il contrario. */
export function sourceStatus(s: Pick<SaluteStato, "fonti" | "non_misurate">): {
  tone: SourceTone;
  failing: number;
} {
  const failing = s.fonti.filter((f) => f.in_errore).length;
  if (failing > 0) return { tone: "error", failing };
  if (s.non_misurate.some((n) => n.celle > 0)) return { tone: "partial", failing: 0 };
  return { tone: "ok", failing: 0 };
}

/** Il calcolo più recente fra i pericoli, o `null` se nessuno ha girato. */
export function lastComputed(blocks: Pick<NationalHazardBlock, "computed_at">[]): string | null {
  let ultimo: string | null = null;
  for (const b of blocks) {
    if (b.computed_at && (ultimo === null || Date.parse(b.computed_at) > Date.parse(ultimo))) {
      ultimo = b.computed_at;
    }
  }
  return ultimo;
}

function StatoFonti(): JSX.Element {
  const t = useTesti(T);
  const [salute, setSalute] = useState<SaluteStato | null>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    defaultApiClient
      .getSalute(ctrl.signal)
      .then(setSalute)
      // Senza risposta il chip resta «—»: non sapere non è «tutto bene».
      .catch(() => undefined);
    return () => ctrl.abort();
  }, []);
  const stato = salute ? sourceStatus(salute) : null;
  const testo =
    stato === null
      ? t.fontiIgnote
      : stato.tone === "error"
        ? t.fontiErrore(stato.failing)
        : stato.tone === "partial"
          ? t.fontiParziali
          : t.fontiOk;
  return (
    <a
      href="#/installazione"
      className={`sb-fonti tone-${stato?.tone ?? "unknown"}`}
      title={t.fontiTitolo}
    >
      <span className="sb-etichetta">{t.fonti}</span>
      <span className="sb-valore">{testo}</span>
    </a>
  );
}

export function SituationBar(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = useLocale();
  const nome = useNomePericolo();
  const { available, view, select } = useHazard();
  const [blocchi, setBlocchi] = useState<NationalHazardBlock[] | null>(null);
  const [errore, setErrore] = useState(false);
  const [tentativo, setTentativo] = useState(0);
  const riprova = useCallback(() => setTentativo((n) => n + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    setErrore(false);
    defaultApiClient
      .getNationalReport(ctrl.signal)
      .then((r) => setBlocchi(r.hazards))
      .catch(() => {
        if (!ctrl.signal.aborted) setErrore(true);
      });
    return () => ctrl.abort();
  }, [tentativo]);

  // I pericoli che il deployment sa valutare, anche prima che il quadro
  // arrivi: la riga non deve cambiare forma quando la risposta atterra.
  const pericoli = ORDINE.filter(
    (h) => available.some((a) => a.hazard === h) || blocchi?.some((b) => b.hazard === h),
  );
  const ultimo = blocchi ? lastComputed(blocchi) : null;

  // Sul sito pubblico solo la scelta del pericolo. «Non calcolato» resta:
  // senza, un pericolo che non gira si leggerebbe come calmo.
  if (config.demo) {
    return (
      <div className="zen-pericoli" role="group" aria-label={t.pericoli}>
        {available.length === 1 ? null : (
          <button type="button" aria-pressed={view === "multi"} onClick={() => select("multi")}>
            {t.tutti}
          </button>
        )}
        {pericoli.map((h) => {
          const b = blocchi?.find((x) => x.hazard === h);
          return (
            <button
              key={h}
              type="button"
              aria-pressed={view === h}
              onClick={() => select(h)}
              disabled={!available.some((a) => a.hazard === h)}
            >
              {t.nomi[h]}
              {blocchi && (!b || hazardChipState(b) === "unknown") ? (
                <small> {b?.computed_at ? t.senzaDati : t.classe.unknown}</small>
              ) : null}
            </button>
          );
        })}
        {errore ? (
          <p role="status">
            {t.nonDisponibile}{" "}
            <button type="button" onClick={riprova}>
              {t.riprova}
            </button>
          </p>
        ) : null}
      </div>
    );
  }

  return (
    <section className="situation-bar" aria-label={t.regione}>
      {errore ? (
        <p className="sb-errore" role="status">
          {t.nonDisponibile}{" "}
          <button type="button" className="sb-riprova" onClick={riprova}>
            {t.riprova}
          </button>
        </p>
      ) : (
        <div className="sb-pericoli" role="group" aria-label={t.pericoli}>
          {pericoli.map((h) => {
            const b = blocchi?.find((x) => x.hazard === h);
            // Un pericolo che il quadro non riporta è «non calcolato»; finché
            // il quadro non arriva è «in caricamento», che è un'altra cosa.
            const stato: StatoChip | null = b ? hazardChipState(b) : blocchi ? "unknown" : null;
            const vecchio = b?.computed_at ? isStale(b.computed_at) : false;
            const scelto = view === h;
            return (
              <button
                key={h}
                type="button"
                className={`sb-pericolo ${scelto ? "on" : ""}`}
                aria-pressed={scelto}
                onClick={() => select(h)}
                disabled={!available.some((a) => a.hazard === h)}
              >
                <span className={`hz-lettera hz-${h}`} aria-hidden>
                  {LETTERE[lingua][h]}
                </span>
                <span className="sb-nome">{nome(h)}</span>
                {stato ? (
                  <span className={`sb-classe tone-${stato}`}>{stato === "unknown" && b?.computed_at ? t.senzaDati : t.classe[stato]}</span>
                ) : (
                  <span className="sb-classe tone-loading">
                    <span aria-hidden>…</span>
                    <span className="sr-only">{t.caricamento}</span>
                  </span>
                )}
                {stato !== "unknown" && b?.totals.not_measured ? (
                  <span className="sb-fermo">{t.datiParziali}</span>
                ) : null}
                {vecchio ? <span className="sb-fermo">{t.fermo}</span> : null}
              </button>
            );
          })}
        </div>
      )}
      <p className="sb-ora">
        <span className="sb-etichetta">{t.ultimoCalcolo}</span>{" "}
        {ultimo ? (
          <time
            className={`mono ${isStale(ultimo) ? "is-stale" : ""}`}
            dateTime={ultimo}
            title={new Date(ultimo).toLocaleString(loc)}
          >
            {new Date(ultimo).toLocaleString(loc, {
              day: "2-digit",
              month: "short",
              hour: "2-digit",
              minute: "2-digit",
            })}{" "}
            · {relativeTime(ultimo, undefined, lingua)}
          </time>
        ) : (
          <span className="mono">{t.mai}</span>
        )}
      </p>
      <StatoFonti />
      <p className="sb-stima">{t.stima}</p>
    </section>
  );
}

export default SituationBar;
