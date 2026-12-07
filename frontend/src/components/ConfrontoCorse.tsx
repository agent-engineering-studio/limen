import { useEffect, useMemo, useState } from "react";
import type { JSX } from "react";
import { Button, NativeSelect, Skeleton, Text } from "@mantine/core";

import { copernicusModificato } from "../lib/attribuzioni";
import { defaultApiClient } from "../lib/api-client";
import { useNomePericolo } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import { useEtichetteRischio } from "../lib/risk-colors";
import type {
  ForecastRun,
  ForecastRunStep,
  ForecastRunsResponse,
  HazardType,
  RiskLevel,
} from "../types";

// Il confronto fra l'ultima corsa previsionale e una precedente (#843).
//
// **Sullo stesso momento di validità**, non sullo stesso anticipo: «+24 h»
// di oggi e «+24 h» di ieri parlano di due giorni diversi, e la loro
// differenza mescolerebbe l'aggiornamento della previsione con l'evoluzione
// del fenomeno. Con quattro corse al giorno e scadenze a 24/48/72 h la corsa
// che condivide gli istanti di quella di oggi è quella di ieri alla stessa
// ora: è il default, e ogni altra si sceglie.
//
// Lo storico tiene solo le celle da Moderato in su. Una scadenza senza righe
// è «sotto Moderato o non archiviata», mai «Basso», e il delta si calcola
// solo dove i due numeri ci sono tutti e due e sono misurati.

export type Variazione =
  | { tipo: "delta"; delta: number; da: RiskLevel; a: RiskLevel }
  | { tipo: "sale"; a: RiskLevel }
  | { tipo: "scende"; da: RiskLevel }
  | { tipo: "entrambeSotto" }
  | { tipo: "nonMisurato" }
  | { tipo: "nonCalcolata" };

/** Pure: come cambia una scadenza dalla corsa B alla corsa A. */
export function variazione(a: ForecastRunStep, b: ForecastRunStep | undefined): Variazione {
  if (b === undefined) return { tipo: "nonCalcolata" };
  if (!a.measured || !b.measured) return { tipo: "nonMisurato" };
  if (a.score !== null && a.level !== null && b.score !== null && b.level !== null) {
    return { tipo: "delta", delta: a.score - b.score, da: b.level, a: a.level };
  }
  if (a.level !== null) return { tipo: "sale", a: a.level };
  if (b.level !== null) return { tipo: "scende", da: b.level };
  return { tipo: "entrambeSotto" };
}

/** Pure: le scadenze di B allineate a quelle di A per istante di validità. */
export function allinea(a: ForecastRun, b: ForecastRun | undefined): (ForecastRunStep | undefined)[] {
  return a.steps.map((p) =>
    b?.steps.find((q) => new Date(q.valid_at).getTime() === new Date(p.valid_at).getTime()),
  );
}

/** Pure: le corse riuscite, le sole che si confrontano. Una corsa riuscita
 *  senza celle da Moderato in su (`empty`) è una corsa: è il risultato. */
export function riuscite(runs: ForecastRun[]): ForecastRun[] {
  return runs.filter((r) => r.state === "rows" || r.state === "empty");
}

/** Pure: la corsa B di default — la più recente prima di A che condivide
 *  almeno un istante di validità. `runs` sono le corse riuscite. */
export function corsaDiConfronto(runs: ForecastRun[]): number | null {
  const [a, ...prima] = runs;
  if (a === undefined) return null;
  const i = prima.findIndex((b) => allinea(a, b).some((p) => p !== undefined));
  return i < 0 ? null : i + 1;
}

