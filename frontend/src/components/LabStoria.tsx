// La storia del laboratorio (#871, #879): le corse di un'issue o di
// un'impronta, con i tentativi, le risorse e le decisioni GO/NO-GO con la
// nota di chi ha deciso. È `limen lab history` in pagina. In sola lettura: la
// decisione si scrive con `limen lab decide`.

import { useEffect, useState } from "react";
import type { FormEvent, JSX } from "react";

import { durata, risorse } from "./LabStato";
import { defaultApiClient } from "../lib/api-client";
import { testi, useLocale, useTesti } from "../lib/i18n";
import type { EsperimentoStoriaLab, StoriaLab } from "../types";
import { config } from "../lib/env";
import { RigaSoloInstallata } from "./SoloInstallata";

export type ChiaveStoria = { issue: number } | { impronta: string };

/** Pure: la chiave della storia dall'hash (`?issue=712` o `?impronta=ab12cd`). */
export function chiaveStoria(hash: string): ChiaveStoria | null {
  const i = hash.indexOf("?");
  if (i < 0) return null;
  const q = new URLSearchParams(hash.slice(i + 1));
  const issue = q.get("issue");
  if (issue && /^\d+$/.test(issue) && Number(issue) > 0)
    return { issue: Number(issue) };
  const fp = q.get("impronta");
  if (fp && /^[0-9a-f]{6,64}$/i.test(fp)) return { impronta: fp.toLowerCase() };
  return null;
}

