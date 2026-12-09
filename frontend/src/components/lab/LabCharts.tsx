// I grafici della dashboard `#/lab`, in SVG senza librerie: la SPA non ne ha
// una, e poche forme semplici non valgono una dipendenza. Ogni serie ha la
// sua etichetta in legenda e un tratto o una luminosità propri, così il
// colore non è mai l'unico segno; la scala del rischio non si usa qui.

import { useEffect, useRef, useState } from "react";
import type { JSX, KeyboardEvent, RefObject } from "react";

import { runsByDay, SERIES_COLORS, stackByDay } from "../../lib/lab-dashboard";
import type { LabAiActivity, LabTimelineRun } from "../../lib/lab-types";

export function Legend({
  items,
}: {
  items: { label: string; color: string; dashed?: boolean; value?: string | number }[];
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
          <span>{i.label}</span>
          {i.value !== undefined ? <strong className="lab-legend-value">{i.value}</strong> : null}
        </li>
      ))}
    </ul>
  );
}

const PAD = { l: 44, r: 12, t: 10, b: 24 };

/** La larghezza vera del grafico in pixel, così il testo resta a 11 px sul
 *  telefono come sullo schermo largo; `fallback` finché non si misura. */
function useLarghezza(fallback: number): [RefObject<HTMLElement | null>, number] {
  const ref = useRef<HTMLElement | null>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => {
      const nuova = Math.round(e?.contentRect.width ?? 0);
      if (nuova > 0) setW(nuova);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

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
  const [ref, W] = useLarghezza(480);
  const H = 130;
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
    <figure className="lab-chart" ref={ref as RefObject<HTMLElement>}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={descr}>
        {[0, 0.5, 1].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="lab-grid" />
            <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="lab-axis">
              {Math.round(v * 100)}%
            </text>
          </g>
        ))}
        {points.map((p, i) =>
          i === 0 || i === points.length - 1 || points.length <= 8 ? (
            <text
              key={p.month}
              x={x(i)}
              y={H - 6}
              textAnchor={points.length > 1 && i === 0 ? "start" : points.length > 1 && i === points.length - 1 ? "end" : "middle"}
              className="lab-axis"
            >
              {p.month}
            </text>
          ) : null,
        )}
        <path d={path("base_rate")} fill="none" stroke={SERIES_COLORS[4]} strokeWidth={2} strokeDasharray="6 4" />
        <path d={path("hit_rate")} fill="none" stroke={SERIES_COLORS[1]} strokeWidth={2.5} />
        {points.map((p, i) =>
          p.hit_rate == null ? null : (
            <circle key={p.month} cx={x(i)} cy={y(p.hit_rate)} r={3.5} fill={SERIES_COLORS[1]} />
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

export interface CycleStage {
  name: string;
  what: string;
  count: number | null;
  /** La fase della decisione ha il colore delle decisioni. */
  decision?: boolean;
}

/** Il ciclo dell'apprendimento come diagramma: sei nodi collegati da frecce
 *  e il ritorno dalla produzione agli eventi. Due disposizioni: in riga sullo
 *  schermo largo, in colonna sul telefono; il CSS ne mostra una. Ogni nodo è
 *  un bottone che porta alla sezione che ne parla. */
export function CycleDiagram({
  stages,
  active,
  onPick,
  title,
  loopLabel,
  stageLabel,
}: {
  stages: CycleStage[];
  active: number | null;
  onPick: (i: number) => void;
  title: string;
  loopLabel: string;
  stageLabel: (i: number) => string;
}): JSX.Element {
  const tasto = (i: number) => (e: KeyboardEvent<SVGGElement>) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onPick(i);
    }
  };
  const nodo = (
    s: CycleStage,
    i: number,
    cx: number,
    cy: number,
    r: number,
    testo: JSX.Element,
  ): JSX.Element => (
    <g
      key={s.name}
      role="button"
      tabIndex={0}
      aria-pressed={active === i}
      aria-label={`${stageLabel(i)}: ${s.name}, ${s.count ?? "—"}. ${s.what}`}
      className={`lab-node${active === i ? " is-active" : ""}${s.decision ? " is-decision" : ""}${s.count ? "" : " is-empty"}`}
      onClick={() => onPick(i)}
      onKeyDown={tasto(i)}
    >
      <title>{s.what}</title>
      <circle cx={cx} cy={cy} r={r + 7} className="lab-node-halo" />
      <circle cx={cx} cy={cy} r={r} className="lab-node-disc" />
      <text x={cx} y={cy + 7} textAnchor="middle" className="lab-node-count">
        {s.count ?? "—"}
      </text>
      {testo}
    </g>
  );

  const n = stages.length;

  // In riga: 1000 × 232.
  const passo = 860 / (n - 1);
  const xs = stages.map((_, i) => 70 + i * passo);
  const yR = 78;
  const r = 34;
  const xFirst = xs[0]!;
  const xLast = xs[n - 1]!;
  const riga = (
    <svg viewBox="0 0 1000 238" className="lab-cycle lab-cycle-h" role="group" aria-label={title}>
      <defs>
        <marker id="lab-arrow-h" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="lab-arrow-head" />
        </marker>
      </defs>
      {xs.slice(0, -1).map((x, i) => (
        <line
          key={i}
          x1={x + r + 10}
          x2={(xs[i + 1] ?? x) - r - 12}
          y1={yR}
          y2={yR}
          className="lab-edge"
          markerEnd="url(#lab-arrow-h)"
        />
      ))}
      <path
        d={`M${xLast},${yR + r + 40} C${xLast},${yR + r + 96} ${xFirst},${yR + r + 96} ${xFirst},${yR + r + 42}`}
        className="lab-edge is-loop"
        markerEnd="url(#lab-arrow-h)"
      />
      <text x={500} y={yR + r + 122} textAnchor="middle" className="lab-loop-label">
        {loopLabel}
      </text>
      {stages.map((s, i) =>
        nodo(
          s,
          i,
          xs[i] ?? 0,
          yR,
          r,
          <>
            <text x={xs[i]} y={yR - r - 16} textAnchor="middle" className="lab-node-step">
              {stageLabel(i)}
            </text>
            <text x={xs[i]} y={yR + r + 28} textAnchor="middle" className="lab-node-name">
              {s.name}
            </text>
          </>,
        ),
      )}
    </svg>
  );

  // In colonna: 360 × (n · 74 + 6).
  const passoV = 74;
  const ys = stages.map((_, i) => 40 + i * passoV);
  const rv = 26;
  const xv = 74;
  const yFirst = ys[0]!;
  const yLast = ys[n - 1]!;
  const colonna = (
    <svg viewBox={`0 0 360 ${yLast + 40}`} className="lab-cycle lab-cycle-v" role="group" aria-label={title}>
      <defs>
        <marker id="lab-arrow-v" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="lab-arrow-head" />
        </marker>
      </defs>
      {ys.slice(0, -1).map((y, i) => (
        <line
          key={i}
          x1={xv}
          x2={xv}
          y1={y + rv + 8}
          y2={(ys[i + 1] ?? y) - rv - 10}
          className="lab-edge"
          markerEnd="url(#lab-arrow-v)"
        />
      ))}
      <path
        d={`M${xv - rv - 8},${yLast} C6,${yLast} 6,${yFirst} ${xv - rv - 10},${yFirst}`}
        className="lab-edge is-loop"
        markerEnd="url(#lab-arrow-v)"
      />
      {stages.map((s, i) =>
        nodo(
          s,
          i,
          xv,
          ys[i] ?? 0,
          rv,
          <>
            <text x={xv + rv + 18} y={(ys[i] ?? 0) - 3} className="lab-node-name">
              {s.name}
            </text>
            <text x={xv + rv + 18} y={(ys[i] ?? 0) + 16} className="lab-node-step">
              {stageLabel(i)}
            </text>
          </>,
        ),
      )}
    </svg>
  );

  return (
    <div className="lab-cycle-box">
      {riga}
      {colonna}
    </div>
  );
}

const fmtTok = (n: number): string =>
  n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : `${n}`;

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
  const [ref, W] = useLarghezza(720);
  const H = 170;
  const { days, roles, values, max } = stackByDay(activity);
  const iw = W - PAD.l - PAD.r;
  const ih = H - PAD.t - PAD.b;
  const bw = days.length ? iw / days.length : iw;
  const color = (i: number): string => SERIES_COLORS[i % SERIES_COLORS.length]!;
  const totali = roles.map((r) => days.reduce((a, d) => a + (values[d]?.[r] ?? 0), 0));
  return (
    <figure className="lab-chart" ref={ref as RefObject<HTMLElement>}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
        {[0, 0.5, 1].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={PAD.t + (1 - v) * ih} y2={PAD.t + (1 - v) * ih} className="lab-grid" />
            <text x={PAD.l - 6} y={PAD.t + (1 - v) * ih + 4} textAnchor="end" className="lab-axis">
              {fmtTok(Math.round(max * v))}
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
                    x={PAD.l + i * bw + 1.5}
                    y={PAD.t + ih - acc}
                    width={Math.max(1, Math.min(28, bw - 3))}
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
            <text x={PAD.l} y={H - 6} className="lab-axis">{days[0]}</text>
            <text x={W - PAD.r} y={H - 6} textAnchor="end" className="lab-axis">{days[days.length - 1]}</text>
          </>
        ) : null}
      </svg>
      <Legend
        items={roles.map((r, j) => ({ label: roleLabel(r), color: color(j), value: fmtTok(totali[j] ?? 0) }))}
      />
    </figure>
  );
}

