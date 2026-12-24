// Lo stato del laboratorio (#879): la coda con avanzamento, tentativi, durate,
// risorse e impronte; la salute del container, con gli allarmi se una corsa
// supera il tempo o smette di battere; il planner di oggi contro i tetti
// giornalieri, e perché una proposta si è fermata. In sola lettura, come tutta
// la mappa: le azioni sono comandi (`limen lab`). Un numero assente è «non
// registrato», mai zero.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { testi, useLocale, useTesti } from "../lib/i18n";
import type {
  AllarmeLab,
  BudgetProponenteLab,
  ControlloLab,
  CorsaLab,
  PlannerLab,
  SaluteLab,
  StatoLab,
} from "../types";
import { config } from "../lib/env";

/** Ogni quanto si rilegge lo stato: il battito di una corsa arriva ogni 30 secondi. */
export const AGGIORNA_STATO_MS = 30_000;

/** Pure: una durata in secondi, leggibile; «—» se non registrata. */
export function durata(s: number | null | undefined, giorno = "d"): string {
  if (s == null) return "—";
  const tot = Math.round(s);
  if (tot < 60) return `${tot} s`;
  const min = Math.floor(tot / 60);
  if (min < 60) return `${min} min`;
  const ore = Math.floor(min / 60);
  if (ore < 48) return `${ore} h ${String(min % 60).padStart(2, "0")} min`;
  return `${Math.floor(ore / 24)} ${giorno} ${ore % 24} h`;
}

/** Pure: le risorse registrate di un tentativo; null se non ce ne sono. */
export function risorse(
  r: Record<string, number | string | null> | null | undefined,
): string | null {
  if (!r) return null;
  const voci = Object.entries(r).filter(([, v]) => v != null);
  if (voci.length === 0) return null;
  return voci
    .map(([k, v]) =>
      k === "picco_gb" && typeof v === "number"
        ? `${v.toFixed(2)} GB`
        : `${k} ${String(v)}`,
    )
    .join(" · ");
}

/** Pure: il link alla storia di un'impronta (bastano dodici cifre). */
export function hrefImpronta(fp: string): string {
  return `#/laboratorio/storia?impronta=${fp.slice(0, 12)}`;
}

/** Pure: il link alla storia di un'issue. */
export function hrefIssue(issue: number): string {
  return `#/laboratorio/storia?issue=${issue}`;
}

