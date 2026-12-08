// I grafici della dashboard `#/lab`, in SVG senza librerie: la SPA non ne ha
// una, e quattro forme semplici non valgono una dipendenza. Ogni serie ha la
// sua etichetta in legenda e un tratto o una luminosità propri, così il
// colore non è mai l'unico segno; la scala del rischio non si usa qui.

import type { JSX } from "react";

import { SERIES_COLORS, stackByDay, type GanttBar } from "../../lib/lab-dashboard";
import type { LabAiActivity } from "../../lib/lab-types";

export function Legend({
  items,
}: {
  items: { label: string; color: string; dashed?: boolean }[];
}): JSX.Element {
  return (
    <ul className="lab-legend">
      {items.map((i) => (
        <li key={i.label}>
          <span
            className={`lab-legend-swatch${i.dashed ? " is-dashed" : ""}`}
            style={{ background: i.dashed ? undefined : i.color, borderColor: i.color }}
            aria-hidden="true"
          />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

const W = 560;
const H = 200;
const PAD = { l: 40, r: 12, t: 12, b: 28 };

/** Due linee 0-100 %: la quota presa e il caso, mese per mese. */
export function LearningCurve({
  points,
  hitLabel,
  baseLabel,
  title,
}: {
  points: { month: string; hit_rate: number | null; base_rate: number | null }[];
  hitLabel: string;
  baseLabel: string;
  title: string;
}): JSX.Element {
  const iw = W - PAD.l - PAD.r;
  const ih = H - PAD.t - PAD.b;
  const x = (i: number): number =>
    PAD.l + (points.length <= 1 ? iw / 2 : (i / (points.length - 1)) * iw);
  const y = (v: number): number => PAD.t + (1 - v) * ih;
  const path = (key: "hit_rate" | "base_rate"): string =>
    points
      .map((p, i) => (p[key] == null ? null : `${x(i)},${y(p[key]!)}`))
      .filter(Boolean)
      .map((pt, i) => `${i === 0 ? "M" : "L"}${pt}`)
      .join(" ");
  const ultimo = points[points.length - 1];
  const descr = ultimo
    ? `${title}: ${hitLabel} ${Math.round((ultimo.hit_rate ?? 0) * 100)} %, ${baseLabel} ${Math.round((ultimo.base_rate ?? 0) * 100)} % a ${ultimo.month}`
    : title;
  return (
    <figure className="lab-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={descr}>
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="lab-grid" />
            <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="lab-axis">
              {Math.round(v * 100)}%
            </text>
          </g>
        ))}
        {points.map((p, i) =>
          i === 0 || i === points.length - 1 || points.length <= 8 ? (
            <text key={p.month} x={x(i)} y={H - 8} textAnchor="middle" className="lab-axis">
              {p.month}
            </text>
          ) : null,
        )}
        <path d={path("base_rate")} fill="none" stroke={SERIES_COLORS[4]} strokeWidth={2} strokeDasharray="6 4" />
        <path d={path("hit_rate")} fill="none" stroke={SERIES_COLORS[1]} strokeWidth={2.5} />
        {points.map((p, i) =>
          p.hit_rate == null ? null : (
            <circle key={p.month} cx={x(i)} cy={y(p.hit_rate)} r={3} fill={SERIES_COLORS[1]} />
          ),
        )}
      </svg>
      <Legend
        items={[
          { label: hitLabel, color: SERIES_COLORS[1]! },
          { label: baseLabel, color: SERIES_COLORS[4]!, dashed: true },
        ]}
      />
    </figure>
  );
}

/** Il ciclo come imbuto: una barra per fase, larga quanto il suo conto. */
export function FlowBars({
  stages,
  unmeasured,
}: {
  stages: { label: string; count: number | null; active: boolean }[];
  unmeasured: string;
}): JSX.Element {
  const max = Math.max(1, ...stages.map((s) => s.count ?? 0));
  return (
    <ol className="lab-flow">
      {stages.map((s) => (
        <li key={s.label} className={s.active ? "is-active" : undefined}>
          <span className="lab-flow-label">{s.label}</span>
          <span className="lab-flow-track">
            <span
              className="lab-flow-bar"
              style={{ width: s.count ? `${Math.max(2, (Math.sqrt(s.count) / Math.sqrt(max)) * 100)}%` : 0 }}
            />
          </span>
          <span className="lab-flow-count">{s.count ?? unmeasured}</span>
        </li>
      ))}
    </ol>
  );
}

/** Token per giorno, impilati per ruolo. Solo token. */
export function StackedBars({
  activity,
  roleLabel,
  title,
}: {
  activity: LabAiActivity;
  roleLabel: (role: string) => string;
  title: string;
}): JSX.Element {
  const { days, roles, values, max } = stackByDay(activity);
  const iw = W - PAD.l - PAD.r;
  const ih = H - PAD.t - PAD.b;
  const bw = days.length ? iw / days.length : iw;
  const color = (i: number): string => SERIES_COLORS[i % SERIES_COLORS.length]!;
  const fmt = (n: number): string =>
    n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : `${n}`;
  return (
    <figure className="lab-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
        {[0, 0.5, 1].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={PAD.t + (1 - v) * ih} y2={PAD.t + (1 - v) * ih} className="lab-grid" />
            <text x={PAD.l - 6} y={PAD.t + (1 - v) * ih + 4} textAnchor="end" className="lab-axis">
              {fmt(Math.round(max * v))}
            </text>
          </g>
        ))}
        {days.map((d, i) => {
          let acc = 0;
          return (
            <g key={d}>
              <title>{`${d}: ${roles.map((r) => `${roleLabel(r)} ${values[d]?.[r] ?? 0}`).join(", ")}`}</title>
              {roles.map((r, j) => {
                const v = values[d]?.[r] ?? 0;
                if (!v || !max) return null;
                const h = (v / max) * ih;
                acc += h;
                return (
                  <rect
                    key={r}
                    x={PAD.l + i * bw + 1}
                    y={PAD.t + ih - acc}
                    width={Math.max(1, bw - 2)}
                    height={h}
                    fill={color(j)}
                  />
                );
              })}
            </g>
          );
        })}
        {days.length ? (
          <>
            <text x={PAD.l} y={H - 8} className="lab-axis">{days[0]}</text>
            <text x={W - PAD.r} y={H - 8} textAnchor="end" className="lab-axis">{days[days.length - 1]}</text>
          </>
        ) : null}
      </svg>
      <Legend items={roles.map((r, j) => ({ label: roleLabel(r), color: color(j) }))} />
    </figure>
  );
}

