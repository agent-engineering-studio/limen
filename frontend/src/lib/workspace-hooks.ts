// Le letture e lo scarico dell'export di un comune: le usano il workspace del
// sito pubblico e la lista dei comuni sulla mappa dell'installazione.

import { useEffect, useMemo, useState } from "react";

import type {
  ComuneGeometry,
  ComuniBoundaries,
  EventsAtlasResponse,
  HazardType,
} from "../types";
import { defaultApiClient } from "./api-client";
import { useLingua } from "./i18n";
import {
  EVENTS_DAYS,
  HAZARDS,
  buildCsv,
  buildGeoJson,
  buildProvenance,
  download,
  exportFileName,
  type Boundary,
  type ExportEntry,
  type Provenance,
} from "./workspace";

export type Lettura<V> =
  | { stato: "loading" }
  | { stato: "ok"; dato: V }
  | { stato: "missing" }
  | { stato: "error" };

/** Versioni del modello e motore: la provenienza degli export. Un errore
 *  lascia `unknown`, non blocca l'export. */
export function useProvenance(): { provenance: Provenance; partial: boolean; loading: boolean } {
  const { lingua } = useLingua();
  const [versions, setVersions] = useState<Partial<Record<HazardType, string>>>({});
  const [engine, setEngine] = useState<{ engine: string | null; meteo: string | null }>({
    engine: null,
    meteo: null,
  });
  const [partial, setPartial] = useState(false);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const ctrl = new AbortController();
    void Promise.allSettled(
      HAZARDS.map((h) => defaultApiClient.getLegend(ctrl.signal, h)),
    ).then((res) => {
      if (ctrl.signal.aborted) return;
      const v: Partial<Record<HazardType, string>> = {};
      res.forEach((r, i) => {
        const h = HAZARDS[i];
        if (h && r.status === "fulfilled") v[h] = r.value.model_version;
      });
      setVersions(v);
      setPartial(res.some((r) => r.status === "rejected"));
      setLoading(false);
    });
    defaultApiClient
      .getProvenienza(ctrl.signal)
      .then((p) => setEngine({ engine: p.motore, meteo: p.meteo_modello }))
      .catch(() => {});
    return () => ctrl.abort();
  }, []);
  // La data di generazione è quella del clic: si ricalcola in `esporta`.
  const provenance = useMemo(
    () =>
      buildProvenance({
        lingua,
        now: new Date(),
        modelVersions: versions,
        engine: engine.engine,
        weatherModel: engine.meteo,
      }),
    [lingua, versions, engine],
  );
  return { provenance, partial, loading };
}

export function useAtlas(): Lettura<EventsAtlasResponse> {
  const [atlas, setAtlas] = useState<Lettura<EventsAtlasResponse>>({ stato: "loading" });
  useEffect(() => {
    const ctrl = new AbortController();
    defaultApiClient
      .getEventsAtlas(EVENTS_DAYS, ctrl.signal)
      .then((dato) => setAtlas({ stato: "ok", dato }))
      .catch(() => {
        if (!ctrl.signal.aborted) setAtlas({ stato: "error" });
      });
    return () => ctrl.abort();
  }, []);
  return atlas;
}

/** I confini dei comuni dati, in una richiesta: se non rispondono le schede
 *  restano senza sagoma e l'export ripiega sul centroide. */
export function useBoundaries(codes: readonly string[]): Lettura<ComuniBoundaries> {
  const chiave = codes.join(",");
  const [l, setL] = useState<Lettura<ComuniBoundaries>>({ stato: "loading" });
  useEffect(() => {
    if (!chiave) return;
    const ctrl = new AbortController();
    setL({ stato: "loading" });
    defaultApiClient
      .getComuniBoundaries(chiave.split(","), ctrl.signal)
      .then((dato) => setL({ stato: "ok", dato }))
      .catch(() => {
        if (!ctrl.signal.aborted) setL({ stato: "error" });
      });
    return () => ctrl.abort();
  }, [chiave]);
  return l;
}

export function confineDi(l: Lettura<ComuniBoundaries>, istat: string): ComuneGeometry | null {
  if (l.stato !== "ok") return null;
  return l.dato.features.find((f) => f.properties.istat_code === istat) ?? null;
}

export function boundaryOf(
  l: Lettura<ComuniBoundaries>,
  istat: string,
): { geometry: Boundary; tolerance_m: number } | undefined {
  const f = confineDi(l, istat);
  return f && l.stato === "ok" ? { geometry: f.geometry, tolerance_m: l.dato.tolerance_m } : undefined;
}

export function esporta(
  formato: "csv" | "geojson",
  entries: readonly ExportEntry[],
  base: Provenance,
): void {
  const now = new Date();
  const p = { ...base, generated_at: now.toISOString() };
  if (formato === "csv") {
    download(exportFileName("csv", now), "text/csv;charset=utf-8", buildCsv(entries, p));
  } else {
    download(
      exportFileName("geojson", now),
      "application/geo+json",
      JSON.stringify(buildGeoJson(entries, p), null, 2),
    );
  }
}

// --- elenco --------------------------------------------------------------
