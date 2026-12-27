import type { SatelliteImage, SatelliteImagesResponse, SatelliteSet } from "../types";

export const presente = (
  kind: SatelliteImage["kind"],
  moment: SatelliteImage["moment"],
  extra: Partial<SatelliteImage> = {},
): SatelliteImage => ({
  kind,
  moment,
  file: `${kind}_${moment}.webp`,
  satellite: kind === "optical" ? "Sentinel-2A" : "Sentinel-1A",
  acquired_at: "2026-12-22T10:20:00Z",
  cloud_pct: kind === "optical" ? 3.1 : null,
  hours_from_event: moment === "before" ? -73.7 : 20,
  missing_reason: null,
  ...extra,
});

export const assente = (
  kind: SatelliteImage["kind"],
  moment: SatelliteImage["moment"],
  missing_reason: SatelliteImage["missing_reason"],
): SatelliteImage => ({
  kind,
  moment,
  file: null,
  satellite: null,
  acquired_at: null,
  cloud_pct: null,
  hours_from_event: null,
  missing_reason,
});

export const SANGIANO: SatelliteSet = {
  id: "20261225-012120-wildfire",
  istat_code: "012120",
  name: "Sangiano",
  aoi_id: "it-lombardia",
  hazard: "wildfire",
  event_at: "2026-12-25T12:00:00Z",
  created_at: "2026-12-27T16:00:00Z",
  bounds: [8.5, 45.78, 8.76, 45.96],
  attribution: "Contains modified Copernicus Sentinel data 2026",
  images: [
    presente("optical", "before"),
    assente("optical", "after", "not_yet"),
    presente("radar", "before"),
    presente("radar", "after"),
  ],
};

export const BARI: SatelliteSet = {
  ...SANGIANO,
  id: "20261220-072006-flood",
  istat_code: "072006",
  name: "Bari",
  hazard: "flood",
  event_at: "2026-12-20T06:00:00Z",
  images: [
    assente("optical", "before", "cloudy"),
    assente("optical", "after", "no_pass"),
    assente("radar", "before", "failed"),
    assente("radar", "after", "not_yet"),
  ],
};

export const RISPOSTA: SatelliteImagesResponse = { available: true, sets: [BARI, SANGIANO] };
