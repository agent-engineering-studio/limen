// Il laboratorio (#834): il programma delle issue che misurano quanto Limen
// prevede, e gli esperimenti che le misurano, mentre girano e quando hanno
// finito. In sola lettura, come tutta la mappa: la coda e le decisioni sono
// comandi (`limen lab`), non pulsanti. I numeri sono quelli del report di ogni
// corsa, letti dal suo `.metriche.json`, mai ricalcolati qui.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import LabBenchmark from "./LabBenchmark";
import { defaultApiClient } from "../lib/api-client";
import { testi, useLocale, useTesti } from "../lib/i18n";
import type {
    Esperimento,
    IssueProgramma,
    MetrichePerComune,
    ProgrammaLab,
} from "../types";

const ISSUE_URL = "https://github.com/agent-engineering-studio/limen/issues/";

/** Ogni quanto si rileggono gli esperimenti: un backtest avanza di un giorno in pochi secondi. */
export const AGGIORNA_MS = 30_000;

const pct = (x: number, cifre = 1): string => `${(x * 100).toFixed(cifre)} %`;

/** Pure: quanto è avanti una corsa, fra 0 e 1, se lo sa. */
export function quotaFatta(e: Esperimento): number | null {
    const a = e.avanzamento;
    if (!a?.ore_totali || a.ore_fatte == null) return null;
    return Math.min(1, a.ore_fatte / a.ore_totali);
}

/** Pure: la regione di una corsa, qualunque sia il comando (`LIMEN_…_AOI`). */
export function regione(e: Esperimento): string | null {
    if (e.metriche?.aoi) return e.metriche.aoi;
    const chiave = Object.keys(e.parametri).find((k) => k.endsWith("_AOI"));
    return chiave ? (e.parametri[chiave] ?? null) : null;
}

/** Pure: quante corse di un'issue sono in ciascuno stato; una corsa mai partita è «da mettere in coda». */
export function statoIssue(
    issue: IssueProgramma,
    esperimenti: Esperimento[],
): Record<"finito" | "in_corso" | "in_coda" | "fallito" | "assente", number> {
    const conta = {
        finito: 0,
        in_corso: 0,
        in_coda: 0,
        fallito: 0,
        assente: 0,
    };
    for (const corsa of issue.corse) {
        const e = esperimenti.find((x) => x.nome === corsa.nome);
        if (!e) conta.assente += 1;
        else if (e.stato === "annullato") conta.fallito += 1;
        else conta[e.stato] += 1;
    }
    return conta;
}

/** Pure: la quota dei comuni colti con il carico fissato, o null senza eventi. */
export function coltiACarico(
    c: MetrichePerComune | null | undefined,
): number | null {
    if (!c || c.eventi === 0) return null;
    return c.colti_carico / c.eventi;
}

/** Pure: l'obiettivo dell'epica raggiunto? Mai vero senza eventi né sopra il carico. */
export function obiettivoRaggiunto(
    c: MetrichePerComune | null | undefined,
): boolean {
    const colti = coltiACarico(c);
    return (
        c != null &&
        colti != null &&
        colti >= c.obiettivo &&
        c.carico_effettivo <= c.carico_massimo + 1e-9
    );
}

