// Il laboratorio (#834): gli esperimenti che misurano le varianti del motore
// contro la v1, mentre girano e quando hanno finito. In sola lettura, come
// tutta la mappa: la coda e le decisioni sono comandi (`limen lab`), non
// pulsanti. I numeri sono quelli del report di ogni corsa, letti dal suo
// `.metriche.json`, mai ricalcolati qui.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { testi, useLocale, useTesti } from "../lib/i18n";
import type { Esperimento, MetrichePerComune } from "../types";

/** Ogni quanto si rileggono gli esperimenti: un backtest avanza di un giorno in pochi secondi. */
export const AGGIORNA_MS = 30_000;

const pct = (x: number, cifre = 1): string => `${(x * 100).toFixed(cifre)} %`;

/** Pure: quanto è avanti una corsa, fra 0 e 1, se lo sa. */
export function quotaFatta(e: Esperimento): number | null {
  const a = e.avanzamento;
  if (!a?.ore_totali || a.ore_fatte == null) return null;
  return Math.min(1, a.ore_fatte / a.ore_totali);
}

/** Pure: la quota dei comuni colti con il carico fissato, o null senza eventi. */
export function coltiACarico(c: MetrichePerComune | null | undefined): number | null {
  if (!c || c.eventi === 0) return null;
  return c.colti_carico / c.eventi;
}

/** Pure: l'obiettivo dell'epica raggiunto? Mai vero senza eventi né sopra il carico. */
export function obiettivoRaggiunto(c: MetrichePerComune | null | undefined): boolean {
  const colti = coltiACarico(c);
  return (
    c != null && colti != null && colti >= c.obiettivo && c.carico_effettivo <= c.carico_massimo + 1e-9
  );
}

const T = testi(
  {
    pagina: "Laboratorio",
    eyebrow: "Laboratorio · sperimentale",
    titolo: "Esperimenti sul motore",
    lede: (
      <>
        Ogni esperimento rigioca un periodo passato con una variante del motore e la misura sulle
        frane vere, con il metro dell&apos;epica #345: quanti comuni colpiti erano già in allerta
        entro 72 ore, e quanti comuni-giorno in allerta è costato. Il 90 % con il 10 % è un{" "}
        <strong>obiettivo di ricerca</strong>, non una prestazione raggiunta. Nessun esperimento
        cambia la mappa: decide una persona.
      </>
    ),
    caricamento: "Caricamento degli esperimenti…",
    errore: "Impossibile leggere gli esperimenti.",
    vuoto: "Nessun esperimento in coda né eseguito.",
    inCorso: "In corso",
    inCoda: "In coda",
    risultati: "Risultati",
    fase: (f: string) => `fase: ${f}`,
    ore: (fatte: number, tot: number) => `${fatte} di ${tot} ore rigiocate`,
    aggiornato: "aggiornato ",
    iniziato: "iniziato ",
    nome: "Esperimento",
    regione: "Regione",
    periodo: "Periodo",
    comuni: "Comuni con frana",
    colti: "Colti ≥ Moderato",
    carico: "Comuni-giorno in allerta",
    coltiCarico: (c: number) => `Colti con il ${Math.round(c * 100)} % di carico`,
    coltiCaricoBreve: "Colti a carico fisso",
    decisione: "Decisione",
    daDecidere: "da decidere",
    fallito: "fallito",
    annullato: "annullato",
    obiettivo: "obiettivo raggiunto",
    nonMisurato: "senza eventi: non misurato",
    dettagli: "Report e provenienza",
    commit: "commit",
    parametri: "Parametri",
    nota: (
      <>
        Le righe si aggiornano da sole ogni 30 secondi. Gli esperimenti si mettono in coda con{" "}
        <code>limen lab aggiungi</code> e si decidono con <code>limen lab decidi</code>.
      </>
    ),
  },
  {
    pagina: "Laboratory",
    eyebrow: "Laboratory · experimental",
    titolo: "Experiments on the engine",
    lede: (
      <>
        Each experiment replays a past period with a variant of the engine and measures it against
        real landslides, with epic #345&apos;s yardstick: how many hit municipalities were already
        on alert within 72 hours, and how many municipality-days on alert it cost. 90 % at 10 % is
        a <strong>research goal</strong>, not an achieved performance. No experiment changes the
        map: a person decides.
      </>
    ),
    caricamento: "Loading experiments…",
    errore: "Could not read the experiments.",
    vuoto: "No experiment queued or run.",
    inCorso: "Running",
    inCoda: "Queued",
    risultati: "Results",
    fase: (f: string) => `stage: ${f}`,
    ore: (fatte: number, tot: number) => `${fatte} of ${tot} hours replayed`,
    aggiornato: "updated ",
    iniziato: "started ",
    nome: "Experiment",
    regione: "Region",
    periodo: "Period",
    comuni: "Municipalities with a landslide",
    colti: "Caught ≥ Moderate",
    carico: "Municipality-days on alert",
    coltiCarico: (c: number) => `Caught at ${Math.round(c * 100)} % load`,
    coltiCaricoBreve: "Caught at fixed load",
    decisione: "Decision",
    daDecidere: "pending",
    fallito: "failed",
    annullato: "cancelled",
    obiettivo: "goal reached",
    nonMisurato: "no events: not measured",
    dettagli: "Report and provenance",
    commit: "commit",
    parametri: "Parameters",
    nota: (
      <>
        Rows refresh by themselves every 30 seconds. Experiments are queued with{" "}
        <code>limen lab aggiungi</code> and decided with <code>limen lab decidi</code>.
      </>
    ),
  },
);