const T = testi(
  {
    lede: "Che cosa sta facendo il laboratorio adesso: le corse in coda e in corso, quelle fallite nelle ultime 24 ore, se il container dà segni di vita, e quante proposte il planner ha fatto oggi contro i tetti giornalieri. Si aggiorna da solo ogni 30 secondi.",
    caricamento: "Caricamento dello stato del laboratorio…",
    errore: "Impossibile leggere lo stato del laboratorio.",
    salute: "Salute",
    inPausa:
      "Laboratorio in pausa: nessuna corsa nuova parte e il planner non propone. Quella in corso finisce. Si riprende con «limen lab resume».",
    pausaTitolo: "in pausa",
    pausaDa: "messa da",
    stato: {
      ok: "attivo",
      alert: "allarme",
      unknown: "mai partito",
    } as Record<SaluteLab["state"], string>,
    ultimaAttivita: "ultimo segno di vita",
    nessunaAttivita: "nessuna corsa registrata",
    conti: (h: SaluteLab) =>
      `${h.running} in corso · ${h.queued} in coda · ${h.failed_24h} tentativi falliti nelle ultime 24 h`,
    limiti: (h: SaluteLab, g: string) =>
      `Una corsa si ferma dopo ${durata(h.timeout_s, g)}; senza battito da più di ${durata(h.lease_s, g)} è considerata interrotta.`,
    allarme: (a: AllarmeLab, g: string): string => {
      if (a.code === "over_timeout")
        return `«${a.name}» è in corso da ${durata(a.seconds, g)}, oltre il limite di ${durata(a.limit_s, g)}.`;
      if (a.code === "stale_heartbeat")
        return `«${a.name}» non dà segni di vita da ${durata(a.seconds, g)} (soglia ${durata(a.limit_s, g)}): potrebbe essersi fermata.`;
      return `${a.queued} corse in coda e nessuna in corso da ${a.seconds == null ? "sempre" : durata(a.seconds, g)}: il container potrebbe essere fermo, o le corse aspettano un prerequisito.`;
    },
    giorno: "g",
    coda: "Coda e corse",
    codaVuota: "Niente in corso, in coda o fallito nelle ultime 24 ore.",
    corsa: "Corsa",
    statoCorsa: "Stato",
    avanzamento: "Avanzamento",
    tentativo: "Tentativo",
    tempo: "Durata o attesa",
    risorse: "Risorse",
    impronta: "Impronta",
    statiCorsa: {
      in_corso: "in corso",
      in_coda: "in coda",
      fallito: "fallito",
      finito: "finito",
      annullato: "annullato",
    } as Record<CorsaLab["state"], string>,
    attesa: (s: string) => `in attesa da ${s}`,
    nonNoto: "non noto",
    nonRegistrate: "non registrate",
    maiPartita: "mai partita",
    oltreTempo: "oltre il tempo",
    battitoFermo: "battito fermo",
    dopo: (nomi: string[]) => `dopo: ${nomi.join(", ")}`,
    storiaIssue: (n: number) => `storia di #${n}`,
    uscita: (c: number) => `codice d'uscita ${c}`,
    errorePieno: "Errore",
    planner: "Planner di oggi",
    modo: {
      propose_only:
        "Solo proposte: una proposta entra in coda quando una persona la accetta (limen lab proposals accept).",
      enqueue:
        "Messa in coda automatica: le proposte valide entrano in coda da sole, entro il tetto giornaliero.",
    } as Record<PlannerLab["mode"], string>,
    giornoUtc: (d: string) => `giorno UTC ${d}`,
    proponente: "Proponente",
    modello: "Modello AI (ed errori di Limen)",
    baseline: "Baseline senza AI",
    proposte: "Proposte registrate",
    inCoda: "Messe in coda",
    di: (n: number, cap: number) => `${n} di ${cap}`,
    restano: (n: number) => (n === 0 ? "tetto raggiunto" : `ne restano ${n}`),
    sessioni: "Sessioni",
    nessunaSessione: "Nessuna sessione del planner oggi.",
    esiti: {
      ok: "riuscita",
      fallback: "fuori contratto",
      call_error: "chiamata fallita",
      skipped: "saltata",
    } as Record<string, string>,
    richieste: (s: {
      requests: number;
      registered: number;
      enqueued: number;
    }) =>
      `${s.requests} richieste · ${s.registered} registrate · ${s.enqueued} in coda`,
    motivo: (m: string): string => {
      const [k, n] = m.split(":");
      if (k === "over_cap") return `${n} oltre il tetto del giorno`;
      if (k === "duplicates") return `${n} già note (doppioni)`;
      if (k === "rejected") return `${n} rifiutate dal broker`;
      return m;
    },
    proposteOggi: "Proposte",
    nessunaProposta: "Nessuna proposta oggi.",
    statiProposta: {
      proposta: "aperta",
      rifiutata: "rifiutata",
      accettata: "accettata",
    } as Record<string, string>,
    prove: "prove",
    esperimento: (id: number) => `esperimento ${id}`,
    deciso: (chi: string) => `deciso da ${chi}`,
  },
  {
    lede: "What the laboratory is doing now: queued and running runs, those that failed in the last 24 hours, whether the container shows signs of life, and how many proposals the planner made today against the daily caps. Refreshes by itself every 30 seconds.",
    caricamento: "Loading the laboratory status…",
    errore: "Could not read the laboratory status.",
    salute: "Health",
    inPausa:
      "Laboratory paused: no new run starts and the planner proposes nothing. A running one finishes. Resume with “limen lab resume”.",
    pausaTitolo: "paused",
    pausaDa: "set by",
    stato: {
      ok: "active",
      alert: "alert",
      unknown: "never started",
    } as Record<SaluteLab["state"], string>,
    ultimaAttivita: "last sign of life",
    nessunaAttivita: "no run recorded",
    conti: (h: SaluteLab) =>
      `${h.running} running · ${h.queued} queued · ${h.failed_24h} failed attempts in the last 24 h`,
    limiti: (h: SaluteLab, g: string) =>
      `A run is stopped after ${durata(h.timeout_s, g)}; with no heartbeat for more than ${durata(h.lease_s, g)} it is considered interrupted.`,
    allarme: (a: AllarmeLab, g: string): string => {
      if (a.code === "over_timeout")
        return `“${a.name}” has been running for ${durata(a.seconds, g)}, beyond the ${durata(a.limit_s, g)} limit.`;
      if (a.code === "stale_heartbeat")
        return `“${a.name}” has shown no sign of life for ${durata(a.seconds, g)} (threshold ${durata(a.limit_s, g)}): it may have stopped.`;
      return `${a.queued} runs queued and none running for ${a.seconds == null ? "ever" : durata(a.seconds, g)}: the container may be down, or the runs are waiting for a prerequisite.`;
    },
    giorno: "d",
    coda: "Queue and runs",
    codaVuota: "Nothing running, queued or failed in the last 24 hours.",
    corsa: "Run",
    statoCorsa: "State",
    avanzamento: "Progress",
    tentativo: "Attempt",
    tempo: "Duration or wait",
    risorse: "Resources",
    impronta: "Fingerprint",
    statiCorsa: {
      in_corso: "running",
      in_coda: "queued",
      fallito: "failed",
      finito: "done",
      annullato: "cancelled",
    } as Record<CorsaLab["state"], string>,
    attesa: (s: string) => `waiting for ${s}`,
    nonNoto: "unknown",
    nonRegistrate: "not recorded",
    maiPartita: "never started",
    oltreTempo: "over time",
    battitoFermo: "heartbeat stopped",
    dopo: (nomi: string[]) => `after: ${nomi.join(", ")}`,
    storiaIssue: (n: number) => `history of #${n}`,
    uscita: (c: number) => `exit code ${c}`,
    errorePieno: "Error",
    planner: "Today's planner",
    modo: {
      propose_only:
        "Propose only: a proposal is queued when a person accepts it (limen lab proposals accept).",
      enqueue:
        "Automatic queueing: valid proposals are queued by themselves, within the daily cap.",
    } as Record<PlannerLab["mode"], string>,
    giornoUtc: (d: string) => `UTC day ${d}`,
    proponente: "Proposer",
    modello: "AI model (and Limen's errors)",
    baseline: "Baseline without AI",
    proposte: "Proposals registered",
    inCoda: "Queued",
    di: (n: number, cap: number) => `${n} of ${cap}`,
    restano: (n: number) => (n === 0 ? "cap reached" : `${n} left`),
    sessioni: "Sessions",
    nessunaSessione: "No planner session today.",
    esiti: {
      ok: "succeeded",
      fallback: "off contract",
      call_error: "call failed",
      skipped: "skipped",
    } as Record<string, string>,
    richieste: (s: {
      requests: number;
      registered: number;
      enqueued: number;
    }) =>
      `${s.requests} requests · ${s.registered} registered · ${s.enqueued} queued`,
    motivo: (m: string): string => {
      const [k, n] = m.split(":");
      if (k === "over_cap") return `${n} over the daily cap`;
      if (k === "duplicates") return `${n} already known (duplicates)`;
      if (k === "rejected") return `${n} rejected by the broker`;
      return m;
    },
    proposteOggi: "Proposals",
    nessunaProposta: "No proposal today.",
    statiProposta: {
      proposta: "open",
      rifiutata: "rejected",
      accettata: "accepted",
    } as Record<string, string>,
    prove: "evidence",
    esperimento: (id: number) => `experiment ${id}`,
    deciso: (chi: string) => `decided by ${chi}`,
  },
);

