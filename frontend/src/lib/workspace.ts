// Il workspace territoriale (#847): i comuni fissati da chi guarda, e i loro
// export. Tutto nel browser: Limen non ha account (epica #69) e non ne avrà
// per questo — la scelta vive nel localStorage e nel link, che è l'unico modo
// di passarla a un collega. Nessun dato personale: solo codici ISTAT.

import { FONTI } from "./fonti";
import { AVVISO_DI_PIENA, copernicusModificato, meteoEcmwf } from "./attribuzioni";
import type { Lingua } from "./i18n";
import type {
  AtlasAlert,
  AtlasEvent,
  ComuneRisk,
  HazardType,
  RiskLevel,
} from "../types";

export const WORKSPACE_ROUTE = "#/workspace";
export const STORAGE_KEY = "limen.workspace";
/** Il tetto dei comuni fissati: ognuno costa una richiesta all'API, e il
 *  link condiviso deve restare un link. */
export const MAX_PINS = 12;
/** La finestra dell'atlante da cui si prendono gli eventi recenti. */
export const EVENTS_DAYS = 90;
export const HAZARDS: readonly HazardType[] = ["landslide", "flood", "wildfire"];
/** La versione del formato degli export: cambia se cambiano le colonne. */
export const EXPORT_FORMAT = "limen-workspace/1";

const ISTAT = /^\d{6}$/;

/** I codici ISTAT validi di una lista separata da virgole, senza doppioni,
 *  al più `MAX_PINS`. Quello che non è un codice si scarta: il link può
 *  arrivare da chiunque. */
export function parseIstatList(raw: string | null | undefined): string[] {
  if (!raw) return [];
  const visti = new Set<string>();
  for (const pezzo of raw.split(",")) {
    const c = pezzo.trim();
    if (ISTAT.test(c)) visti.add(c);
    if (visti.size >= MAX_PINS) break;
  }
  return [...visti];
}

/** La vista che l'hash chiede: l'elenco, o il dossier di un comune. */
export type WorkspaceView =
  | { kind: "list"; shared: string[] | null }
  | { kind: "dossier"; istat: string };

export function viewFromHash(hash: string = window.location.hash): WorkspaceView {
  const [rotta = "", query = ""] = hash.split("?");
  const m = /^#\/workspace\/dossier\/(\d{6})$/.exec(rotta);
  if (m?.[1]) return { kind: "dossier", istat: m[1] };
  const comuni = new URLSearchParams(query).get("comuni");
  return { kind: "list", shared: comuni === null ? null : parseIstatList(comuni) };
}

export function shareHash(pins: readonly string[]): string {
  return pins.length ? `${WORKSPACE_ROUTE}?comuni=${pins.join(",")}` : WORKSPACE_ROUTE;
}

export function dossierHash(istat: string): string {
  return `${WORKSPACE_ROUTE}/dossier/${istat}`;
}

/** Il dossier PDF generato dal server per un insieme di comuni (#848). */
export function dossierPdfUrl(apiUrl: string, pins: readonly string[]): string {
  return `${apiUrl.replace(/\/+$/, "")}/api/workspace/dossier.pdf?istat=${pins.join(",")}`;
}

export function loadPins(): string[] {
  try {
    return parseIstatList(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    // Storage bloccato: il workspace vale per la pagina aperta.
    return [];
  }
}

export function savePins(pins: readonly string[]): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, pins.join(","));
  } catch {
    // Come sopra: senza storage resta il link.
  }
}

/** Aggiunge un comune ai fissati salvati, in coda; oltre il tetto no. */
export function pinComune(istat: string): string[] {
  const pins = loadPins();
  if (!ISTAT.test(istat) || pins.includes(istat) || pins.length >= MAX_PINS) return pins;
  const nuovi = [...pins, istat];
  savePins(nuovi);
  return nuovi;
}

// --- contenuto -----------------------------------------------------------

export interface HazardSummary {
  hazard: HazardType;
  /** `null` quando non misurato: uno zero per assenza di dato non è una classe. */
  class: RiskLevel | null;
  score: number | null;
  measured: boolean;
  /** Il picco previsto nelle 72 ore. `null`: sotto Moderato, non ignoto. */
  forecastClass: RiskLevel | null;
  forecastScore: number | null;
  forecastTargetAt: string | null;
  forecastHorizonH: number | null;
}

export function hazardSummaries(c: ComuneRisk): HazardSummary[] {
  return HAZARDS.map((h) => {
    const now = c.hazards[h];
    const f = c.forecast[h];
    const measured = now?.measured ?? false;
    return {
      hazard: h,
      class: now && measured ? now.class : null,
      score: now && measured ? now.score : null,
      measured,
      forecastClass: f?.class ?? null,
      forecastScore: f?.score ?? null,
      forecastTargetAt: f?.target_at ?? null,
      forecastHorizonH: f?.horizon_h ?? null,
    };
  });
}