const T = testi(
    {
        pagina: "Laboratorio",
        eyebrow: "Laboratorio · sperimentale",
        titolo: "Esperimenti sul motore",
        lede: (
            <>
                Il laboratorio è un servizio a sé (il container{" "}
                <code>limen-lab</code>) che, una misura alla volta, rigioca
                periodi passati e confronta le previsioni con gli eventi veri,
                per ognuna delle issue che cercano di alzare la quota prevista.
                Per le frane usa il metro dell&apos;epica #345: quanti comuni
                colpiti erano già in allerta entro 72 ore, e quanti
                comuni-giorno in allerta è costato. Il 90 % con il 10 % è un{" "}
                <strong>obiettivo di ricerca</strong>, non una prestazione
                raggiunta. Nessun esperimento cambia la mappa: decide una
                persona.
            </>
        ),
        schedaEsperimenti: "Esperimenti",
        schedaBenchmark: "Benchmark e auto-tuning",
        caricamento: "Caricamento degli esperimenti…",
        errore: "Impossibile leggere gli esperimenti.",
        vuoto: "Nessun esperimento in coda né eseguito.",
        programma: "Programma per issue",
        programmaLede:
            "Le issue che misurano quanto Limen prevede. Il laboratorio mette in coda da solo le loro corse; quelle bloccate dicono che cosa manca.",
        bloccata: "bloccata",
        contaStati: (c: Record<string, number>) =>
            [
                c.finito && `${c.finito} finite`,
                c.in_corso && `${c.in_corso} in corso`,
                c.in_coda && `${c.in_coda} in coda`,
                c.fallito && `${c.fallito} fallite o annullate`,
                c.assente && `${c.assente} da mettere in coda`,
            ]
                .filter(Boolean)
                .join(" · "),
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
        comuni: "Comuni colpiti",
        colti: "Colti ≥ Moderato",
        carico: "Comuni-giorno in allerta",
        coltiCarico: (c: number) =>
            `Colti con il ${Math.round(c * 100)} % di carico`,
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
                Le righe si aggiornano da sole ogni 30 secondi. Il programma è{" "}
                <code>config/lab_programma.yaml</code>; una misura in più si
                mette in coda con <code>limen lab aggiungi</code> e si decide
                con <code>limen lab decidi</code>.
            </>
        ),
    },
    {
        pagina: "Laboratory",
        eyebrow: "Laboratory · experimental",
        titolo: "Experiments on the engine",
        lede: (
            <>
                The laboratory is a service of its own (the{" "}
                <code>limen-lab</code> container) that, one measurement at a
                time, replays past periods and compares the forecasts with real
                events, for each issue trying to raise the share forecast. For
                landslides it uses epic #345&apos;s yardstick: how many hit
                municipalities were already on alert within 72 hours, and how
                many municipality-days on alert it cost. 90 % at 10 % is a{" "}
                <strong>research goal</strong>, not an achieved performance. No
                experiment changes the map: a person decides.
            </>
        ),
        schedaEsperimenti: "Experiments",
        schedaBenchmark: "Benchmarks and auto-tuning",
        caricamento: "Loading experiments…",
        errore: "Could not read the experiments.",
        vuoto: "No experiment queued or run.",
        programma: "Programme by issue",
        programmaLede:
            "The issues that measure how much Limen forecasts. The laboratory queues their runs by itself; blocked ones say what is missing.",
        bloccata: "blocked",
        contaStati: (c: Record<string, number>) =>
            [
                c.finito && `${c.finito} done`,
                c.in_corso && `${c.in_corso} running`,
                c.in_coda && `${c.in_coda} queued`,
                c.fallito && `${c.fallito} failed or cancelled`,
                c.assente && `${c.assente} not yet queued`,
            ]
                .filter(Boolean)
                .join(" · "),
        inCorso: "Running",
        inCoda: "Queued",
        risultati: "Results",
        fase: (f: string) => `stage: ${f}`,
        ore: (fatte: number, tot: number) =>
            `${fatte} of ${tot} hours replayed`,
        aggiornato: "updated ",
        iniziato: "started ",
        nome: "Experiment",
        regione: "Region",
        periodo: "Period",
        comuni: "Municipalities hit",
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
                Rows refresh by themselves every 30 seconds. The programme is{" "}
                <code>config/lab_programma.yaml</code>; one more measurement is
                queued with <code>limen lab aggiungi</code> and decided with{" "}
                <code>limen lab decidi</code>.
            </>
        ),
    },
);

function Quando({ iso }: { iso: string }): JSX.Element {
    const loc = useLocale();
    const d = new Date(iso);
    return (
        <time dateTime={iso}>
            {d.toLocaleString(loc, {
                day: "numeric",
                month: "short",
                hour: "2-digit",
                minute: "2-digit",
            })}
        </time>
    );
}

