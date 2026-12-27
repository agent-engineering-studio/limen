// «Controlli programmati» della dashboard `#/lab` (#891, #870, #876): le
// misure che prima aspettavano una persona e ora le corre il laboratorio da
// solo, a cadenza. Per ognuna: cadenza, prossima scadenza, prerequisiti e
// l'ultima corsa con il suo esito (GO, NO-GO, inconcludente). Il GO / NO-GO lo
// decide il decisore AI; la pagina lo mostra e basta. Un esito che il report
// non scrive è «—», mai un GO.

import { useState } from "react";
import type { JSX } from "react";
import { Table } from "@mantine/core";

import { testi, useLocale, useTesti } from "../../lib/i18n";
import type { LabCheckOutcome, LabScheduledCheck } from "../../lib/lab-types";

const T = testi(
  {
    controllo: "Controllo",
    cadenza: "Cadenza",
    prossima: "Prossima",
    ultima: "Ultima corsa",
    esito: "Esito",
    cadenze: { day: "ogni giorno", week: "ogni settimana", month: "ogni mese", once: "una volta" } as Record<
      LabScheduledCheck["cadence"],
      string
    >,
    nonPrima: "non prima del",
    dopo: (n: number) => `dopo ${n} ${n === 1 ? "corsa" : "corse"}`,
    riepilogo: (n: number, falliti: number, ritardo: number) =>
      `${n} controlli · ${falliti} falliti all'ultima corsa · ${ritardo} in ritardo`,
    inRitardo: "in ritardo",
    alProssimoGiro: "al prossimo giro del laboratorio",
    fatto: "fatto",
    mai: "mai",
    esiti: { GO: "GO", "NO-GO": "NO-GO", inconclusive: "inconcludente" } as Record<
      LabCheckOutcome,
      string
    >,
    decisione: "decisione",
    stati: {
      in_corso: "in corso",
      in_coda: "in coda",
      finito: "finito",
      fallito: "fallito",
      annullato: "annullato",
    } as Record<string, string>,
    vuoto: "Nessun controllo programmato.",
    mostraTutti: (n: number) => `Mostra tutti (${n})`,
    mostraMeno: "Mostra meno",
  },
  {
    controllo: "Check",
    cadenza: "Cadence",
    prossima: "Next",
    ultima: "Last run",
    esito: "Outcome",
    cadenze: { day: "daily", week: "weekly", month: "monthly", once: "once" } as Record<
      LabScheduledCheck["cadence"],
      string
    >,
    nonPrima: "not before",
    dopo: (n: number) => `after ${n} ${n === 1 ? "run" : "runs"}`,
    riepilogo: (n: number, falliti: number, ritardo: number) =>
      `${n} checks · ${falliti} failed on the last run · ${ritardo} overdue`,
    inRitardo: "overdue",
    alProssimoGiro: "on the laboratory's next round",
    fatto: "done",
    mai: "never",
    esiti: { GO: "GO", "NO-GO": "NO-GO", inconclusive: "inconclusive" } as Record<
      LabCheckOutcome,
      string
    >,
    decisione: "decision",
    stati: {
      in_corso: "running",
      in_coda: "queued",
      finito: "finished",
      fallito: "failed",
      annullato: "cancelled",
    } as Record<string, string>,
    vuoto: "No scheduled check.",
    mostraTutti: (n: number) => `Show all (${n})`,
    mostraMeno: "Show less",
  },
);

const TONO: Record<LabCheckOutcome, string> = {
  GO: "is-ok",
  "NO-GO": "is-ko",
  inconclusive: "is-wait",
};

/** Il tono della pillola di una corsa. */
export const STATO_TONO: Record<string, string> = {
  in_coda: "is-wait",
  in_corso: "is-run",
  finito: "is-ok",
  fallito: "is-ko",
  annullato: "is-wait",
};