/** Gli eventi dell'atlante che toccano il comune: per codice ISTAT, che è
 *  quello che il registro delle verifiche salva. */
export function eventsFor(istat: string, events: readonly AtlasEvent[]): AtlasEvent[] {
  return events.filter((e) => e.municipalities.includes(istat));
}

export function alertsFor(istat: string, alerts: readonly AtlasAlert[]): AtlasAlert[] {
  return alerts.filter((a) => a.istat === istat);
}

// --- provenienza ---------------------------------------------------------

export interface ExportSource {
  holder: string;
  dataset: string;
  licence: string;
  attribution: string | null;
  url: string;
}

export interface Provenance {
  format: string;
  generated_at: string;
  /** La versione del modello per pericolo, dalla legenda; `null` se non letta. */
  model_versions: Record<HazardType, string | null>;
  engine: string | null;
  weather_model: string | null;
  events_window_days: number;
  sources: ExportSource[];
  attributions: string[];
  disclaimer: string;
}

export const DISCLAIMER: Record<Lingua, string> = {
  it: "Limen non è un sistema di allertamento ufficiale: le classi sono stime di pericolo calcolate da un modello, non valutano esposizione né danni e non sostituiscono i bollettini. Per allerte e decisioni fanno fede la Protezione Civile nazionale e i Centri Funzionali regionali.",
  en: "Limen is not an official warning system: the classes are hazard estimates computed by a model; they do not assess exposure or damage and do not replace official bulletins. For warnings and decisions, refer to the national Civil Protection Department and the regional Functional Centres.",
};

/** Le fonti che entrano nel calcolo, più i confini ISTAT: quelle che stanno
 *  dietro ai numeri esportati. L'elenco completo è `#/fonti`. */
export function exportSources(lingua: Lingua): ExportSource[] {
  return FONTI.filter((f) => f.ruolo === "calcolo" || f.id === "istat").map((f) => ({
    holder: f.ente,
    dataset: f.dataset[lingua],
    licence: f.licenza,
    attribution: f.attribuzione?.[lingua] ?? null,
    url: f.url,
  }));
}

export function buildProvenance(args: {
  lingua: Lingua;
  now: Date;
  modelVersions: Partial<Record<HazardType, string>>;
  engine: string | null;
  weatherModel: string | null;
}): Provenance {
  const anno = args.now.getUTCFullYear();
  return {
    format: EXPORT_FORMAT,
    generated_at: args.now.toISOString(),
    model_versions: {
      landslide: args.modelVersions.landslide ?? null,
      flood: args.modelVersions.flood ?? null,
      wildfire: args.modelVersions.wildfire ?? null,
    },
    engine: args.engine,
    weather_model: args.weatherModel,
    events_window_days: EVENTS_DAYS,
    sources: exportSources(args.lingua),
    attributions: [
      copernicusModificato(anno, args.lingua),
      AVVISO_DI_PIENA[args.lingua],
      meteoEcmwf(anno, args.lingua),
    ],
    disclaimer: DISCLAIMER[args.lingua],
  };
}

// --- export --------------------------------------------------------------

export type Boundary = GeoJSON.Polygon | GeoJSON.MultiPolygon;

export interface ExportEntry {
  comune: ComuneRisk;
  events: AtlasEvent[];
  /** Il confine semplificato (#848); senza, l'export ripiega sul centroide. */
  boundary?: { geometry: Boundary; tolerance_m: number };
}

/** Una cella CSV sicura: tra virgolette se serve, e con un apice davanti a
 *  ciò che un foglio di calcolo eseguirebbe come formula (CWE-1236). I nomi
 *  dei luoghi arrivano dalla cronaca, non da noi. */
