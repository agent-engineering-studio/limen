// Dati di prova del workspace (#847): solo per i test.
import type { AtlasEvent, ComuneRisk } from "../types";

export function comune(over: Partial<ComuneRisk> = {}): ComuneRisk {
  return {
    istat_code: "072006",
    name: "Bari",
    aoi_id: "it-puglia",
    worst_hazard: "landslide",
    worst_class: "Moderate",
    max_score: 0.4,
    n_cells: 10,
    n_alert: 0,
    counts: {},
    exposure_rank: 1,
    lon: 16.87,
    lat: 41.12,
    attention: 0.4,
    hazards: {
      landslide: { class: "Moderate", score: 0.42, priority: 0.4, n_cells: 10, n_alert: 0, measured: true },
      flood: { class: "None", score: 0, priority: 0, n_cells: 10, n_alert: 0, measured: false },
      wildfire: { class: "Low", score: 0.2, priority: 0.2, n_cells: 10, n_alert: 0, measured: true },
    },
    forecast: {
      landslide: { class: "High", score: 0.6, horizon_h: 48, target_at: "2026-12-10T12:00:00Z", priority: 0.6 },
    },
    forecast_attention: 0.6,
    ...over,
  };
}

export function evento(over: Partial<AtlasEvent> = {}): AtlasEvent {
  return {
    id: "frana-bari",
    hazard: "landslide",
    outcome: "ahead",
    event_at: "2026-11-20T08:00:00Z",
    time_precision: "T1",
    place: "Bari",
    region: "Puglia",
    municipalities: ["072006"],
    lon: 16.87,
    lat: 41.12,
    place_precision: "P10",
    sources: [],
    background: null,
    forecast_max: "High",
    lead: null,
    diagnosis: {
      kind: "hit",
      cause: "ok",
      target: null,
      gap: null,
      trigger_name: null,
      trigger: null,
      trigger_needed: null,
      predisposition: null,
      flags: [],
    },
    ...over,
  };
}