function Quando({ iso }: { iso: string }): JSX.Element {
  const loc = useLocale();
  const d = new Date(iso);
  return (
    <time dateTime={iso}>
      {d.toLocaleString(loc, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
    </time>
  );
}

function periodo(e: Esperimento): string {
  const m = e.metriche;
  const inizio = m?.inizio ?? e.parametri.LIMEN_BACKTEST_START ?? "";
  const fine = m?.fine ?? e.parametri.LIMEN_BACKTEST_END ?? "";
  return `${inizio.slice(0, 10)} → ${fine.slice(0, 10)}`;
}

function InCorso({ e }: { e: Esperimento }): JSX.Element {
  const t = useTesti(T);
  const quota = quotaFatta(e);
  const a = e.avanzamento;
  return (
    <li className="lab-corsa">
      <strong>{e.nome}</strong> · {e.parametri.LIMEN_BACKTEST_AOI}
      {e.descrizione && <p className="shadow-muted">{e.descrizione}</p>}
      {quota != null ? (
        <>
          <progress max={1} value={quota} aria-label={e.nome} />{" "}
          <span>
            {Math.round(quota * 100)} % · {t.ore(a?.ore_fatte ?? 0, a?.ore_totali ?? 0)}
          </span>
        </>
      ) : (
        a?.fase && <span className="shadow-muted">{t.fase(a.fase)}</span>
      )}
      <p className="shadow-muted">
        {e.iniziato_at && <>{t.iniziato}<Quando iso={e.iniziato_at} /></>}
        {a?.aggiornato && <> · {t.aggiornato}<Quando iso={a.aggiornato} /></>}
      </p>
    </li>
  );
}

function Esito({ e }: { e: Esperimento }): JSX.Element {
  const t = useTesti(T);
  if (e.stato === "fallito") return <span className="lab-esito lab-fallito">{t.fallito}</span>;
  if (e.stato === "annullato") return <span className="shadow-muted">{t.annullato}</span>;
  if (e.decisione) {
    return <span className={`lab-esito lab-${e.decisione.toLowerCase()}`}>{e.decisione}</span>;
  }
  return <span className="shadow-muted">{t.daDecidere}</span>;
}

function Riga({ e }: { e: Esperimento }): JSX.Element {
  const t = useTesti(T);
  const c = e.metriche?.per_comune;
  const colti = coltiACarico(c);
  return (
    <>
      <tr>
        <td>
          <strong>{e.nome}</strong>
          {e.descrizione && <div className="shadow-muted">{e.descrizione}</div>}
        </td>
        <td>{e.metriche?.aoi ?? e.parametri.LIMEN_BACKTEST_AOI}</td>
        <td>{periodo(e)}</td>
        <td>{c ? c.eventi : "—"}</td>
        <td>{c && c.eventi ? `${pct(c.colti_classe / c.eventi, 0)} (${c.colti_classe})` : "—"}</td>
        <td>{c ? pct(c.carico_classe) : "—"}</td>
        <td>
          {colti == null ? (
            c ? <span className="shadow-muted">{t.nonMisurato}</span> : "—"
          ) : (
            <>
              {pct(colti, 0)} ({c?.colti_carico}) · {pct(c?.carico_effettivo ?? 0)}
              {obiettivoRaggiunto(c) && <span className="lab-esito lab-go"> {t.obiettivo}</span>}
            </>
          )}
        </td>
        <td>
          <Esito e={e} />
          {e.decisione_nota && <div className="shadow-muted">{e.decisione_nota}</div>}
        </td>
      </tr>
      <tr className="lab-dettagli">
        <td colSpan={8}>
          <Dettagli e={e} />
        </td>
      </tr>
    </>
  );
}

function Dettagli({ e }: { e: Esperimento }): JSX.Element {
  const t = useTesti(T);
  const [aperto, setAperto] = useState(false);
  const [report, setReport] = useState<string | null>(null);
  useEffect(() => {
    if (!aperto || report != null || e.stato !== "finito") return;
    const ctl = new AbortController();
    defaultApiClient
      .getEsperimento(e.id, ctl.signal)
      .then((d) => setReport(d.report ?? ""))
      .catch(() => setReport(""));
    return () => ctl.abort();
  }, [aperto, report, e.id, e.stato]);
  return (
    <details onToggle={(ev) => setAperto((ev.target as HTMLDetailsElement).open)}>
      <summary>{t.dettagli}</summary>
      <p className="shadow-muted">
        {t.parametri}:{" "}
        {Object.entries(e.parametri)
          .map(([k, v]) => `${k.replace("LIMEN_BACKTEST_", "")}=${v}`)
          .join(" · ")}
        {e.provenienza?.commit && (
          <>
            {" "}
            · {t.commit} <code>{e.provenienza.commit.slice(0, 7)}</code>
          </>
        )}
      </p>
      {e.errore && <pre className="lab-report">{e.errore}</pre>}
      {report && <pre className="lab-report">{report}</pre>}
    </details>
  );
}

export default function LaboratorioPage(): JSX.Element {
  const t = useTesti(T);
  const [dati, setDati] = useState<Esperimento[] | null>(null);
  const [errore, setErrore] = useState(false);

  useEffect(() => {
    let ctl = new AbortController();
    const leggi = (): void => {
      ctl.abort();
      ctl = new AbortController();
      defaultApiClient
        .getEsperimenti(ctl.signal)
        .then((r) => {
          setDati(r.esperimenti);
          setErrore(false);
        })
        .catch((err: unknown) => {
          if ((err as Error).name !== "AbortError") setErrore(true);
        });
    };
    leggi();
    const timer = window.setInterval(leggi, AGGIORNA_MS);
    return () => {
      window.clearInterval(timer);
      ctl.abort();
    };
  }, []);

  const inCorso = dati?.filter((e) => e.stato === "in_corso") ?? [];
  const inCoda = dati?.filter((e) => e.stato === "in_coda") ?? [];
  const finiti = dati?.filter((e) => !["in_corso", "in_coda"].includes(e.stato)) ?? [];

  return (
    <div className="explainer sci" aria-label={t.pagina}>
      <header>
        <p className="exp-eyebrow">{t.eyebrow}</p>
        <h2>{t.titolo}</h2>
        <p className="exp-lede">{t.lede}</p>
      </header>
      {errore && <p role="alert">{t.errore}</p>}
      {dati == null && !errore && <p className="shadow-muted">{t.caricamento}</p>}
      {dati != null && dati.length === 0 && <p className="shadow-muted">{t.vuoto}</p>}
      {inCorso.length > 0 && (
        <section>
          <h3>{t.inCorso}</h3>
          <ul className="lab-lista">
            {inCorso.map((e) => (
              <InCorso key={e.id} e={e} />
            ))}
          </ul>
        </section>
      )}
      {inCoda.length > 0 && (
        <section>
          <h3>
            {t.inCoda} ({inCoda.length})
          </h3>
          <ol className="lab-lista">
            {inCoda.map((e) => (
              <li key={e.id}>
                <strong>{e.nome}</strong> · {e.parametri.LIMEN_BACKTEST_AOI} · {periodo(e)}
              </li>
            ))}
          </ol>
        </section>
      )}
      {finiti.length > 0 && (
        <section>
          <h3>{t.risultati}</h3>
          <div className="lab-scorri">
            <table className="shadow-table">
              <thead>
                <tr>
                  <th>{t.nome}</th>
                  <th>{t.regione}</th>
                  <th>{t.periodo}</th>
                  <th>{t.comuni}</th>
                  <th>{t.colti}</th>
                  <th>{t.carico}</th>
                  <th>
                    {finiti[0]?.metriche?.per_comune
                      ? t.coltiCarico(finiti[0].metriche.per_comune.carico_massimo)
                      : t.coltiCaricoBreve}
                  </th>
                  <th>{t.decisione}</th>
                </tr>
              </thead>
              <tbody>
                {finiti.map((e) => (
                  <Riga key={e.id} e={e} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <p className="shadow-muted">{t.nota}</p>
    </div>
  );
}