export const RUN_STATE_COLORS: Record<string, string> = {
  in_corso: SERIES_COLORS[1]!,
  in_coda: SERIES_COLORS[5]!,
  finito: SERIES_COLORS[0]!,
  fallito: SERIES_COLORS[3]!,
  annullato: SERIES_COLORS[4]!,
};

/** Una barra orizzontale divisa per stato: quante corse in ognuno. */
export function StateBar({
  counts,
  order,
  label,
  title,
}: {
  counts: Record<string, number>;
  order: readonly string[];
  label: (s: string) => string;
  title: string;
}): JSX.Element {
  const presenti = order.filter((s) => counts[s]);
  return (
    <div className="lab-statebar-box">
      <div
        className="lab-statebar"
        role="img"
        aria-label={`${title}: ${presenti.map((s) => `${label(s)} ${counts[s]}`).join(", ")}`}
      >
        {presenti.map((s) => (
          <span
            key={s}
            style={{ flexGrow: counts[s], background: RUN_STATE_COLORS[s] ?? SERIES_COLORS[4] }}
            title={`${label(s)}: ${counts[s]}`}
          />
        ))}
      </div>
      <Legend
        items={order.map((s) => ({
          label: label(s),
          color: RUN_STATE_COLORS[s] ?? SERIES_COLORS[4]!,
          value: counts[s] ?? 0,
        }))}
      />
    </div>
  );
}