function Quando({ iso }: { iso: string }): JSX.Element {
  const loc = useLocale();
  return (
    <time dateTime={iso}>
      {new Date(iso).toLocaleString(loc, {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      })}
    </time>
  );
}

function Pausa({ c }: { c: ControlloLab }): JSX.Element {
  const t = useTesti(T);
  return (
    <p className="lab-esito lab-fallito">
      <strong>{t.pausaTitolo}</strong> · {t.inPausa}
      {c.changed_by && (
        <span className="shadow-muted">
          {" "}
          ({t.pausaDa} {c.changed_by})
        </span>
      )}
    </p>
  );
}

function Salute({ h }: { h: SaluteLab }): JSX.Element {
  const t = useTesti(T);
  const classe =
    h.state === "alert" ? "lab-fallito" : h.state === "ok" ? "lab-go" : "";
  return (
    <section aria-labelledby="lab-salute">
      <h3 id="lab-salute">{t.salute}</h3>
      <p role="status">
        <span className={`lab-esito ${classe}`}>{t.stato[h.state]}</span>{" "}
        {h.last_activity_at ? (
          <>
            · {t.ultimaAttivita} <Quando iso={h.last_activity_at} />
          </>
        ) : (
          <span className="shadow-muted">· {t.nessunaAttivita}</span>
        )}
      </p>
      <p className="shadow-muted">{t.conti(h)}</p>
      {h.alerts.length > 0 && (
        <ul className="lab-allarmi" role="alert">
          {h.alerts.map((a, i) => (
            <li key={`${a.code}-${a.run ?? i}`}>{t.allarme(a, t.giorno)}</li>
          ))}
        </ul>
      )}
      <p className="shadow-muted">{t.limiti(h, t.giorno)}</p>
    </section>
  );
}

