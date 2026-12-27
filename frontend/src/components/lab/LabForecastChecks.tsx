// «Controlli sulle previsioni» della dashboard del laboratorio (#1048): le
// domande che aspettano dati, con quanto manca e che cosa le chiude. Un
// conteggio non letto è «non misurato», mai zero e mai «in attesa».

import type { JSX } from "react";
import { Table } from "@mantine/core";

import { testi, useLingua, useLocale, useTesti } from "../../lib/i18n";
import type { LabForecastCheck, LabForecastCheckState } from "../../lib/lab-types";

const T = testi(
  {
    controllo: "Controllo",
    stato: "Stato",
    dati: "Dati",
    prossima: "Prossima corsa",
    ultima: "Ultimo rapporto",
    stati: {
      waiting: "in attesa",
      mature: "maturo",
      running: "in corso",
      passed: "superato",
      failed: "non superato",
      inconclusive: "casi insufficienti",
      unknown: "non so",
    } as Record<LabForecastCheckState, string>,
    cadenze: { day: "ogni giorno", week: "ogni settimana", month: "ogni mese" },
    aspetta: "Aspetta",
    chiude: "Si chiude quando",
    dopo: "Poi",
    nonMisurato: "non misurato",
    decisione: "serve una decisione",
    corsa: (id: number) => `corsa ${id}`,
    mai: "nessuno",
    fallita: "l'ultima corsa è fallita",
    vuoto: "Nessun controllo sulle previsioni.",
  },
  {
    controllo: "Check",
    stato: "State",
    dati: "Data",
    prossima: "Next run",
    ultima: "Last report",
    stati: {
      waiting: "waiting",
      mature: "mature",
      running: "running",
      passed: "passed",
      failed: "not passed",
      inconclusive: "too few cases",
      unknown: "not known",
    } as Record<LabForecastCheckState, string>,
    cadenze: { day: "daily", week: "weekly", month: "monthly" },
    aspetta: "Waits for",
    chiude: "Closes when",
    dopo: "Then",
    nonMisurato: "not measured",
    decisione: "a decision is needed",
    corsa: (id: number) => `run ${id}`,
    mai: "none",
    fallita: "the newest run failed",
    vuoto: "No forecast check.",
  },
);

const TONO: Record<LabForecastCheckState, string> = {
  waiting: "is-wait",
  mature: "is-run",
  running: "is-run",
  passed: "is-ok",
  failed: "is-ko",
  inconclusive: "is-wait",
  unknown: "is-ko",
};

export function LabForecastChecks({ checks }: { checks: readonly LabForecastCheck[] }): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = useLocale();
  const giorno = (iso: string): string => new Date(iso).toLocaleDateString(loc, { dateStyle: "short" });
  if (checks.length === 0) return <p className="lab-state">{t.vuoto}</p>;
  return (
    <div className="lab-table-box">
      <Table className="lab-table lab-table-compact lab-table-stack" verticalSpacing={6}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>{t.controllo}</Table.Th>
            <Table.Th>{t.stato}</Table.Th>
            <Table.Th>{t.dati}</Table.Th>
            <Table.Th>{t.prossima}</Table.Th>
            <Table.Th>{t.ultima}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {checks.map((c) => {
            const conti = c.progress.filter((p) => p.fact !== "always");
            return (
              <Table.Tr key={c.id}>
                <Table.Td className="lab-cell-main">
                  <details className="lab-more">
                    <summary>
                      <span className="lab-strong">{c.title[lingua]}</span>
                    </summary>
                    <ul>
                      <li>{`${t.aspetta}: ${c.waits_for[lingua]}`}</li>
                      <li>{`${t.chiude}: ${c.criterion[lingua]}`}</li>
                      <li>{`${t.dopo}: ${c.next_step[lingua]}`}</li>
                      {c.closed ? <li>{`${giorno(c.closed.on)}: ${c.closed.note}`}</li> : null}
                    </ul>
                  </details>
                </Table.Td>
                <Table.Td>
                  <span className={`lab-badge ${TONO[c.state]}`}>{t.stati[c.state]}</span>
                  {c.reason ? <div className="lab-muted">{c.reason[lingua]}</div> : null}
                  {c.needs_decision ? <div className="lab-warn">{t.decisione}</div> : null}
                </Table.Td>
                <Table.Td className="lab-nowrap">
                  {conti.length
                    ? conti.map((p) => (
                        <div key={p.fact}>
                          {p.value === null
                            ? t.nonMisurato
                            : `${p.value.toLocaleString(loc)} / ${p.needed.toLocaleString(loc)}`}
                        </div>
                      ))
                    : "—"}
                </Table.Td>
                <Table.Td className="lab-nowrap">
                  {c.next_due ? giorno(c.next_due) : "—"}
                  {c.every ? <div className="lab-muted">{t.cadenze[c.every]}</div> : null}
                </Table.Td>
                <Table.Td className="lab-nowrap">
                  {c.last_run ? (
                    <a className="lab-link" href="#/laboratorio/esperimenti">
                      {c.last_run.finished_at
                        ? giorno(c.last_run.finished_at)
                        : t.corsa(c.last_run.id)}
                    </a>
                  ) : (
                    <span className="lab-muted">{t.mai}</span>
                  )}
                  {c.newest_run_state === "fallito" ? (
                    <div className="lab-warn">{t.fallita}</div>
                  ) : null}
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    </div>
  );
}

export default LabForecastChecks;
