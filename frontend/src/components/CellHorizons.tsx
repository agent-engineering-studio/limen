// «Come cambia nelle prossime 72 ore» nella scheda della cella (#843, epica
// #848): adesso, +24, +48 e +72 h per la cella e il pericolo aperti.
//
// L'adesso viene dal breakdown già letto dalla scheda, le scadenze da
// `/api/cell/{id}/forecast-horizons`. Ogni valore porta la sua classe in
// parole, non solo il colore. Una scadenza non misurata è grigia con la sua
// etichetta, mai 0; una senza riga è «sotto Moderato» solo se una corsa
// riuscita la copre, altrimenti «non disponibile» — mai calma.
//
// «Scarica i dati» salva in JSON quello che la riga mostra, niente di più.

import { useEffect, useId, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { AVVISO_DI_PIENA, copernicusModificato } from "../lib/attribuzioni";
import { locale, testi, useLingua, type Lingua } from "../lib/i18n";
import {
  RISK_COLOR_BY_LEVEL,
  RISK_LABEL_BY_LEVEL,
  RISK_SCURE,
} from "../lib/risk-colors";
import { download } from "../lib/workspace";
import type {
  CellBreakdownResponse,
  CellForecastHorizonsResponse,
  HazardType,
  HorizonState,
  RiskLevel,
} from "../types";

/** La versione del formato dell'export: cambia se cambiano i campi. */
export const CELL_EXPORT_FORMAT = "limen-cell-forecast/1";

const T = testi(
  {
    titolo: "Come cambia nelle prossime 72 ore",
    adesso: "adesso",
    nonMisurato: "non misurato",
    sotto: "sotto Moderato",
    nonDisponibile: "non disponibile",
    caricamento: "Carico la previsione…",
    scarica: "Scarica i dati",
    scaricaAria: (cella: string) => `Scarica i dati della cella ${cella} in JSON`,
    nota:
      "La previsione tiene il valore solo da Moderato in su: sotto, dice la classe e non il numero.",
  },
  {
    titolo: "How it changes over the next 72 hours",
    adesso: "now",
    nonMisurato: "not measured",
    sotto: "below Moderate",
    nonDisponibile: "not available",
    caricamento: "Loading the forecast…",
    scarica: "Download the data",
    scaricaAria: (cella: string) => `Download the data of cell ${cella} as JSON`,
    nota: "The forecast keeps a value only from Moderate up: below that, it gives the class, not the number.",
  },
);

/** Una colonna della riga: l'adesso (orizzonte 0) o una scadenza. */
export interface HorizonPoint {
  readonly horizon_h: number;
  readonly state: HorizonState;
  readonly measured: boolean | null;
  readonly score: number | null;
  readonly level: RiskLevel | null;
  readonly run_at: string | null;
  readonly valid_at: string | null;
}

const ORIZZONTI = [24, 48, 72] as const;

/** Pure: le quattro colonne, adesso compreso. Senza risposta le scadenze sono
 *  «non disponibile», mai un valore. */
export function horizonPoints(
  data: CellBreakdownResponse,
  forecast: CellForecastHorizonsResponse | null,
): HorizonPoint[] {
  const misurato = data.measured !== false;
  const adesso: HorizonPoint = {
    horizon_h: 0,
    state: misurato ? "forecast" : "unmeasured",
    measured: misurato,
    score: misurato ? data.score : null,
    level: misurato ? data.level : null,
    run_at: data.computed_at,
    valid_at: data.computed_at,
  };
  const scadenze = ORIZZONTI.map(
    (h): HorizonPoint =>
      forecast?.steps.find((s) => s.horizon_h === h) ?? {
        horizon_h: h,
        state: "unknown",
        measured: null,
        score: null,
        level: null,
        run_at: null,
        valid_at: null,
      },
  );
  return [adesso, ...scadenze];
}

/** Pure: il contenuto del file scaricato — quello che la riga mostra. */
export function buildCellExport(opts: {
  readonly data: CellBreakdownResponse;
  readonly hazard: HazardType;
  readonly place?: string | null;
  readonly forecast: CellForecastHorizonsResponse | null;
  readonly now: Date;
  readonly lingua: Lingua;
}): Record<string, unknown> {
  const { data, hazard, forecast, now, lingua } = opts;
  const modello =
    typeof data.explanation["model_version"] === "string"
      ? data.explanation["model_version"]
      : null;
  const out: Record<string, unknown> = {
    format: CELL_EXPORT_FORMAT,
    exported_at: now.toISOString(),
    cell_id: data.cell_id,
    comune: opts.place ?? null,
    hazard,
    model_version: modello,
    pipeline_version: data.pipeline_version,
    assessed_at: data.computed_at,
    forecast_run: forecast?.run ?? null,
    forecast_stored_from: forecast?.stored_from ?? null,
    horizons: horizonPoints(data, forecast).map((p) => ({
      horizon_h: p.horizon_h,
      state: p.state,
      measured: p.measured,
      score: p.score,
      level: p.level,
      run_at: p.run_at,
      valid_at: p.valid_at,
    })),
  };
  if (hazard === "flood") {
    out["attribution"] =
      `${copernicusModificato(now.getFullYear(), lingua)}. ${AVVISO_DI_PIENA[lingua]}`;
  }
  return out;
}

export function cellExportFileName(cellId: string, hazard: HazardType, now: Date): string {
  const quando = now.toISOString().slice(0, 16).replace(/[:T]/g, "");
  return `limen-cella-${cellId.replace(/[^\w.-]+/g, "_")}-${hazard}-${quando}.json`;
}

/** La riga, senza fetch: per i test e per chi ha già i dati. */
export function CellHorizonsView({
  data,
  hazard,
  place,
  forecast,
  loading = false,
}: {
  readonly data: CellBreakdownResponse;
  readonly hazard: HazardType;
  readonly place?: string | null;
  readonly forecast: CellForecastHorizonsResponse | null;
  readonly loading?: boolean;
}): JSX.Element {
  const { lingua } = useLingua();
  const t = T[lingua];
  const loc = locale(lingua);
  const etichette = RISK_LABEL_BY_LEVEL[lingua];
  const id = useId();
  const punti = horizonPoints(data, forecast);

  const scarica = (): void => {
    const now = new Date();
    const contenuto = buildCellExport({ data, hazard, place, forecast, now, lingua });
    download(
      cellExportFileName(data.cell_id, hazard, now),
      "application/json",
      `${JSON.stringify(contenuto, null, 2)}\n`,
    );
  };

  return (
    <section className="cell-horizons" aria-labelledby={id}>
      <span className="eyebrow" id={id}>
        {t.titolo}
      </span>
      {loading ? <p className="sc-nota">{t.caricamento}</p> : null}
      <ol className="ch-row">
        {punti.map((p) => {
          const quando = p.horizon_h === 0 ? t.adesso : `+${p.horizon_h} h`;
          let chip: JSX.Element;
          if (p.state === "forecast" && p.level !== null) {
            chip = (
              <span
                className={`level-chip ${RISK_SCURE.has(p.level) ? "on-dark" : ""}`}
                style={{ background: RISK_COLOR_BY_LEVEL[p.level] }}
              >
                {etichette[p.level]}
              </span>
            );
          } else {
            const testo =
              p.state === "unmeasured"
                ? t.nonMisurato
                : p.state === "below"
                  ? t.sotto
                  : t.nonDisponibile;
            chip = (
              <span
                className={`level-chip ${p.state === "below" ? "is-below" : "is-unknown"}`}
              >
                {testo}
              </span>
            );
          }
          return (
            <li key={p.horizon_h} className="ch-step" data-state={p.state}>
              <span className="ch-when">{quando}</span>
              <span className="ch-score mono">
                {p.state === "forecast" && p.score !== null
                  ? p.score.toLocaleString(loc, {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })
                  : "—"}
              </span>
              {chip}
            </li>
          );
        })}
      </ol>
      {punti.some((p) => p.state === "below") ? (
        <p className="sc-nota">{t.nota}</p>
      ) : null}
      <button
        type="button"
        className="ch-download"
        onClick={scarica}
        aria-label={t.scaricaAria(data.cell_id)}
      >
        {t.scarica}
      </button>
    </section>
  );
}

export default function CellHorizons({
  data,
  hazard,
  place,
}: {
  readonly data: CellBreakdownResponse;
  readonly hazard: HazardType;
  readonly place?: string | null;
}): JSX.Element {
  const [forecast, setForecast] = useState<CellForecastHorizonsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const cellId = data.cell_id;

  useEffect(() => {
    setForecast(null);
    setLoading(true);
    const ctrl = new AbortController();
    defaultApiClient
      .getCellForecastHorizons(cellId, hazard, ctrl.signal)
      .then((r) => {
        // Una risposta per un altro pericolo (fetch in volo) non si mostra.
        if (r.hazard === hazard) setForecast(r);
      })
      .catch(() => {
        // Senza risposta le scadenze restano «non disponibile».
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [cellId, hazard]);

  return (
    <CellHorizonsView
      data={data}
      hazard={hazard}
      place={place}
      forecast={forecast}
      loading={loading}
    />
  );
}