/** Le corse per giorno, impilate per stato, negli ultimi `days` giorni. */
export function RunsPerDay({
  runs,
  days,
  now,
  order,
  stateLabel,
  title,
}: {
  runs: readonly LabTimelineRun[];
  days: number;
  now: Date;
  order: readonly string[];
  stateLabel: (s: string) => string;
  title: string;
}): JSX.Element {
  const [ref, W] = useLarghezza(720);
  const H = 120;
  const { days: giorni, values, max } = runsByDay(runs, now, days);
  const iw = W - PAD.l - PAD.r;
  const ih = H - PAD.t - PAD.b;
  const bw = iw / Math.max(1, giorni.length);
  return (
    <figure className="lab-chart" ref={ref as RefObject<HTMLElement>}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
        {[0, 1].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={PAD.t + (1 - v) * ih} y2={PAD.t + (1 - v) * ih} className="lab-grid" />
            <text x={PAD.l - 6} y={PAD.t + (1 - v) * ih + 4} textAnchor="end" className="lab-axis">
              {Math.round(max * v)}
            </text>
          </g>
        ))}
        {giorni.map((d, i) => {
          let acc = 0;
          return (
            <g key={d}>
              {order.map((s) => {
                const v = values[d]?.[s] ?? 0;
                if (!v || !max) return null;
                const h = (v / max) * ih;
                acc += h;
                return (
                  <rect
                    key={s}
                    x={PAD.l + i * bw + 1.5}
                    y={PAD.t + ih - acc}
                    width={Math.max(1, bw - 3)}
                    height={h}
                    fill={RUN_STATE_COLORS[s] ?? SERIES_COLORS[4]}
                  >
                    <title>{`${d} · ${stateLabel(s)}: ${v}`}</title>
                  </rect>
                );
              })}
            </g>
          );
        })}
        <text x={PAD.l} y={H - 6} className="lab-axis">{giorni[0]}</text>
        <text x={W - PAD.r} y={H - 6} textAnchor="end" className="lab-axis">{giorni[giorni.length - 1]}</text>
      </svg>
    </figure>
  );
}
