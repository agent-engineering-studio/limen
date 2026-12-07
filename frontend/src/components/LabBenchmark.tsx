// Benchmark e auto-tuning del laboratorio (#826, #866): i confronti
// champion–challenger con il protocollo fissato prima di misurare, i numeri
// regolabili in vigore per pericolo e il registro dei cambi applicati dal
// laboratorio. In sola lettura; i numeri vengono dai `.metriche.json` dei
// benchmark, mai ricalcolati qui. Un valore assente è «non misurato», mai zero.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { testi, useTesti } from "../lib/i18n";
import type {
    ApplicazioniLab,
    BenchmarkLab,
    CalibrazionePericolo,
    IntervalloLab,
    LetturaMotore,
} from "../types";

/** L'obiettivo dell'epica #345, letto sulla recall con anticipo dimostrato. */
export const OBIETTIVO = 0.9;

const pct = (x: number | null | undefined): string =>
    x == null ? "—" : `${(x * 100).toFixed(1)} %`;

/** Pure: «74,0 % [61,2 – 85,0]» o il trattino se non misurato. */
export function intervallo(i: IntervalloLab | undefined): string {
    if (!i || i.stima == null) return "—";
    if (i.basso == null || i.alto == null) return pct(i.stima);
    return `${pct(i.stima)} [${pct(i.basso)} – ${pct(i.alto)}]`;
}

/** Pure: la recall dell'obiettivo (con anticipo dimostrato) di un motore, se c'è. */
export function recallCerta(m: LetturaMotore): IntervalloLab | undefined {
    return m.recall_certa_a_carico ?? undefined;
}

/** Pure: true/false se si può dire, null se la recall non è misurata. */
export function obiettivoRaggiunto(m: LetturaMotore): boolean | null {
    const r = recallCerta(m)?.stima;
    return r == null ? null : r >= OBIETTIVO;
}

const T = testi(
    {
        titolo: "Benchmark e auto-tuning",
        lede: "Il laboratorio confronta il motore in produzione (champion) con gli sfidanti su periodi passati: soglia scelta sui soli giorni di calibrazione, misura sui giorni di prova, intervalli bootstrap per episodio. L'obiettivo si legge sulla recall con anticipo dimostrato (allerta almeno un giorno prima); quella con il giorno stesso è il limite alto.",
        caricamento: "Caricamento dei benchmark…",
        errore: "Impossibile leggere i benchmark del laboratorio.",
        nessunBenchmark: "Nessun benchmark ancora eseguito.",
        nonMisurato: (stato: string) => `${stato}: non ancora misurato`,
        motore: "Motore",
        soglia: "Soglia calibrata",
        recallCerta: "Recall con anticipo dimostrato",
        recallD: "Con il giorno D",
        carico: "Comuni-giorno in allerta",
        falsi: "Falsi allarmi",
        prAuc: "PR-AUC",
        obiettivo: "Obiettivo 90 %",
        raggiunto: "raggiunto",
        nonRaggiunto: "non raggiunto",
        nonRegredisce: "non peggiora il champion",
        regredisce: "peggiora il champion",
        autotuning: "Auto-tuning",
        autotuningLede:
            "I parametri che battono quelli in vigore sull'holdout sigillato, con il protocollo del benchmark, vengono applicati dal laboratorio e registrati qui con il valore prima e dopo; se la misura successiva peggiora, si torna indietro da soli.",
        nessunaApplicazione:
            "Nessun parametro è stato cambiato dal laboratorio.",
        calibrazioni: "Parametri in vigore",
        calibrazioniLede:
            "I numeri regolabili di ogni pericolo, dallo YAML in produzione. L'impronta dice se due misure hanno visto gli stessi.",
        impronta: "impronta",
        mostra: "Vedi i parametri",
    },
    {
        titolo: "Benchmarks and auto-tuning",
        lede: "The laboratory compares the production engine (champion) with challengers over past periods: threshold chosen on calibration days only, measured on test days, bootstrap intervals by episode. The target is read on recall with demonstrated lead (alert at least one day before); same-day recall is the upper bound.",
        caricamento: "Loading benchmarks…",
        errore: "Could not read the laboratory benchmarks.",
        nessunBenchmark: "No benchmark run yet.",
        nonMisurato: (stato: string) => `${stato}: not measured yet`,
        motore: "Engine",
        soglia: "Calibrated threshold",
        recallCerta: "Recall with demonstrated lead",
        recallD: "Including day D",
        carico: "Municipality-days on alert",
        falsi: "False alarms",
        prAuc: "PR-AUC",
        obiettivo: "90 % target",
        raggiunto: "met",
        nonRaggiunto: "not met",
        nonRegredisce: "no worse than the champion",
        regredisce: "worse than the champion",
        autotuning: "Auto-tuning",
        autotuningLede:
            "Parameters that beat the ones in force on the sealed holdout, under the benchmark protocol, are applied by the laboratory and logged here with the value before and after; if the next measurement is worse, they roll back on their own.",
        nessunaApplicazione: "No parameter has been changed by the laboratory.",
        calibrazioni: "Parameters in force",
        calibrazioniLede:
            "The tunable numbers of each hazard, from the production YAML. The fingerprint says whether two measurements saw the same ones.",
        impronta: "fingerprint",
        mostra: "Show the parameters",
    },
);