function periodo(e: Esperimento): string {
    const m = e.metriche;
    const voce = (fine: string): string =>
        Object.entries(e.parametri).find(([k]) => k.endsWith(fine))?.[1] ?? "";
    const inizio = m?.inizio ?? voce("_START");
    const fine = m?.fine ?? voce("_END");
    return inizio || fine
        ? `${inizio.slice(0, 10)} → ${fine.slice(0, 10)}`
        : "—";
}

function InCorso({ e }: { e: Esperimento }): JSX.Element {
    const t = useTesti(T);
    const quota = quotaFatta(e);
    const a = e.avanzamento;
    return (
        <li className="lab-corsa">
            <strong>{e.nome}</strong>
            {regione(e) && <> · {regione(e)}</>}
            {e.descrizione && <p className="shadow-muted">{e.descrizione}</p>}
            {quota != null ? (
                <>
                    <progress max={1} value={quota} aria-label={e.nome} />{" "}
                    <span>
                        {Math.round(quota * 100)} % ·{" "}
                        {t.ore(a?.ore_fatte ?? 0, a?.ore_totali ?? 0)}
                    </span>
                </>
            ) : (
                a?.fase && (
                    <span className="shadow-muted">{t.fase(a.fase)}</span>
                )
            )}
            <p className="shadow-muted">
                {e.iniziato_at && (
                    <>
                        {t.iniziato}
                        <Quando iso={e.iniziato_at} />
                    </>
                )}
                {a?.aggiornato && (
                    <>
                        {" "}
                        · {t.aggiornato}
                        <Quando iso={a.aggiornato} />
                    </>
                )}
            </p>
        </li>
    );
}

function Esito({ e }: { e: Esperimento }): JSX.Element {
    const t = useTesti(T);
    if (e.stato === "fallito")
        return <span className="lab-esito lab-fallito">{t.fallito}</span>;
    if (e.stato === "annullato")
        return <span className="shadow-muted">{t.annullato}</span>;
    if (e.decisione) {
        return (
            <span className={`lab-esito lab-${e.decisione.toLowerCase()}`}>
                {e.decisione}
            </span>
        );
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
                    {e.descrizione && (
                        <div className="shadow-muted">{e.descrizione}</div>
                    )}
                </td>
                <td>{regione(e) ?? "—"}</td>
                <td>{periodo(e)}</td>
                <td>{c ? c.eventi : "—"}</td>
                <td>
                    {c && c.eventi
                        ? `${pct(c.colti_classe / c.eventi, 0)} (${c.colti_classe})`
                        : "—"}
                </td>
                <td>{c ? pct(c.carico_classe) : "—"}</td>
                <td>
                    {colti == null ? (
                        c ? (
                            <span className="shadow-muted">
                                {t.nonMisurato}
                            </span>
                        ) : (
                            "—"
                        )
                    ) : (
                        <>
                            {pct(colti, 0)} ({c?.colti_carico}) ·{" "}
                            {pct(c?.carico_effettivo ?? 0)}
                            {obiettivoRaggiunto(c) && (
                                <span className="lab-esito lab-go">
                                    {" "}
                                    {t.obiettivo}
                                </span>
                            )}
                        </>
                    )}
                </td>
                <td>
                    <Esito e={e} />
                    {e.decisione_nota && (
                        <div className="shadow-muted">{e.decisione_nota}</div>
                    )}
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
        <details
            onToggle={(ev) => setAperto((ev.target as HTMLDetailsElement).open)}
        >
            <summary>{t.dettagli}</summary>
            <p className="shadow-muted">
                {t.parametri}: <code>limen {e.comando}</code>{" "}
                {[
                    ...Object.entries(e.parametri).map(
                        ([k, v]) => `${k.replace("LIMEN_", "")}=${v}`,
                    ),
                    ...e.argomenti,
                ].join(" · ")}
                {e.provenienza?.commit && (
                    <>
                        {" "}
                        · {t.commit}{" "}
                        <code>{e.provenienza.commit.slice(0, 7)}</code>
                    </>
                )}
            </p>
            {e.errore && <pre className="lab-report">{e.errore}</pre>}
            {report && <pre className="lab-report">{report}</pre>}
        </details>
    );
}

