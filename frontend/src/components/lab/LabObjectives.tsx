// «Obiettivi» in cima alla dashboard `#/lab` (decisione del 10/12/2026): i
// traguardi misurabili delle epiche (#345, #712, #713, #714, #850) verso cui
// lavorano il planner, le campagne e il decisore. Per ogni obiettivo le tappe
// in ordine, la corrente evidenziata; per ogni criterio la soglia, l'ultimo
// valore ufficiale, il migliore e quanto manca. Un valore che manca è «non
// misurato», mai zero, e non disegna nessuna barra.

import type { JSX } from "react";
import { Progress } from "@mantine/core";

import { testi, useLocale, useTesti } from "../../lib/i18n";
import type {
  LabObjective,
  LabObjectiveCriterion,
  LabObjectiveStage,
  LabObjectiveStatus,
} from "../../lib/lab-types";

const EPICA = "https://github.com/agent-engineering-studio/limen/issues/";

const T = testi(
  {
    stati: {
      not_measured: "non misurato",
      below: "sotto il traguardo",
      reached: "raggiunto",
    } as Record<LabObjectiveStatus, string>,
    pericoli: {
      landslide: "Frane",
      flood: "Alluvioni",
      wildfire: "Incendi",
      weather: "Meteo",
    } as Record<LabObjective["hazard"], string>,
    criteri: {
      recall_72h: "Presi entro 72 h",
      load_comune_days: "Comuni-giorno in allerta",
      far: "Falsi allarmi",
      hit_rate: "Colti",
      lead_hours: "Preavviso medio",
      load_cell_days: "Territorio in allerta",
      equivalence: "Equivalenza con il riferimento",
      recall_at_load_delta: "Presi a pari carico, ripiego meno V1",
    } as Record<string, string>,
    traguardo: "traguardo",
    ultimo: "ultimo",
    migliore: "migliore",
    manca: (s: string) => `manca ${s}`,
    nonMisurato: "non misurato",
    misuratoIl: (d: string) => `misurato il ${d}`,
    maiMisurato: "nessuna misura ufficiale",
    finestre: { operation: "produzione", test: "periodo di prova" } as Record<
      LabObjectiveStage["window"],
      string
    >,
    tappa: (i: number, n: number) => `Tappa ${i} di ${n}`,
    corrente: "tappa corrente",
    epica: (n: number) => `epica #${n}`,
    campagna: (c: string) => `campagna «${c}»`,
    vuoto: "Nessun obiettivo configurato.",
  },
  {
    stati: {
      not_measured: "not measured",
      below: "below target",
      reached: "reached",
    } as Record<LabObjectiveStatus, string>,
    pericoli: {
      landslide: "Landslides",
      flood: "Floods",
      wildfire: "Wildfires",
      weather: "Weather",
    } as Record<LabObjective["hazard"], string>,
    criteri: {
      recall_72h: "Caught within 72 h",
      load_comune_days: "Comune-days in alert",
      far: "False alarms",
      hit_rate: "Hit rate",
      lead_hours: "Mean lead time",
      load_cell_days: "Territory in alert",
      equivalence: "Equivalence with the reference",
      recall_at_load_delta: "Caught at equal load, fallback minus V1",
    } as Record<string, string>,
    traguardo: "target",
    ultimo: "latest",
    migliore: "best",
    manca: (s: string) => `${s} to go`,
    nonMisurato: "not measured",
    misuratoIl: (d: string) => `measured on ${d}`,
    maiMisurato: "no official measurement",
    finestre: { operation: "production", test: "test period" } as Record<
      LabObjectiveStage["window"],
      string
    >,
    tappa: (i: number, n: number) => `Stage ${i} of ${n}`,
    corrente: "current stage",
    epica: (n: number) => `epic #${n}`,
    campagna: (c: string) => `campaign “${c}”`,
    vuoto: "No objective configured.",
  },
);

const TONO: Record<LabObjectiveStatus, string> = {
  not_measured: "is-wait",
  below: "is-ko",
  reached: "is-ok",
};

const VERSO: Record<LabObjectiveCriterion["direction"], string> = {
  at_least: "≥",
  at_most: "≤",
  equals: "=",
};

/** Il valore di un criterio nella sua unità: quote in %, ore, punti per le differenze. */
export function formatValue(
  c: Pick<LabObjectiveCriterion, "id" | "relative">,
  v: number | string | null,
  loc: string,
): string | null {
  if (v === null) return null;
  if (typeof v === "string") return v;
  if (c.id.endsWith("_hours")) return `${v.toLocaleString(loc, { maximumFractionDigits: 0 })} h`;
  const punti = (v * 100).toLocaleString(loc, { maximumFractionDigits: 1 });
  if (c.relative) return `${v > 0 ? "+" : ""}${punti} pt`;
  return `${punti} %`;
}

