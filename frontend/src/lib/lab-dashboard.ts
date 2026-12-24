// La dashboard `#/lab`: il caricamento delle letture e le funzioni pure che
// ne fanno numeri e figure. Ogni lettura è indipendente: una sezione che non
// risponde mostra il suo errore, le altre restano.

import { useEffect, useRef, useState } from "react";

import { defaultApiClient } from "./api-client";
import type {
  LabAiDecision,
  LabAiJob,
  LabAiActivity,
  LabTimelineRun,
} from "./lab-types";
import { config } from "./env";

export interface Loadable<T> {
  data: T | null;
  error: boolean;
  loading: boolean;
}

/** Carica `load` quando cambia `key`, e di nuovo ogni `refreshMs` se dato. */
export function useLoad<T>(
  key: string,
  load: (signal: AbortSignal) => Promise<T>,
  refreshMs?: number,
): Loadable<T> {
  const [state, setState] = useState<Loadable<T>>({
    data: null,
    error: false,
    loading: true,
  });
  const loader = useRef(load);
  useEffect(() => {
    loader.current = load;
  });
  useEffect(() => {
    let ctrl = new AbortController();
    const run = (): void => {
      ctrl.abort();
      ctrl = new AbortController();
      const signal = ctrl.signal;
      loader
        .current(signal)
        .then((data) => {
          if (!signal.aborted) setState({ data, error: false, loading: false });
        })
        .catch(() => {
          if (!signal.aborted) setState((s) => ({ data: s.data, error: true, loading: false }));
        });
    };
    setState((s) => ({ ...s, loading: true }));
    run();
    // In demo la fotografia non cambia.
    const timer =
      refreshMs && !config.demo ? window.setInterval(run, refreshMs) : undefined;
    return () => {
      ctrl.abort();
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [key, refreshMs]);
  return state;
}

/** Ogni quanto si rilegge quello che si muove (coda, job): come `LabStato`. */
export const LAB_REFRESH_MS = 30_000;

export const labApi = defaultApiClient;

/** Pure: il prossimo job AI che partirà, con la sua ora; null se nessuno lo sa. */
export function nextAiJob(jobs: readonly LabAiJob[]): LabAiJob | null {
  let best: LabAiJob | null = null;
  for (const j of jobs) {
    if (!j.next_run_at) continue;
    if (!best || Date.parse(j.next_run_at) < Date.parse(best.next_run_at ?? "")) best = j;
  }
  return best;
}

/** Pure: una quota 0-1 come «42 %»; «non misurato» se manca. */
export function percent(v: number | null | undefined, unmeasured: string): string {
  if (v == null || Number.isNaN(v)) return unmeasured;
  return `${Math.round(v * 100)} %`;
}

/** I colori della maturità: una rampa sola sull'accento del laboratorio, che
 *  sale in luminosità a ogni livello. Non è la scala del rischio. Ogni
 *  colore viaggia con la sua etichetta in legenda e in tabella. */
export const MATURITY_COLORS = ["#2b3d57", "#3a5f91", "#5487c8", "#7db8ff", "#c8e2ff"];
export const UNMEASURED_COLOR = "#1c222b";

export function maturityColor(level: number | null): string {
  return level == null ? UNMEASURED_COLOR : (MATURITY_COLORS[level] ?? UNMEASURED_COLOR);
}

/** Le serie dei grafici: luminosità diverse, così si distinguono anche senza
 *  il colore; ognuna ha la sua etichetta in legenda. */
export const SERIES_COLORS = ["#c8e2ff", "#7db8ff", "#3a6fb0", "#f2b66d", "#9aa4b2", "#5b6573"];

/** Pure: i token per giorno impilati per ruolo, per le barre. */
export function stackByDay(activity: LabAiActivity): {
  days: string[];
  roles: string[];
  values: Record<string, Record<string, number>>;
  max: number;
} {
  const days = [...new Set(activity.rows.map((r) => r.day))].sort();
  const roles = [...new Set(activity.rows.map((r) => r.role))].sort();
  const values: Record<string, Record<string, number>> = {};
  for (const r of activity.rows) {
    values[r.day] ??= {};
    values[r.day]![r.role] = (values[r.day]![r.role] ?? 0) + r.tokens;
  }
  const max = Math.max(
    0,
    ...days.map((d) => Object.values(values[d] ?? {}).reduce((a, b) => a + b, 0)),
  );
  return { days, roles, values, max };
}

/** Gli stati di una corsa, nell'ordine in cui si leggono. */
export const RUN_STATES = ["in_corso", "in_coda", "finito", "fallito", "annullato"] as const;

/** Pure: quante corse per stato. */
export function runCounts(runs: readonly { state: string }[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const r of runs) out[r.state] = (out[r.state] ?? 0) + 1;
  return out;
}

/** Pure: le corse per giorno (UTC) e per stato, negli ultimi `days` giorni
 *  fino a `now`. Una corsa conta nel giorno in cui è finita, o in cui è
 *  partita, o in cui è entrata in coda; i giorni senza corse ci sono, a zero. */
export function runsByDay(
  runs: readonly LabTimelineRun[],
  now: Date,
  days: number,
): { days: string[]; values: Record<string, Record<string, number>>; max: number } {
  const giorni: string[] = [];
  for (let i = days - 1; i >= 0; i--) {
    giorni.push(new Date(now.getTime() - i * 86_400_000).toISOString().slice(0, 10));
  }
  const values: Record<string, Record<string, number>> = {};
  for (const r of runs) {
    const quando = r.finished_at ?? r.started_at ?? r.created_at;
    if (!quando) continue;
    const d = new Date(quando).toISOString().slice(0, 10);
    if (!giorni.includes(d)) continue;
    values[d] ??= {};
    values[d]![r.state] = (values[d]![r.state] ?? 0) + 1;
  }
  const max = Math.max(
    0,
    ...giorni.map((d) => Object.values(values[d] ?? {}).reduce((a, b) => a + b, 0)),
  );
  return { days: giorni, values, max };
}

/** Pure: le decisioni prese negli ultimi `days` giorni fino a `now`. */
export function decisionsSince(
  decisions: readonly LabAiDecision[],
  now: Date,
  days: number,
): LabAiDecision[] {
  const da = now.getTime() - days * 86_400_000;
  return decisions.filter((d) => Date.parse(d.decided_at) >= da);
}

/** Il tono di una decisione: verde quando fa passare, rosso quando ferma. */
export function decisionTone(decision: LabAiDecision["decision"]): "is-ok" | "is-ko" | "is-wait" {
  if (decision === "go" || decision === "accept" || decision === "activate") return "is-ok";
  if (decision === "no_go" || decision === "reject" || decision === "rollback") return "is-ko";
  return "is-wait";
}

/** Pure: un numero di token compatto, «1,05 M», «362 k». */
export function compactTokens(n: number, locale: string): string {
  const f = (v: number, d: number): string =>
    v.toLocaleString(locale, { maximumFractionDigits: d, minimumFractionDigits: 0 });
  if (n >= 1_000_000) return `${f(n / 1_000_000, 2)} M`;
  if (n >= 10_000) return `${f(n / 1000, 0)} k`;
  return f(n, 0);
}

/** Pure: confermate e annullate, la «memoria» dell'AI. */
export function lessons(decisions: readonly LabAiDecision[]): {
  confirmed: number;
  reverted: number;
  pending: number;
} {
  return {
    confirmed: decisions.filter((d) => d.outcome === "confirmed").length,
    reverted: decisions.filter((d) => d.outcome === "reverted").length,
    pending: decisions.filter((d) => d.outcome === "pending").length,
  };
}