const T = testi(
  {
    titolo: "Confronto fra corse previsionali",
    caricamento: "Carico le corse archiviate…",
    errore: "Le corse archiviate non si sono potute leggere.",
    riprova: "Riprova",
    vuoto: (nome: string) =>
      `Nessuna corsa previsionale riuscita di ${nome} nelle ultime 48 ore.`,
    nonRiuscite: (elenco: string) =>
      `Corse più recenti mancanti o fallite: ${elenco}. A è l'ultima riuscita.`,
    statoCorsa: { failed: "fallita", missing: "mancante" } as Record<string, string>,
    unaSola:
      "C'è una sola corsa riuscita in questa finestra: non c'è ancora nulla da confrontare.",
    corsaA: "Corsa A (ultima)",
    corsaB: "Corsa B",
    emessa: (fascia: string, partita: string) => `${fascia} · partita ${partita}`,
    vuota: " · nessuna cella da Moderato in su in Italia",
    nessunaComune: "nessuna con scadenze in comune",
    validoPer: "Valido per",
    anticipo: (h: number) => `+${h} h`,
    variazione: "Variazione",
    sotto: "sotto Moderato o non misurata",
    sottoOvunque: "sotto Moderato ovunque",
    nonMisurato: "non misurato",
    nonCalcolata: "nessuna scadenza a quest'ora",
    delta: (d: string, da: string, a: string) => (da === a ? `${d} (${a})` : `${d} · ${da} → ${a}`),
    sale: (a: string) => `sale sopra Moderato · ${a}`,
    scende: (da: string) => `scende sotto Moderato (era ${da})`,
    entrambeSotto: "sotto Moderato in entrambe",
    nonConfrontabile: "non confrontabile",
    nonMisuratoConfronto: "non confrontabile: non misurato",
    caption: (nome: string) =>
      `${nome}: cella peggiore del comune per ogni scadenza, nelle due corse, allineate sullo stesso momento di validità.`,
    notaSoglia:
      "Lo storico tiene solo le celle da Moderato in su, e non quelle non misurate sotto Moderato: «sotto Moderato» non vuol dire Basso. Se la corsa è girata lo dice il registro dello scheduler, non le righe.",
    notaAggiornamento:
      "La variazione è l'aggiornamento della previsione per lo stesso momento, non l'evoluzione del fenomeno. Pericolo stimato, non allerta.",
    fuso: "Orari nel fuso del browser.",
  },
  {
    titolo: "Forecast run comparison",
    caricamento: "Loading the stored runs…",
    errore: "The stored runs could not be read.",
    riprova: "Retry",
    vuoto: (nome: string) => `No successful ${nome} forecast run in the last 48 hours.`,
    nonRiuscite: (elenco: string) =>
      `More recent runs missing or failed: ${elenco}. A is the latest successful one.`,
    statoCorsa: { failed: "failed", missing: "missing" } as Record<string, string>,
    unaSola: "Only one successful run in this window: nothing to compare yet.",
    corsaA: "Run A (latest)",
    corsaB: "Run B",
    emessa: (fascia: string, partita: string) => `${fascia} · started ${partita}`,
    vuota: " · no cell at Moderate or above in Italy",
    nessunaComune: "none with shared times",
    validoPer: "Valid for",
    anticipo: (h: number) => `+${h} h`,
    variazione: "Change",
    sotto: "below Moderate or not measured",
    sottoOvunque: "below Moderate everywhere",
    nonMisurato: "not measured",
    nonCalcolata: "no step at this time",
    delta: (d: string, da: string, a: string) => (da === a ? `${d} (${a})` : `${d} · ${da} → ${a}`),
    sale: (a: string) => `rises above Moderate · ${a}`,
    scende: (da: string) => `drops below Moderate (was ${da})`,
    entrambeSotto: "below Moderate in both",
    nonConfrontabile: "not comparable",
    nonMisuratoConfronto: "not comparable: not measured",
    caption: (nome: string) =>
      `${nome}: the municipality's worst cell per step, in the two runs, aligned on the same valid time.`,
    notaSoglia:
      "The history keeps only cells at Moderate and above, not unmeasured cells below Moderate: «below Moderate» does not mean Low. Whether a run happened comes from the scheduler's record, not from stored rows.",
    notaAggiornamento:
      "The change is the forecast update for the same moment, not the evolution of the event. Estimated hazard, not a warning.",
    fuso: "Times in the browser's time zone.",
  },
);

