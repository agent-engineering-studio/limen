// Il livello dei comuni in allerta (#884): un punto per comune, dal centroide
// che l'API già porta. Colori della rampa a cinque classi (la classe la calcola
// il server coi tagli del pericolo); grigio per «non misurato».
//
// Il comune calmo non si disegna (sarebbero ottomila punti per dire «niente»);
// il non misurato sì, perché è l'unico che non va lasciato passare per calmo.

import { useSyncExternalStore } from "react";
import type * as maplibregl from "maplibre-gl";

import type { ComuneAlertItem, ComuneAlertsResponse, HazardType, RiskLevel } from "../types";
import { COLORE_IGNOTO, RISK_COLOR_BY_LEVEL } from "./risk-colors";

export const COMUNE_ALERT_SOURCE_ID = "ovl-comuni-allerta";
export const COMUNE_ALERT_LAYER_ID = "ovl-comuni-allerta";

export type StatoComuneAllerta = "allerta" | "non-misurato";

export interface ComuneAlertFeature {
  type: "Feature";
  geometry: { type: "Point"; coordinates: [number, number] };
  properties: {
    istat_code: string;
    name: string;
    stato: StatoComuneAllerta;
    level: RiskLevel | null;
    value: number | null;
    cutoff: number | null;
  };
}

export interface ComuneAlertCollection {
  type: "FeatureCollection";
  features: ComuneAlertFeature[];
}

/** Dagli elementi dell'API ai punti: allerta vera e non misurato, mai il calmo. */
export function comuneAlertsGeoJson(items: readonly ComuneAlertItem[]): ComuneAlertCollection {
  const features: ComuneAlertFeature[] = [];
  for (const i of items) {
    if (i.lon === null || i.lat === null) continue;
    // Calmo ma non misurato all'ultimo sweep: grigio come il non misurato.
    const nonAdesso = i.measured_now === false && i.alert !== true;
    const misurato = i.alert !== null && i.value !== null && i.level !== null && !nonAdesso;
    if (misurato && i.alert !== true) continue;
    features.push({
      type: "Feature",
      geometry: { type: "Point", coordinates: [i.lon, i.lat] },
      properties: {
        istat_code: i.istat_code,
        name: i.name,
        stato: misurato ? "allerta" : "non-misurato",
        level: misurato ? i.level : null,
        value: misurato ? i.value : null,
        cutoff: i.cutoff,
      },
    });
  }
  return { type: "FeatureCollection", features };
}

/** L'espressione `circle-color` di MapLibre: la rampa per classe, grigio per il resto. */
export function comuneAlertColorExpr(): unknown {
  const perClasse = Object.entries(RISK_COLOR_BY_LEVEL).flatMap(([lv, c]) => [lv, c]);
  return ["match", ["get", "level"], ...perClasse, COLORE_IGNOTO];
}

/** Ogni quanto il livello si rilegge mentre è acceso: lo sweep è orario. */
export const INTERVALLO_COMUNE_ALLERTE_MS = 15 * 60_000;

// Se l'API non risponde il livello non può restare acceso e vuoto: una mappa
// senza punti si legge «nessuna allerta». Lo stato dice «non disponibile» e la
// legenda lo scrive.
let disponibile = true;
const ascoltatori = new Set<() => void>();

function imposta(v: boolean): void {
  if (disponibile === v) return;
  disponibile = v;
  ascoltatori.forEach((f) => f());
}

/** `false` finché l'ultima lettura delle allerte per comune è fallita. */
export function useComuneAllerteDisponibili(): boolean {
  return useSyncExternalStore(
    (f) => {
      ascoltatori.add(f);
      return () => ascoltatori.delete(f);
    },
    () => disponibile,
    () => true,
  );
}

/** Rilegge l'API e riempie la sorgente; sul fallimento la svuota e lo dichiara. */
export async function aggiornaComuneAllerte(
  map: maplibregl.Map,
  pericolo: HazardType,
  client: { getComuneAlerts(h: HazardType, horizon?: number): Promise<ComuneAlertsResponse> },
): Promise<void> {
  const sorgente = map.getSource(COMUNE_ALERT_SOURCE_ID) as maplibregl.GeoJSONSource | undefined;
  try {
    const r = await client.getComuneAlerts(pericolo, 0);
    sorgente?.setData(comuneAlertsGeoJson(r.items) as unknown as GeoJSON.FeatureCollection);
    imposta(true);
  } catch {
    sorgente?.setData({ type: "FeatureCollection", features: [] });
    imposta(false);
  }
}