function Avanzamento({ c }: { c: CorsaLab }): JSX.Element {
  const t = useTesti(T);
  if (c.state !== "in_corso") return <>—</>;
  if (c.progress == null)
    return (
      <span className="shadow-muted">{c.stage ? c.stage : t.nonNoto}</span>
    );
  return (
    <>
      <progress max={1} value={c.progress} aria-label={c.name} />{" "}
      {Math.round(c.progress * 100)} %
      {c.stage && <div className="shadow-muted">{c.stage}</div>}
    </>
  );
}

function RigaCorsa({ c }: { c: CorsaLab }): JSX.Element {
  const t = useTesti(T);
  const res = risorse(c.resources);
  return (
    <tr>
      <td>
        <strong>{c.name}</strong>
        {c.issue != null && (
          <div>
            <a href={hrefIssue(c.issue)}>{t.storiaIssue(c.issue)}</a>
          </div>
        )}
        {c.requires.length > 0 && (
          <div className="shadow-muted">{t.dopo(c.requires)}</div>
        )}
      </td>
      <td>
        <span
          className={
            c.state === "fallito" ? "lab-esito lab-fallito" : undefined
          }
        >
          {t.statiCorsa[c.state]}
        </span>
        {c.over_timeout && (
          <div className="lab-esito lab-fallito">{t.oltreTempo}</div>
        )}
        {c.stale_heartbeat && (
          <div className="lab-esito lab-fallito">{t.battitoFermo}</div>
        )}
      </td>
      <td>
        <Avanzamento c={c} />
      </td>
      <td>{c.attempt > 0 ? c.attempt : t.maiPartita}</td>
      <td>
        {c.state === "in_coda"
          ? t.attesa(durata(c.waiting_s, t.giorno))
          : durata(c.duration_s, t.giorno)}
      </td>
      <td>{res ?? <span className="shadow-muted">{t.nonRegistrate}</span>}</td>
      <td>
        {c.fingerprint ? (
          <a href={hrefImpronta(c.fingerprint)}>
            <code>{c.fingerprint.slice(0, 12)}</code>
          </a>
        ) : (
          "—"
        )}
        {c.error && (
          <details>
            <summary>
              {t.errorePieno}
              {c.exit_code != null && ` · ${t.uscita(c.exit_code)}`}
            </summary>
            <pre className="lab-report">{c.error}</pre>
          </details>
        )}
      </td>
    </tr>
  );
}