/** Pure: la chiave da quello che si scrive nel campo: un numero o un'impronta. */
export function chiaveDaTesto(testo: string): ChiaveStoria | null {
  const s = testo.trim().replace(/^#/, "");
  return chiaveStoria(`?${/^\d+$/.test(s) ? "issue" : "impronta"}=${s}`);
}

function hashDi(k: ChiaveStoria): string {
  return "issue" in k
    ? `#/laboratorio/storia?issue=${k.issue}`
    : `#/laboratorio/storia?impronta=${k.impronta}`;
}

function secondi(da: string | null, a: string | null): number | null {
  if (!da || !a) return null;
  return (Date.parse(a) - Date.parse(da)) / 1000;
}

const T = testi(
  {
    demo: "Questa storia non è nella demo: ci sono solo le issue del programma.",
    lede: "Le corse di un'issue o di un'impronta, dalla più recente: i tentativi con commit, durata e risorse, e la decisione GO/NO-GO con la nota di chi l'ha presa. Un'impronta trova anche la stessa misura su un altro codice o su altri dati.",
    campo: "Issue o impronta",
    aiuto:
      "Un numero di issue (712) o almeno sei cifre esadecimali di un'impronta.",
    cerca: "Mostra",
    nonValida: "Serve un numero di issue o almeno sei cifre esadecimali.",
    scegli:
      "Scegli un'issue o un'impronta, oppure apri la storia da una corsa nello stato.",
    caricamento: "Caricamento della storia…",
    errore: "Impossibile leggere la storia del laboratorio.",
    vuota: "Nessuna corsa registrata per questa chiave.",
    titoloIssue: (n: number) => `Storia dell'issue #${n}`,
    titoloImpronta: (fp: string) => `Storia dell'impronta ${fp}`,
    decisione: "Decisione",
    daDecidere: "da decidere",
    stato: "stato",
    impronta: "impronta",
    identita: "identità",
    tentativi: "Tentativi",
    nessunTentativo: "Mai partita.",
    n: "N.",
    inizio: "Inizio",
    durata: "Durata",
    commit: "Commit",
    uscita: "Uscita",
    risorse: "Risorse",
    nonRegistrate: "non registrate",
    metriche: "Metriche registrate",
    giorno: "g",
  },
  {
    demo: "This history is not part of the demo: only the issues of the programme are.",
    lede: "The runs of an issue or a fingerprint, newest first: attempts with commit, duration and resources, and the GO/NO-GO decision with the note of whoever took it. A fingerprint also finds the same measurement on other code or other data.",
    campo: "Issue or fingerprint",
    aiuto: "An issue number (712) or at least six hex digits of a fingerprint.",
    cerca: "Show",
    nonValida: "An issue number or at least six hex digits are needed.",
    scegli:
      "Choose an issue or a fingerprint, or open the history from a run in the status.",
    caricamento: "Loading the history…",
    errore: "Could not read the laboratory history.",
    vuota: "No run recorded for this key.",
    titoloIssue: (n: number) => `History of issue #${n}`,
    titoloImpronta: (fp: string) => `History of fingerprint ${fp}`,
    decisione: "Decision",
    daDecidere: "pending",
    stato: "state",
    impronta: "fingerprint",
    identita: "identity",
    tentativi: "Attempts",
    nessunTentativo: "Never started.",
    n: "No.",
    inizio: "Start",
    durata: "Duration",
    commit: "Commit",
    uscita: "Exit",
    risorse: "Resources",
    nonRegistrate: "not recorded",
    metriche: "Recorded metrics",
    giorno: "d",
  },
);

function Quando({ iso }: { iso: string | null }): JSX.Element {
  const loc = useLocale();
  if (!iso) return <>—</>;
  return (
    <time dateTime={iso}>
      {new Date(iso).toLocaleString(loc, {
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })}
    </time>
  );
}

function Decisione({ e }: { e: EsperimentoStoriaLab }): JSX.Element {
  const t = useTesti(T);
  if (!e.decision) return <span className="shadow-muted">{t.daDecidere}</span>;
  return (
    <>
      <span className={`lab-esito lab-${e.decision.toLowerCase()}`}>
        {e.decision}
      </span>
      {e.decided_at && (
        <>
          {" "}
          · <Quando iso={e.decided_at} />
        </>
      )}
      {e.decision_note && <div>{e.decision_note}</div>}
    </>
  );
}

function Voce({ e }: { e: EsperimentoStoriaLab }): JSX.Element {
  const t = useTesti(T);
  return (
    <li>
      <h4>
        {e.name} <span className="shadow-muted">({e.id})</span>
      </h4>
      {e.description && <p className="shadow-muted">{e.description}</p>}
      <p>
        {t.decisione}: <Decisione e={e} />
      </p>
      <p className="shadow-muted">
        {t.stato} {e.state} · <code>limen {e.command}</code>
        {e.fingerprint && (
          <>
            {" "}
            · {t.impronta} <code>{e.fingerprint.slice(0, 12)}</code>
          </>
        )}
        {e.identity && (
          <>
            {" "}
            · {t.identita} <code>{e.identity.slice(0, 12)}</code>
          </>
        )}
      </p>
      {e.attempts.length === 0 ? (
        <p className="shadow-muted">{t.nessunTentativo}</p>
      ) : (
        <div className="lab-scorri">
          <table className="shadow-table">
            <caption className="sr-only">
              {t.tentativi} · {e.name}
            </caption>
            <thead>
              <tr>
                <th scope="col">{t.n}</th>
                <th scope="col">{t.stato}</th>
                <th scope="col">{t.inizio}</th>
                <th scope="col">{t.durata}</th>
                <th scope="col">{t.commit}</th>
                <th scope="col">{t.uscita}</th>
                <th scope="col">{t.risorse}</th>
                <th scope="col">{t.impronta}</th>
              </tr>
            </thead>
            <tbody>
              {e.attempts.map((a) => (
                <tr key={a.attempt}>
                  <td>{a.attempt}</td>
                  <td>
                    <span
                      className={
                        a.state === "fallito"
                          ? "lab-esito lab-fallito"
                          : undefined
                      }
                    >
                      {a.state}
                    </span>
                    {a.error && <div className="shadow-muted">{a.error}</div>}
                  </td>
                  <td>
                    <Quando iso={a.started_at} />
                  </td>
                  <td>
                    {durata(secondi(a.started_at, a.finished_at), t.giorno)}
                  </td>
                  <td>
                    {a.commit ? <code>{a.commit.slice(0, 7)}</code> : "—"}
                  </td>
                  <td>{a.exit_code ?? "—"}</td>
                  <td>
                    {risorse(a.resources) ?? (
                      <span className="shadow-muted">{t.nonRegistrate}</span>
                    )}
                  </td>
                  <td>
                    {a.fingerprint ? (
                      <code>{a.fingerprint.slice(0, 12)}</code>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!config.demo && e.metrics && (
        <details>
          <summary>{t.metriche}</summary>
          <pre className="lab-json">{JSON.stringify(e.metrics, null, 2)}</pre>
        </details>
      )}
    </li>
  );
}

/** La demo ha solo le storie delle issue del programma: `null` = non c'è, e
 *  la richiesta non parte. */
async function storiaDellaDemo(
  k: ChiaveStoria,
  signal: AbortSignal,
): Promise<StoriaLab | null> {
  if (!("issue" in k)) return null;
  const programma = await defaultApiClient.getProgrammaLab(signal);
  return programma.issue.some((i) => i.numero === k.issue)
    ? defaultApiClient.getStoriaLab(k, signal)
    : null;
}

export default function LabStoria({ hash }: { hash: string }): JSX.Element {
  const t = useTesti(T);
  const chiave = chiaveStoria(hash);
  const chiaveTesto = chiave
    ? "issue" in chiave
      ? String(chiave.issue)
      : chiave.impronta
    : "";
  const [testo, setTesto] = useState(chiaveTesto);
  const [nonValida, setNonValida] = useState(false);
  const [dati, setDati] = useState<StoriaLab | null>(null);
  const [errore, setErrore] = useState(false);
  const [fuoriDemo, setFuoriDemo] = useState(false);

  useEffect(() => {
    setTesto(chiaveTesto);
    setDati(null);
    setErrore(false);
    setFuoriDemo(false);
    const k = chiaveDaTesto(chiaveTesto);
    if (!k) return;
    const ctl = new AbortController();
    const lettura = config.demo
      ? storiaDellaDemo(k, ctl.signal)
      : defaultApiClient.getStoriaLab(k, ctl.signal);
    lettura
      .then((r) => (r ? setDati(r) : setFuoriDemo(true)))
      .catch((err: unknown) => {
        if ((err as Error).name !== "AbortError") setErrore(true);
      });
    return () => ctl.abort();
  }, [chiaveTesto]);

  const invia = (ev: FormEvent): void => {
    ev.preventDefault();
    const k = chiaveDaTesto(testo);
    setNonValida(k == null);
    if (k) window.location.hash = hashDi(k);
  };

  return (
    <>
      <p className="shadow-muted">{t.lede}</p>
      <form onSubmit={invia} className="lab-cerca">
        <label htmlFor="lab-storia-chiave">{t.campo}</label>{" "}
        <input
          id="lab-storia-chiave"
          value={testo}
          onChange={(ev) => setTesto(ev.target.value)}
          aria-describedby="lab-storia-aiuto"
          aria-invalid={nonValida || undefined}
          spellCheck={false}
        />{" "}
        <button type="submit">{t.cerca}</button>
        <div id="lab-storia-aiuto" className="shadow-muted">
          {nonValida ? <span role="alert">{t.nonValida}</span> : t.aiuto}
        </div>
      </form>
      {!chiave && <p className="shadow-muted">{t.scegli}</p>}
      {chiave && (
        <section aria-labelledby="lab-storia-titolo">
          <h3 id="lab-storia-titolo">
            {"issue" in chiave
              ? t.titoloIssue(chiave.issue)
              : t.titoloImpronta(chiave.impronta)}
          </h3>
          {errore && <p role="alert">{t.errore}</p>}
          {fuoriDemo && <RigaSoloInstallata testo={t.demo} />}
          {dati == null && !errore && !fuoriDemo && (
            <p className="shadow-muted">{t.caricamento}</p>
          )}
          {dati && dati.esperimenti.length === 0 && (
            <p className="shadow-muted">{t.vuota}</p>
          )}
          {dati && dati.esperimenti.length > 0 && (
            <ol className="lab-storia">
              {dati.esperimenti.map((e) => (
                <Voce key={e.id} e={e} />
              ))}
            </ol>
          )}
        </section>
      )}
    </>
  );
}
