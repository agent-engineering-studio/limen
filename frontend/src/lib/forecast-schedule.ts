import { useEffect, useState } from "react";

import type { ForecastSchedule } from "../types";
import { defaultApiClient } from "./api-client";

/** Oltre, una previsione a +72 ore non guarda più avanti: è scaduta. */
export const FORECAST_MAX_AGE_MS = 72 * 3600_000;

/** I pericoli per cui «nessuna riga prevista» vuol dire «sotto Moderato»: la
 *  corsa è recente e ha misurato tutte le regioni. Per gli altri non si sa. */
export function coveredHazards(schedule: ForecastSchedule | null, now: number): Set<string> {
  const gaps = new Set(schedule?.cells.gaps ?? []);
  return new Set(
    Object.entries(schedule?.cells.last_run_by_hazard ?? {})
      .filter(([h, iso]) => !gaps.has(h) && now - Date.parse(iso) <= FORECAST_MAX_AGE_MS)
      .map(([h]) => h),
  );
}

/** Gli orari della previsione: l'ultima corsa per pericolo e la prossima.
 *
 *  Un hook e non una prop: lo leggono la sezione della previsione e la lista
 *  dei comuni, che stanno in due rami diversi della colonna. `null` finché
 *  non risponde e se non risponde — nessuno dei due ne ha bisogno per
 *  disegnarsi. */
export function useForecastSchedule(): ForecastSchedule | null {
  const [schedule, setSchedule] = useState<ForecastSchedule | null>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    defaultApiClient
      .getForecastSchedule(ctrl.signal)
      .then(setSchedule)
      .catch(() => {
        if (!ctrl.signal.aborted) setSchedule(null);
      });
    return () => ctrl.abort();
  }, []);
  return schedule;
}