export function csvCell(v: string | number | boolean | null | undefined): string {
  if (v === null || v === undefined) return "";
  let s = String(v);
  if (typeof v === "string" && /^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export const CSV_COLUMNS = [
  "istat_code",
  "name",
  "aoi_id",
  "hazard",
  "model_version",
  "measured",
  "class",
  "score",
  "forecast_peak_class",
  "forecast_peak_score",
  "forecast_peak_at",
  "verified_events_recent",
] as const;

/** Una riga per comune e pericolo. La provenienza sta in testa, in righe che
 *  cominciano con `#`: un CSV senza data e versione non si sa di quando sia. */
export function buildCsv(entries: readonly ExportEntry[], p: Provenance): string {
  const testa = [
    `# format: ${p.format}`,
    `# generated_at: ${p.generated_at}`,
    `# model_versions: ${HAZARDS.map((h) => `${h}=${p.model_versions[h] ?? "unknown"}`).join("; ")}`,
    `# engine: ${p.engine ?? "unknown"}; weather_model: ${p.weather_model ?? "unknown"}`,
    `# verified_events_recent: last ${p.events_window_days} days of the events atlas`,
    "# forecast_peak empty = below Moderate in the 72 h forecast; measured=false = not measured, not zero",
    ...p.attributions.map((a) => `# attribution: ${a}`),
    ...p.sources.map((s) => `# source: ${s.holder}, ${s.dataset} (${s.licence}) ${s.url}`),
    `# disclaimer: ${p.disclaimer}`,
  ].map((r) => r.replace(/[\r\n]+/g, " "));
  const righe = [CSV_COLUMNS.join(",")];
  for (const { comune, events } of entries) {
    for (const h of hazardSummaries(comune)) {
      righe.push(
        [
          comune.istat_code,
          comune.name,
          comune.aoi_id,
          h.hazard,
          p.model_versions[h.hazard],
          h.measured,
          h.class,
          h.score,
          h.forecastClass,
          h.forecastScore,
          h.forecastTargetAt,
          events.filter((e) => e.hazard === h.hazard).length,
        ]
          .map(csvCell)
          .join(","),
      );
    }
  }
  return [...testa, ...righe].join("\r\n") + "\r\n";
}

/** Un punto per comune (il centroide, non il confine: l'export resta
 *  leggero), con i tre pericoli nelle proprietà e la provenienza in
 *  `metadata` — un membro estraneo che RFC 7946 §6.1 ammette. */
export function buildGeoJson(
  entries: readonly ExportEntry[],
  p: Provenance,
): GeoJSON.FeatureCollection<GeoJSON.Point | Boundary> & { metadata: Provenance } {
  return {
    type: "FeatureCollection",
    metadata: p,
    features: entries.map(({ comune, events, boundary }) => ({
      type: "Feature",
      geometry: boundary?.geometry ?? { type: "Point", coordinates: [comune.lon, comune.lat] },
      properties: {
        istat_code: comune.istat_code,
        name: comune.name,
        aoi_id: comune.aoi_id,
        centroid: [comune.lon, comune.lat],
        boundary_tolerance_m: boundary?.tolerance_m ?? null,
        hazards: Object.fromEntries(
          hazardSummaries(comune).map((h) => [
            h.hazard,
            {
              model_version: p.model_versions[h.hazard],
              measured: h.measured,
              class: h.class,
              score: h.score,
              forecast_peak:
                h.forecastClass === null
                  ? null
                  : {
                      class: h.forecastClass,
                      score: h.forecastScore,
                      at: h.forecastTargetAt,
                      horizon_h: h.forecastHorizonH,
                    },
            },
          ]),
        ),
        verified_events: events.map((e) => ({
          id: e.id,
          hazard: e.hazard,
          event_at: e.event_at,
          outcome: e.outcome,
          place: e.place,
          sources: e.sources,
        })),
      },
    })),
  };
}

/** Gli anelli del confine come `d` di un `<path>` SVG largo `size`, in una
 *  proiezione equirettangolare con la longitudine accorciata dal coseno
 *  della latitudine media: basta a riconoscere la forma del comune. */
export function boundaryPath(g: Boundary, size: number): { d: string; width: number; height: number } {
  const polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
  const pts = polys.flat(2);
  if (pts.length === 0) return { d: "", width: size, height: size };
  const lons = pts.map((c) => c[0]!);
  const lats = pts.map((c) => c[1]!);
  const [x0, x1] = [Math.min(...lons), Math.max(...lons)];
  const [y0, y1] = [Math.min(...lats), Math.max(...lats)];
  const k = Math.cos((((y0 + y1) / 2) * Math.PI) / 180);
  const w = (x1 - x0) * k || 1e-9;
  const h = y1 - y0 || 1e-9;
  const scale = size / Math.max(w, h);
  const width = Math.max(1, w * scale);
  const height = Math.max(1, h * scale);
  const d = polys
    .flatMap((rings) =>
      rings.map(
        (ring) =>
          ring
            .map(
              (c, i) =>
                `${i === 0 ? "M" : "L"}${((c[0]! - x0) * k * scale).toFixed(1)},${((y1 - c[1]!) * scale).toFixed(1)}`,
            )
            .join("") + "Z",
      ),
    )
    .join("");
  return { d, width, height };
}

/** Scarica un testo come file, senza passare dal server. */
export function download(nome: string, tipo: string, contenuto: string): void {
  const url = URL.createObjectURL(new Blob([contenuto], { type: tipo }));
  const a = document.createElement("a");
  a.href = url;
  a.download = nome;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function exportFileName(ext: string, now: Date): string {
  return `limen-workspace-${now.toISOString().slice(0, 16).replace(/[:T]/g, "")}.${ext}`;
}
