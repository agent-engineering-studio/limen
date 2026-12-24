// La maturità per regione, sulla mappa: le geometrie sono quelle di
// `v_region_tiles` che la mappa principale già chiede a zoom nazionale, lo
// sfondo è lo stesso scuro. La rampa è quella della maturità, non del
// rischio; la legenda accanto dice cosa vuol dire ogni colore.

import { useEffect, useRef } from "react";
import type { JSX } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

import { BASEMAP_LAYER, BASEMAP_SOURCE } from "../../lib/basemap";
import { config } from "../../lib/env";
import { maturityColor, UNMEASURED_COLOR } from "../../lib/lab-dashboard";
import { assicuraPmtiles } from "../../lib/pmtiles";
import { urlTile } from "../../lib/risk-tiles";
import type { LabRegion } from "../../lib/lab-types";

const SOURCE = "lab-regioni";
const LAYER = "lab-regioni-fill";
/** L'Italia intera, isole comprese: la mappa la inquadra a ogni larghezza. */
const ITALIA: [[number, number], [number, number]] = [
  [6.6, 36.6],
  [18.6, 47.1],
];

function fillColor(regions: readonly LabRegion[]): maplibregl.ExpressionSpecification | string {
  if (regions.length === 0) return UNMEASURED_COLOR;
  const pairs = regions.flatMap((r) => [r.aoi_id, maturityColor(r.maturity)]);
  return ["match", ["get", "aoi_id"], ...pairs, UNMEASURED_COLOR] as unknown as maplibregl.ExpressionSpecification;
}

export function LabMaturityMap({
  regions,
  label,
}: {
  regions: readonly LabRegion[];
  label: string;
}): JSX.Element {
  const box = useRef<HTMLDivElement | null>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const latest = useRef(regions);
  useEffect(() => {
    latest.current = regions;
  });

  useEffect(() => {
    if (!box.current) return;
    if (config.demo) assicuraPmtiles();
    const m = new maplibregl.Map({
      container: box.current,
      style: {
        version: 8,
        sources: {
          osm: BASEMAP_SOURCE,
          [SOURCE]: {
            type: "vector",
            tiles: [urlTile(config.tileservUrl, "public.v_region_tiles", "?properties=aoi_id,name")],
            minzoom: 0,
            maxzoom: 8,
          },
        },
        layers: [
          BASEMAP_LAYER,
          {
            id: LAYER,
            type: "fill",
            source: SOURCE,
            "source-layer": "public.v_region_tiles",
            paint: {
              "fill-color": fillColor(latest.current),
              "fill-opacity": 0.85,
              "fill-outline-color": "#0a0e13",
            },
          },
        ],
      },
      bounds: ITALIA,
      fitBoundsOptions: { padding: 8 },
      attributionControl: { compact: true },
    });
    const ridimensiona = new ResizeObserver(() => {
      m.resize();
      m.fitBounds(ITALIA, { padding: 8, animate: false });
    });
    ridimensiona.observe(box.current);
    map.current = m;
    return () => {
      ridimensiona.disconnect();
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    if (m?.getLayer(LAYER)) m.setPaintProperty(LAYER, "fill-color", fillColor(regions));
  }, [regions]);

  return <div ref={box} className="lab-map" role="img" aria-label={label} />;
}