function Programma({
    programma,
    esperimenti,
}: {
    programma: ProgrammaLab;
    esperimenti: Esperimento[];
}): JSX.Element {
    const t = useTesti(T);
    return (
        <section>
            <h3>{t.programma}</h3>
            <p className="shadow-muted">{t.programmaLede}</p>
            <ul className="lab-programma">
                {programma.issue.map((i) => (
                    <li
                        key={i.numero}
                        className={i.bloccata ? "lab-bloccata" : undefined}
                    >
                        <a
                            href={`${ISSUE_URL}${i.numero}`}
                            target="_blank"
                            rel="noreferrer"
                        >
                            #{i.numero}
                        </a>{" "}
                        {i.titolo}
                        <div className="shadow-muted">
                            {i.bloccata ? (
                                <>
                                    <strong>{t.bloccata}</strong>: {i.bloccata}
                                </>
                            ) : (
                                t.contaStati(statoIssue(i, esperimenti))
                            )}
                        </div>
                    </li>
                ))}
            </ul>
        </section>
    );
}

/** Pure: la scheda del laboratorio dall'hash. */
export function scheda(hash: string): "esperimenti" | "benchmark" {
    return hash.startsWith("#/laboratorio/benchmark")
        ? "benchmark"
        : "esperimenti";
}

export default function LaboratorioPage(): JSX.Element {
    const t = useTesti(T);
    const [hash, setHash] = useState(() => window.location.hash);
    useEffect(() => {
        const cambia = (): void => setHash(window.location.hash);
        window.addEventListener("hashchange", cambia);
        return () => window.removeEventListener("hashchange", cambia);
    }, []);
    const attiva = scheda(hash);
    const [dati, setDati] = useState<Esperimento[] | null>(null);
    const [errore, setErrore] = useState(false);
    const [programma, setProgramma] = useState<ProgrammaLab | null>(null);

    useEffect(() => {
        const ctl = new AbortController();
        defaultApiClient
            .getProgrammaLab(ctl.signal)
            .then(setProgramma)
            .catch(() => setProgramma(null));
        return () => ctl.abort();
    }, []);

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
    const finiti =
        dati?.filter((e) => !["in_corso", "in_coda"].includes(e.stato)) ?? [];

    return (
        <div className="explainer sci" aria-label={t.pagina}>
            <header>
                <p className="exp-eyebrow">{t.eyebrow}</p>
                <h2>{t.titolo}</h2>
                <p className="exp-lede">{t.lede}</p>
                <nav className="lab-schede">
                    <a
                        href="#/laboratorio"
                        aria-current={
                            attiva === "esperimenti" ? "page" : undefined
                        }
                    >
                        {t.schedaEsperimenti}
                    </a>
                    {" · "}
                    <a
                        href="#/laboratorio/benchmark"
                        aria-current={
                            attiva === "benchmark" ? "page" : undefined
                        }
                    >
                        {t.schedaBenchmark}
                    </a>
                </nav>
            </header>
            {attiva === "benchmark" ? (
                <LabBenchmark />
            ) : (
                <>
                    {errore && <p role="alert">{t.errore}</p>}
                    {dati == null && !errore && (
                        <p className="shadow-muted">{t.caricamento}</p>
                    )}
                    {dati != null && dati.length === 0 && (
                        <p className="shadow-muted">{t.vuoto}</p>
                    )}
                    {programma && dati && (
                        <Programma programma={programma} esperimenti={dati} />
                    )}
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
                                        <strong>{e.nome}</strong>
                                        {regione(e) && <> · {regione(e)}</>}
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
                                                    ? t.coltiCarico(
                                                          finiti[0].metriche
                                                              .per_comune
                                                              .carico_massimo,
                                                      )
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
                </>
            )}
        </div>
    );
}