function Benchmark({ b }: { b: BenchmarkLab }): JSX.Element {
    const t = useTesti(T);
    if (!b.metriche) {
        return (
            <section>
                <h4>{b.nome}</h4>
                <p className="shadow-muted">{t.nonMisurato(b.stato)}</p>
            </section>
        );
    }
    const { motori, confronti } = b.metriche;
    return (
        <section>
            <h4>{b.nome}</h4>
            <div className="lab-scorri">
                <table className="shadow-table">
                    <thead>
                        <tr>
                            <th>{t.motore}</th>
                            <th>{t.soglia}</th>
                            <th>{t.recallCerta}</th>
                            <th>{t.recallD}</th>
                            <th>{t.carico}</th>
                            <th>{t.falsi}</th>
                            <th>{t.prAuc}</th>
                            <th>{t.obiettivo}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {Object.entries(motori).map(([nome, m]) => {
                            const ok = obiettivoRaggiunto(m);
                            const conf = confronti[nome];
                            return (
                                <tr key={nome}>
                                    <td>
                                        {nome}
                                        {conf &&
                                            conf.non_regredisce != null && (
                                                <>
                                                    {" · "}
                                                    {conf.non_regredisce
                                                        ? t.nonRegredisce
                                                        : t.regredisce}
                                                </>
                                            )}
                                    </td>
                                    <td>
                                        {m.soglia_calibrata == null
                                            ? "—"
                                            : m.soglia_calibrata.toFixed(4)}
                                    </td>
                                    <td>{intervallo(recallCerta(m))}</td>
                                    <td>{intervallo(m.recall_a_carico)}</td>
                                    <td>{pct(m.a_carico?.carico)}</td>
                                    <td>{pct(m.a_carico?.far)}</td>
                                    <td>
                                        {m.a_carico?.pr_auc == null
                                            ? "—"
                                            : m.a_carico.pr_auc.toFixed(3)}
                                    </td>
                                    <td>
                                        {ok == null
                                            ? "—"
                                            : ok
                                              ? t.raggiunto
                                              : t.nonRaggiunto}
                                    </td>
                                </tr>
                            );
                        })}
                    </tbody>
                </table>
            </div>
        </section>
    );
}

export default function LabBenchmark(): JSX.Element {
    const t = useTesti(T);
    const [bench, setBench] = useState<BenchmarkLab[] | null>(null);
    const [cal, setCal] = useState<Record<string, CalibrazionePericolo> | null>(
        null,
    );
    const [app, setApp] = useState<ApplicazioniLab | null>(null);
    const [errore, setErrore] = useState(false);

    useEffect(() => {
        const ctl = new AbortController();
        defaultApiClient
            .getBenchmarkLab(ctl.signal)
            .then((r) => setBench(r.benchmark))
            .catch((err: unknown) => {
                if ((err as Error).name !== "AbortError") setErrore(true);
            });
        defaultApiClient
            .getCalibrazioniLab(ctl.signal)
            .then(setCal)
            .catch(() => setCal(null));
        defaultApiClient
            .getApplicazioniLab(ctl.signal)
            .then(setApp)
            .catch(() => setApp(null));
        return () => ctl.abort();
    }, []);

    return (
        <div aria-label={t.titolo}>
            <h3>{t.titolo}</h3>
            <p className="exp-lede">{t.lede}</p>
            {errore && <p role="alert">{t.errore}</p>}
            {bench == null && !errore && (
                <p className="shadow-muted">{t.caricamento}</p>
            )}
            {bench != null && bench.length === 0 && (
                <p className="shadow-muted">{t.nessunBenchmark}</p>
            )}
            {bench?.map((b) => (
                <Benchmark key={b.id} b={b} />
            ))}

            <section>
                <h3>{t.autotuning}</h3>
                <p className="shadow-muted">{t.autotuningLede}</p>
                {app && app.applicazioni.length === 0 && (
                    <p>
                        {t.nessunaApplicazione}
                        {app.nota && <> ({app.nota})</>}
                    </p>
                )}
                {app && app.applicazioni.length > 0 && (
                    <pre className="lab-json">
                        {JSON.stringify(app.applicazioni, null, 2)}
                    </pre>
                )}
            </section>

            {cal && (
                <section>
                    <h3>{t.calibrazioni}</h3>
                    <p className="shadow-muted">{t.calibrazioniLede}</p>
                    <ul className="lab-lista">
                        {Object.entries(cal).map(([pericolo, c]) => (
                            <li key={pericolo}>
                                <strong>{pericolo}</strong> ·{" "}
                                {c.model_version ?? "—"} · {t.impronta}{" "}
                                <code>{c.sha256_yaml.slice(0, 12)}</code>
                                <details>
                                    <summary>{t.mostra}</summary>
                                    <pre className="lab-json">
                                        {JSON.stringify(c.parametri, null, 2)}
                                    </pre>
                                </details>
                            </li>
                        ))}
                    </ul>
                </section>
            )}
        </div>
    );
}