function Coda({ corse }: { corse: CorsaLab[] }): JSX.Element {
  const t = useTesti(T);
  return (
    <section aria-labelledby="lab-coda">
      <h3 id="lab-coda">{t.coda}</h3>
      {corse.length === 0 ? (
        <p className="shadow-muted">{t.codaVuota}</p>
      ) : (
        <div className="lab-scorri">
          <table className="shadow-table">
            <caption className="sr-only">{t.coda}</caption>
            <thead>
              <tr>
                <th scope="col">{t.corsa}</th>
                <th scope="col">{t.statoCorsa}</th>
                <th scope="col">{t.avanzamento}</th>
                <th scope="col">{t.tentativo}</th>
                <th scope="col">{t.tempo}</th>
                <th scope="col">{t.risorse}</th>
                <th scope="col">{t.impronta}</th>
              </tr>
            </thead>
            <tbody>
              {corse.map((c) => (
                <RigaCorsa key={c.id} c={c} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function RigaBudget({
  nome,
  b,
}: {
  nome: string;
  b: BudgetProponenteLab;
}): JSX.Element {
  const t = useTesti(T);
  return (
    <tr>
      <th scope="row">{nome}</th>
      <td>
        <progress
          max={Math.max(b.proposed_cap, 1)}
          value={Math.min(b.proposed, b.proposed_cap)}
          aria-label={`${nome}: ${t.proposte}`}
        />{" "}
        {t.di(b.proposed, b.proposed_cap)} · {t.restano(b.proposals_left)}
      </td>
      <td>
        <progress
          max={Math.max(b.enqueued_cap, 1)}
          value={Math.min(b.enqueued, b.enqueued_cap)}
          aria-label={`${nome}: ${t.inCoda}`}
        />{" "}
        {t.di(b.enqueued, b.enqueued_cap)} · {t.restano(b.enqueue_left)}
      </td>
    </tr>
  );
}

function Planner({ p }: { p: PlannerLab }): JSX.Element {
  const t = useTesti(T);
  return (
    <section aria-labelledby="lab-planner">
      <h3 id="lab-planner">
        {t.planner} <span className="shadow-muted">({t.giornoUtc(p.day)})</span>
      </h3>
      <p>{t.modo[p.mode]}</p>
      <div className="lab-scorri">
        <table className="shadow-table">
          <thead>
            <tr>
              <th scope="col">{t.proponente}</th>
              <th scope="col">{t.proposte}</th>
              <th scope="col">{t.inCoda}</th>
            </tr>
          </thead>
          <tbody>
            <RigaBudget nome={t.modello} b={p.budget.model} />
            <RigaBudget nome={t.baseline} b={p.budget.baseline} />
          </tbody>
        </table>
      </div>
      <h4>{t.sessioni}</h4>
      {p.sessions.length === 0 ? (
        <p className="shadow-muted">{t.nessunaSessione}</p>
      ) : (
        <ul className="lab-lista">
          {p.sessions.map((s) => (
            <li key={s.id}>
              <Quando iso={s.recorded_at} /> · {s.hazard} ·{" "}
              {s.proposer === "baseline" ? t.baseline : (s.model ?? t.modello)}{" "}
              ·{" "}
              <strong
                className={
                  s.outcome === "ok" ? undefined : "lab-esito lab-fallito"
                }
              >
                {t.esiti[s.outcome] ?? s.outcome}
              </strong>{" "}
              · {t.richieste(s)}
              {s.reasons.length > 0 && (
                <ul>
                  {s.reasons.map((m, i) => (
                    <li key={i}>{t.motivo(m)}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      <h4>{t.proposteOggi}</h4>
      {p.proposals.length === 0 ? (
        <p className="shadow-muted">{t.nessunaProposta}</p>
      ) : (
        <ul className="lab-programma">
          {p.proposals.map((pr) => (
            <li key={pr.id}>
              <strong>{pr.name}</strong> ·{" "}
              <span
                className={
                  pr.state === "rifiutata"
                    ? "lab-esito lab-fallito"
                    : pr.state === "accettata"
                      ? "lab-esito lab-go"
                      : undefined
                }
              >
                {t.statiProposta[pr.state] ?? pr.state}
              </span>
              {pr.experiment_id != null && (
                <> · {t.esperimento(pr.experiment_id)}</>
              )}
              {pr.decided_by && (
                <span className="shadow-muted">
                  {" "}
                  · {t.deciso(pr.decided_by)}
                </span>
              )}
              {pr.hypothesis && <div>{pr.hypothesis}</div>}
              {pr.evidence.length > 0 && (
                <div className="shadow-muted">
                  {t.prove}: {pr.evidence.join(", ")}
                </div>
              )}
              {pr.reasons.length > 0 && (
                <ul>
                  {pr.reasons.map((m, i) => (
                    <li key={i}>{m}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function LabStato(): JSX.Element {
  const t = useTesti(T);
  const [dati, setDati] = useState<StatoLab | null>(null);
  const [errore, setErrore] = useState(false);

  useEffect(() => {
    let ctl = new AbortController();
    const leggi = (): void => {
      ctl.abort();
      ctl = new AbortController();
      defaultApiClient
        .getStatoLab(ctl.signal)
        .then((r) => {
          setDati(r);
          setErrore(false);
        })
        .catch((err: unknown) => {
          if ((err as Error).name !== "AbortError") setErrore(true);
        });
    };
    leggi();
    const timer = config.demo ? undefined : window.setInterval(leggi, AGGIORNA_STATO_MS);
    return () => {
      window.clearInterval(timer);
      ctl.abort();
    };
  }, []);

  return (
    <>
      <p className="shadow-muted">{t.lede}</p>
      {errore && <p role="alert">{t.errore}</p>}
      {dati == null && !errore && (
        <p className="shadow-muted">{t.caricamento}</p>
      )}
      {dati && (
        <>
          {dati.control?.paused && <Pausa c={dati.control} />}
          <Salute h={dati.health} />
          <Coda corse={dati.runs} />
          <Planner p={dati.planner} />
        </>
      )}
    </>
  );
}
