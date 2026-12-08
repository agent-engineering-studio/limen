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
    const timer = refreshMs ? window.setInterval(run, refreshMs) : undefined;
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

export interface GanttBar {
  run: LabTimelineRun;
  /** Inizio e fine come quota 0-1 della finestra. */
  from: number;
  to: number;
}

/** Pure: le corse come barre in una finestra di `days` giorni che finisce `now`.
 *  Una corsa in coda va dalla creazione a adesso; una in corso da quando è partita. */
export function ganttBars(runs: readonly LabTimelineRun[], now: Date, days: number): GanttBar[] {
  const end = now.getTime();
  const start = end - days * 86_400_000;
  const span = end - start;
  const clamp = (t: number): number => Math.min(1, Math.max(0, (t - start) / span));
  return runs
    .map((run) => {
      const a = Date.parse(run.started_at ?? run.created_at ?? "");
      const b = run.finished_at ? Date.parse(run.finished_at) : end;
      if (Number.isNaN(a)) return null;
      const from = clamp(a);
      const to = Math.max(clamp(b), from + 0.004);
      return { run, from, to };
    })
    .filter((b): b is GanttBar => b !== null);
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
