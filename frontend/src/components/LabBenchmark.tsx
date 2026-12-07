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
    gate: (esito: string, motivi: string[]): string =>
      `gate ${esito}${motivi.length ? ` (${motivi.join(", ")})` : ""}`,
    nonRegredisce: "non peggiora il champion",
    regredisce: "peggiora il champion",
    autotuning: "Auto-tuning",
    autotuningLede:
      "Una ricerca del laboratorio propone una versione di parametri con il gate del benchmark sui giorni di prova. La policy la tiene in attesa finché la prova prospettica in ombra sul periodo sigillato non ha abbastanza episodi, e al più una modifica a settimana per pericolo. Una versione attiva la legge solo l'ombra: le allerte pubbliche non cambiano. Il rollback rimette la versione precedente.",
    nessunaApplicazione: "Nessun parametro è stato cambiato dal laboratorio.",
    interruttore: (on: boolean): string =>
      on
        ? "Attivazione automatica: accesa (LAB__APPLY)"
        : "Attivazione automatica: spenta (LAB__APPLY), le decisioni sono in prova",
    versione: "Versione",
    pericolo: "Pericolo",
    parametri: "Parametri",
    stato: "Stato",
    decisioni: "Decisioni",
    inProva: "in prova",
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
    gate: (esito: string, motivi: string[]): string =>
      `gate ${esito}${motivi.length ? ` (${motivi.join(", ")})` : ""}`,
    nonRegredisce: "no worse than the champion",
    regredisce: "worse than the champion",
    autotuning: "Auto-tuning",
    autotuningLede:
      "A laboratory search proposes a parameter version together with the benchmark gate on the test days. The policy holds it until the prospective shadow test on the sealed period has enough episodes, and allows at most one change a week per hazard. An active version is read by the shadow only: public alerts do not change. A rollback restores the previous version.",
    nessunaApplicazione: "No parameter has been changed by the laboratory.",
    interruttore: (on: boolean): string =>
      on
        ? "Automatic activation: on (LAB__APPLY)"
        : "Automatic activation: off (LAB__APPLY), decisions are dry runs",
    versione: "Version",
    pericolo: "Hazard",
    parametri: "Parameters",
    stato: "Status",
    decisioni: "Decisions",
    inProva: "dry run",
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
  const { motori, confronti, gate } = b.metriche;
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
                    {gate?.[nome] && (
                      <>
                        {" · "}
                        {t.gate(gate[nome].outcome, gate[nome].reasons)}
                      </>
                    )}
                    {conf && conf.non_regredisce != null && (
                      <>
                        {" · "}
                        {conf.non_regredisce ? t.nonRegredisce : t.regredisce}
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
                    {ok == null ? "—" : ok ? t.raggiunto : t.nonRaggiunto}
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
        {app && app.apply !== undefined && (
          <p className="shadow-muted">{t.interruttore(app.apply)}</p>
        )}
        {app && app.applicazioni.length > 0 && (
          <table className="shadow-table">
            <thead>
              <tr>
                <th>{t.versione}</th>
                <th>{t.pericolo}</th>
                <th>{t.parametri}</th>
                <th>{t.stato}</th>
                <th>gate</th>
              </tr>
            </thead>
            <tbody>
              {app.applicazioni.map((v) => (
                <tr key={v.id}>
                  <td>{v.id}</td>
                  <td>{v.hazard}</td>
                  <td>
                    <code>{JSON.stringify(v.params)}</code>
                  </td>
                  <td>{v.status}</td>
                  <td>{v.gate?.outcome ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {app?.audit && app.audit.length > 0 && (
          <details>
            <summary>{t.decisioni}</summary>
            <ul className="lab-lista">
              {app.audit.map((d) => (
                <li key={d.id}>
                  {d.at.slice(0, 16).replace("T", " ")} · {d.hazard} ·{" "}
                  <strong>{d.action}</strong>
                  {d.dry_run && <> ({t.inProva})</>}
                  {d.reasons.length > 0 && <> · {d.reasons.join(", ")}</>} ·{" "}
                  {d.actor}
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      {cal && (
        <section>
          <h3>{t.calibrazioni}</h3>
          <p className="shadow-muted">{t.calibrazioniLede}</p>
          <ul className="lab-lista">
            {Object.entries(cal).map(([pericolo, c]) => (
              <li key={pericolo}>
                <strong>{pericolo}</strong> · {c.model_version ?? "—"} ·{" "}
                {t.impronta} <code>{c.sha256_yaml.slice(0, 12)}</code>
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