function ora(iso: string, loc: string): string {
  return new Date(iso).toLocaleString(loc, {
    weekday: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

export default function ConfrontoCorse({
  istatCode,
  hazard,
}: {
  istatCode: string;
  hazard: HazardType;
}): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const { lingua } = useLingua();
  const etichette = useEtichetteRischio();
  const nomePericolo = useNomePericolo();
  const [dati, setDati] = useState<ForecastRunsResponse | null>(null);
  const [errore, setErrore] = useState(false);
  const [tentativo, setTentativo] = useState(0);
  const [sceltaB, setSceltaB] = useState<number | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    setDati(null);
    setErrore(false);
    setSceltaB(null);
    defaultApiClient
      .getComuneForecastRuns(istatCode, hazard, ctrl.signal)
      .then(setDati)
      .catch(() => {
        if (!ctrl.signal.aborted) setErrore(true);
      });
    return () => ctrl.abort();
  }, [istatCode, hazard, tentativo]);

  const tutte = useMemo(() => dati?.runs ?? [], [dati]);
  const runs = useMemo(() => riuscite(tutte), [tutte]);
  const indiceB = sceltaB ?? corsaDiConfronto(runs);
  const a = runs[0];
  // Le corse più recenti di A che non sono riuscite: vanno dette, o A
  // sembrerebbe l'ultima corsa e non l'ultima riuscita.
  const saltate = a === undefined ? [] : tutte.slice(0, tutte.indexOf(a));
  const b = indiceB === null ? undefined : runs[indiceB];
  const nome = nomePericolo(hazard);
  const numero = (n: number): string =>
    n.toLocaleString(loc, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const conSegno = (n: number): string => (n > 0 ? `+${numero(n)}` : n < 0 ? `−${numero(-n)}` : numero(0));

  const cella = (p: ForecastRunStep | undefined, corsa: ForecastRun | undefined): string =>
    p === undefined
      ? t.nonCalcolata
      : !p.measured
        ? t.nonMisurato
        : p.level === null || p.score === null
          ? corsa?.state === "empty"
            ? t.sottoOvunque
            : t.sotto
          : `${etichette[p.level]} · ${numero(p.score)}`;
  const intestazione = (r: ForecastRun): string =>
    t.emessa(ora(r.slot, loc), r.issued_at ? ora(r.issued_at, loc) : "—") +
    (r.state === "empty" ? t.vuota : "");

  const testoVariazione = (v: Variazione): string => {
    switch (v.tipo) {
      case "delta":
        return t.delta(conSegno(v.delta), etichette[v.da], etichette[v.a]);
      case "sale":
        return t.sale(etichette[v.a]);
      case "scende":
        return t.scende(etichette[v.da]);
      case "entrambeSotto":
        return t.entrambeSotto;
      case "nonMisurato":
        return t.nonMisuratoConfronto;
      case "nonCalcolata":
        return t.nonConfrontabile;
    }
  };

  let corpo: JSX.Element;
  if (errore) {
    corpo = (
      <div role="alert" className="confronto-stato">
        <Text size="xs">{t.errore}</Text>
        <Button size="compact-xs" variant="default" onClick={() => setTentativo((n) => n + 1)}>
          {t.riprova}
        </Button>
      </div>
    );
  } else if (dati === null) {
    corpo = (
      <div aria-busy="true">
        <Text size="xs" c="dimmed">
          {t.caricamento}
        </Text>
        <Skeleton height={60} mt={4} />
      </div>
    );
  } else if (a === undefined) {
    corpo = (
      <Text size="xs" c="dimmed">
        {t.vuoto(nome.toLowerCase())}
      </Text>
    );
  } else {
    const allineate = allinea(a, b);
    corpo = (
      <>
        <Text size="xs">
          <strong>{t.corsaA}</strong>: {intestazione(a)}
        </Text>
        {saltate.length > 0 ? (
          <Text size="xs" c="dimmed">
            {t.nonRiuscite(
              saltate
                .map((r) => `${ora(r.slot, loc)} (${t.statoCorsa[r.state] ?? r.state})`)
                .join(", "),
            )}
          </Text>
        ) : null}
        {runs.length < 2 ? (
          <Text size="xs" c="dimmed">
            {t.unaSola}
          </Text>
        ) : (
          <NativeSelect
            size="xs"
            label={t.corsaB}
            value={indiceB === null ? "" : String(indiceB)}
            onChange={(e) => setSceltaB(Number(e.currentTarget.value))}
            data={[
              ...(indiceB === null ? [{ value: "", label: t.nessunaComune }] : []),
              ...runs.slice(1).map((r, i) => ({
                value: String(i + 1),
                label: intestazione(r),
              })),
            ]}
          />
        )}
        <table className="confronto-tabella">
          <caption>{t.caption(nome)}</caption>
          <thead>
            <tr>
              <th scope="col">{t.validoPer}</th>
              <th scope="col">A</th>
              <th scope="col">B</th>
              <th scope="col">{t.variazione}</th>
            </tr>
          </thead>
          <tbody>
            {a.steps.map((p, i) => {
              const q = allineate[i];
              return (
                <tr key={p.valid_at}>
                  <th scope="row">{ora(p.valid_at, loc)}</th>
                  <td>
                    <span className="mono">{t.anticipo(p.horizon_h)}</span> {cella(p, a)}
                  </td>
                  <td>
                    {q ? <span className="mono">{t.anticipo(q.horizon_h)}</span> : null}{" "}
                    {b === undefined ? "—" : cella(q, b)}
                  </td>
                  <td>{b === undefined ? "—" : testoVariazione(variazione(p, q))}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <Text size="xs" c="dimmed">
          {t.notaSoglia} {t.notaAggiornamento} {t.fuso}
        </Text>
        {hazard === "flood" ? (
          <Text size="xs" c="dimmed">
            {copernicusModificato(undefined, lingua)}
          </Text>
        ) : null}
      </>
    );
  }

  return (
    <section className="confronto-corse" aria-label={t.titolo}>
      <Text size="xs" fw={600}>
        {t.titolo} · {nome.toLowerCase()}
      </Text>
      {corpo}
    </section>
  );
}