export const GANTT_STATES: Record<string, string> = {
  in_corso: SERIES_COLORS[1]!,
  in_coda: SERIES_COLORS[5]!,
  finito: SERIES_COLORS[0]!,
  fallito: SERIES_COLORS[3]!,
  annullato: SERIES_COLORS[4]!,
};

/** Le corse degli ultimi giorni come una striscia: una riga per corsa. */
export function Gantt({
  bars,
  stateLabel,
  title,
  startLabel,
  endLabel,
}: {
  bars: GanttBar[];
  stateLabel: (state: string) => string;
  title: string;
  startLabel: string;
  endLabel: string;
}): JSX.Element {
  const row = 14;
  const h = Math.max(row, bars.length * row) + 22;
  const states = [...new Set(bars.map((b) => b.run.state))];
  return (
    <figure className="lab-chart">
      <svg viewBox={`0 0 ${W} ${h}`} role="img" aria-label={title}>
        {bars.map((b, i) => (
          <rect
            key={b.run.id}
            x={b.from * W}
            y={i * row + 2}
            width={(b.to - b.from) * W}
            height={row - 4}
            rx={2}
            fill={GANTT_STATES[b.run.state] ?? SERIES_COLORS[4]}
            stroke={b.run.state === "in_coda" ? SERIES_COLORS[4] : "none"}
          >
            <title>{`${b.run.name} · ${stateLabel(b.run.state)}`}</title>
          </rect>
        ))}
        <text x={0} y={h - 6} className="lab-axis">{startLabel}</text>
        <text x={W} y={h - 6} textAnchor="end" className="lab-axis">{endLabel}</text>
      </svg>
      <Legend
        items={states.map((s) => ({
          label: stateLabel(s),
          color: GANTT_STATES[s] ?? SERIES_COLORS[4]!,
        }))}
      />
    </figure>
  );
}