/** Quanti controlli si vedono prima di «mostra tutti». */
const VISIBILI = 8;

export function LabScheduledChecks({
  checks,
  now = new Date(),
}: {
  checks: readonly LabScheduledCheck[];
  now?: Date;
}): JSX.Element {
  const t = useTesti(T);
  const [tutti, setTutti] = useState(false);
  const loc = useLocale();
  const data = (iso: string | null): string =>
    iso ? new Date(iso).toLocaleString(loc, { dateStyle: "short", timeStyle: "short" }) : "—";
  if (checks.length === 0) return <p className="lab-state">{t.vuoto}</p>;
  const falliti = checks.filter((c) => c.last_run?.state === "fallito").length;
  const ritardo = checks.filter((c) => c.overdue).length;
  return (
    <>
      <p className="lab-note">{t.riepilogo(checks.length, falliti, ritardo)}</p>
      <div className="lab-table-box">
        <Table className="lab-table lab-table-compact lab-table-stack" verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t.controllo}</Table.Th>
              <Table.Th>{t.cadenza}</Table.Th>
              <Table.Th>{t.prossima}</Table.Th>
              <Table.Th>{t.ultima}</Table.Th>
              <Table.Th>{t.esito}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(tutti ? checks : checks.slice(0, VISIBILI)).map((c) => {
              const futura = c.not_before !== null && new Date(c.not_before) > now;
              const esito = c.last_run?.outcome ?? null;
              return (
                <Table.Tr key={c.name}>
                  <Table.Td className="lab-cell-main">
                    <div className="lab-row">
                      <span className="lab-strong">{c.name}</span>
                      <span className="lab-muted">{c.command}</span>
                      {c.prerequisites.length ? (
                        <details className="lab-more">
                          <summary>{t.dopo(c.prerequisites.length)}</summary>
                          <ul>
                            {c.prerequisites.map((p) => (
                              <li key={p}>{p}</li>
                            ))}
                          </ul>
                        </details>
                      ) : null}
                    </div>
                  </Table.Td>
                  <Table.Td>
                    {t.cadenze[c.cadence]}
                    {futura ? (
                      <div className="lab-muted">{`${t.nonPrima} ${data(c.not_before)}`}</div>
                    ) : null}
                  </Table.Td>
                  <Table.Td className={c.overdue ? "lab-nowrap lab-warn" : "lab-nowrap"}>
                    {c.next_due
                      ? `${c.overdue ? `${t.inRitardo} · ` : ""}${data(c.next_due)}`
                      : c.last_run && c.cadence === "once"
                        ? t.fatto
                        : t.alProssimoGiro}
                  </Table.Td>
                  <Table.Td className="lab-nowrap">
                    {c.last_run ? (
                      <>
                        <span className={`lab-badge ${STATO_TONO[c.last_run.state] ?? "is-wait"}`}>
                          {t.stati[c.last_run.state] ?? c.last_run.state}
                        </span>
                        {c.last_run.finished_at ? (
                          <span className="lab-muted">{` ${data(c.last_run.finished_at)}`}</span>
                        ) : null}
                      </>
                    ) : (
                      <span className="lab-muted">{t.mai}</span>
                    )}
                  </Table.Td>
                  <Table.Td>
                    {esito ? (
                      <span className={`lab-badge ${TONO[esito]}`}>{t.esiti[esito]}</span>
                    ) : (
                      <span className="lab-muted">—</span>
                    )}
                    {c.last_run?.decision ? (
                      <div className="lab-muted">{`${t.decisione} ${c.last_run.decision}`}</div>
                    ) : null}
                  </Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      </div>
      {checks.length > VISIBILI ? (
        <button type="button" className="lab-link" aria-expanded={tutti} onClick={() => setTutti(!tutti)}>
          {tutti ? t.mostraMeno : t.mostraTutti(checks.length)}
        </button>
      ) : null}
    </>
  );
}

export default LabScheduledChecks;