/** Quanto manca: ore per i preavvisi, punti percentuali per le quote; null se raggiunto o non misurato. */
export function formatGap(c: Pick<LabObjectiveCriterion, "id" | "gap">, loc: string): string | null {
  if (c.gap === null || c.gap <= 0) return null;
  if (c.id.endsWith("_hours")) return `${c.gap.toLocaleString(loc, { maximumFractionDigits: 0 })} h`;
  return `${(c.gap * 100).toLocaleString(loc, { maximumFractionDigits: 1 })} pt`;
}

/**
 * Quanto della strada verso la soglia è fatto, in percento; null se non
 * misurato o se il valore è un esito (GO/NO-GO): un esito non ha una barra.
 */
export function achieved(c: LabObjectiveCriterion): number | null {
  const v = c.latest;
  if (v === null || typeof v === "string" || typeof c.target === "string") return null;
  if (c.met) return 100;
  if (c.direction === "at_least") return c.target > 0 ? Math.max(0, Math.min(100, (v / c.target) * 100)) : 0;
  return v > 0 ? Math.max(0, Math.min(100, (c.target / v) * 100)) : 100;
}

function Criterio({ c }: { c: LabObjectiveCriterion }): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const latest = formatValue(c, c.latest, loc);
  const best = formatValue(c, c.best, loc);
  const quota = achieved(c);
  const gap = formatGap(c, loc);
  const nome = t.criteri[c.id] ?? c.id;
  return (
    <li className="lab-objective-criterion">
      <div className="lab-row">
        <span className="lab-strong">{nome}</span>
        <span className="lab-muted">
          {`${t.traguardo} ${VERSO[c.direction]} ${formatValue(c, c.target, loc) ?? "—"}`}
        </span>
      </div>
      <div className="lab-row">
        <span>
          {`${t.ultimo}: `}
          <span className={latest === null ? "lab-muted" : "lab-strong"}>{latest ?? t.nonMisurato}</span>
        </span>
        {best !== null ? <span className="lab-muted">{`${t.migliore}: ${best}`}</span> : null}
        {gap !== null ? <span className="lab-warn">{t.manca(gap)}</span> : null}
      </div>
      {quota !== null ? (
        <Progress
          value={quota}
          size="sm"
          aria-label={`${nome}: ${latest ?? t.nonMisurato}`}
          classNames={{ section: c.met ? "lab-objective-bar is-ok" : "lab-objective-bar" }}
        />
      ) : null}
    </li>
  );
}

function Tappa({
  s,
  i,
  n,
  corrente,
}: {
  s: LabObjectiveStage;
  i: number;
  n: number;
  corrente: boolean;
}): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const quando = s.measured_at
    ? t.misuratoIl(new Date(s.measured_at).toLocaleDateString(loc, { dateStyle: "medium" }))
    : t.maiMisurato;
  return (
    <li className={`lab-objective-stage${corrente ? " is-current" : ""}`} aria-current={corrente ? "step" : undefined}>
      <div className="lab-row">
        <span className="lab-muted">{t.tappa(i + 1, n)}</span>
        <span className={`lab-badge ${TONO[s.status]}`}>{t.stati[s.status]}</span>
        {corrente ? <span className="lab-badge is-run">{t.corrente}</span> : null}
      </div>
      <div className="lab-strong">{s.title}</div>
      <div className="lab-note">{`${s.command} · ${t.finestre[s.window]} · ${quando}`}</div>
      <ul className="lab-objective-criteria">
        {s.criteria.map((c) => (
          <Criterio key={c.id} c={c} />
        ))}
      </ul>
    </li>
  );
}

export function LabObjectives({ objectives }: { objectives: readonly LabObjective[] }): JSX.Element {
  const t = useTesti(T);
  if (objectives.length === 0) return <p className="lab-state">{t.vuoto}</p>;
  return (
    <div className="lab-objectives">
      {objectives.map((o) => (
        <article key={o.id} className="lab-objective" aria-labelledby={`obiettivo-${o.id}`}>
          <div className="lab-row">
            <span className="lab-kicker">{t.pericoli[o.hazard]}</span>
            <a className="lab-link" href={`${EPICA}${o.epic}`} target="_blank" rel="noreferrer">
              {t.epica(o.epic)}
            </a>
            <span className={`lab-badge ${TONO[o.status]}`}>{t.stati[o.status]}</span>
          </div>
          <h3 id={`obiettivo-${o.id}`} className="lab-objective-title">
            {o.title}
          </h3>
          {o.campaign ? <p className="lab-note">{t.campagna(o.campaign)}</p> : null}
          <ol className="lab-objective-stages">
            {o.stages.map((s, i) => (
              <Tappa key={s.id} s={s} i={i} n={o.stages.length} corrente={s.id === o.current_stage} />
            ))}
          </ol>
        </article>
      ))}
    </div>
  );
}

export default LabObjectives;
