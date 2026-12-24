import type { JSX } from "react";
import * as maplibre from "maplibre-gl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CompareMaps from "../components/CompareMaps";
import DivergenceMap from "../components/DivergenceMap";
import { LabMaturityMap } from "../components/lab/LabMaturityMap";
import RiskMap from "../components/RiskMap";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import { COMPARE_OFFSETS, parseCompare } from "../lib/map-compare";
import { MapStateProvider, useMapState } from "../lib/map-state";
import { motivoOverlayAssente, OVERLAYS, overlayDisponibile } from "../lib/overlays";
import { assicuraPmtiles } from "../lib/pmtiles";
import { motivoSenzaRilievo, trovaRilievo } from "../lib/rilievo";
import { riskTileSource, riskTileUrl, urlTile, ZOOM_ARCHIVI } from "../lib/risk-tiles";
import type { HazardType } from "../types";
import { act, render, screen, waitFor } from "../test-utils";

const demo = vi.hoisted(() => ({ attiva: true }));
vi.mock("../lib/env", async (importOriginal) => {
  const orig = await importOriginal<typeof import("../lib/env")>();
  return {
    ...orig,
    config: new Proxy(orig.config, {
      get: (t, k) => (k === "demo" ? demo.attiva : Reflect.get(t, k)),
    }),
  };
});

const base = (): string => new URL("data/", window.location.href).href;
const archivio = (nome: string): string => `pmtiles://${base()}tiles/${nome}.pmtiles/{z}/{x}/{y}`;
const PERICOLI: HazardType[] = ["landslide", "flood", "wildfire"];
const ASSENTI = [
  "pai",
  "iffi",
  "pai-pmtiles",
  "iffi-pmtiles",
  "idraulica",
  "alluvioni",
  "rarita",
  "fondo-valle",
  "copertura",
  "temporali",
  "stazioni",
];

interface Stile {
  style: {
    sources: Record<string, { tiles?: string[]; minzoom?: number; maxzoom?: number; url?: string }>;
    layers: { id: string; source?: string; minzoom?: number; maxzoom?: number }[];
  };
}
const ultimoStile = (): Stile =>
  (maplibre.Map as unknown as { ultimeOpzioni: Stile }).ultimeOpzioni;

async function assestato(): Promise<void> {
  await act(async () => {
    await new Promise((fatto) => setTimeout(fatto, 0));
  });
}

beforeEach(() => {
  vi.restoreAllMocks();
  demo.attiva = true;
  vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue({
    items: [{ hazard: "landslide", label_it: "Frana" }],
    default: "landslide",
  });
  vi.spyOn(defaultApiClient, "getLegend").mockRejectedValue(new Error("offline"));
  vi.spyOn(defaultApiClient, "getForecastSchedule").mockRejectedValue(new Error("offline"));
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

describe("fuori dalla demo l'indirizzo non cambia", () => {
  it("ogni sorgente di prima, carattere per carattere", () => {
    demo.attiva = false;
    const t = "http://t/";
    const prima: [string, string | undefined, string][] = [
      ["public.v_risk_tiles", "", "http://t/public.v_risk_tiles/{z}/{x}/{y}.pbf"],
      ["public.v_region_tiles", undefined, "http://t/public.v_region_tiles/{z}/{x}/{y}.pbf"],
      [
        "public.v_region_tiles",
        "?properties=aoi_id,name",
        "http://t/public.v_region_tiles/{z}/{x}/{y}.pbf?properties=aoi_id,name",
      ],
      ["public.v_comune_tiles", undefined, "http://t/public.v_comune_tiles/{z}/{x}/{y}.pbf"],
      [
        "public.flood_hazard_subdiv",
        "?properties=hazard_class",
        "http://t/public.flood_hazard_subdiv/{z}/{x}/{y}.pbf?properties=hazard_class",
      ],
      [
        "public.flood_events",
        "?properties=event_time,source",
        "http://t/public.flood_events/{z}/{x}/{y}.pbf?properties=event_time,source",
      ],
      ["public.rain_rarity_at", undefined, "http://t/public.rain_rarity_at/{z}/{x}/{y}.pbf"],
      ["public.valley_height_at", undefined, "http://t/public.valley_height_at/{z}/{x}/{y}.pbf"],
      ["public.data_coverage_at", undefined, "http://t/public.data_coverage_at/{z}/{x}/{y}.pbf"],
      [
        "public.v_dpc_allerte_oggi",
        "?properties=zona,livello",
        "http://t/public.v_dpc_allerte_oggi/{z}/{x}/{y}.pbf?properties=zona,livello",
      ],
      [
        "public.v_fire_perimeters",
        "?properties=fire_date,area_ha",
        "http://t/public.v_fire_perimeters/{z}/{x}/{y}.pbf?properties=fire_date,area_ha",
      ],
      [
        "public.v_shadow_divergence_tiles",
        undefined,
        "http://t/public.v_shadow_divergence_tiles/{z}/{x}/{y}.pbf",
      ],
    ];
    for (const [layer, query, atteso] of prima) expect(urlTile(t, layer, query)).toBe(atteso);
    const celle: [HazardType, boolean, number, string][] = [
      ["landslide", false, 0, "public.v_risk_tiles/{z}/{x}/{y}.pbf"],
      ["flood", false, 0, "public.risk_at/{z}/{x}/{y}.pbf?p_hazard=flood"],
      ["flood", false, -24, "public.risk_at/{z}/{x}/{y}.pbf?hours_ago=24&p_hazard=flood"],
      ["flood", false, 48, "public.forecast_at/{z}/{x}/{y}.pbf?p_horizon=48&p_hazard=flood"],
      ["flood", true, 48, "public.forecast_at/{z}/{x}/{y}.pbf?p_horizon=48"],
      ["flood", true, 0, "public.multi_hazard_at/{z}/{x}/{y}.pbf"],
    ];
    for (const [h, multi, ore, atteso] of celle) {
      expect(riskTileUrl("http://t", riskTileSource(h, multi, ore))).toBe(`http://t/${atteso}`);
    }
    expect(riskTileSource("landslide", false, 0).cellMinZoom).toBe(8);
    expect(COMPARE_OFFSETS.length).toBeGreaterThan(0);
    expect(overlayDisponibile(OVERLAYS.find((o) => o.id === "idraulica")!)).toBe(true);
  });
});

describe("in demo ogni vista punta al suo archivio", () => {
  it("celle per pericolo e scadenza", () => {
    const di = (h: HazardType, multi: boolean, ore: number): string =>
      riskTileUrl("http://t", riskTileSource(h, multi, ore));
    for (const h of PERICOLI) {
      for (const ore of [0, 24, 48, 72]) expect(di(h, false, ore)).toBe(archivio(`celle_${h}_${ore}`));
    }
    for (const ore of [0, 24, 48, 72]) expect(di("flood", true, ore)).toBe(archivio(`celle_multi_${ore}`));
    expect(urlTile("http://t", "public.risk_at", "?hours_ago=0&p_hazard=flood")).toBe(
      archivio("celle_flood_0"),
    );
  });

  it("le altre viste, senza query", () => {
    const viste: [string, string, string][] = [
      ["public.v_region_tiles", "?properties=aoi_id,name", "regioni"],
      ["public.v_comune_tiles", "", "comuni"],
      ["public.v_dpc_allerte_oggi", "?properties=zona,livello", "dpc"],
      ["public.v_fire_perimeters", "?properties=fire_date,area_ha", "bruciate"],
      ["public.v_shadow_divergence_tiles", "", "divergenza"],
    ];
    for (const [layer, query, nome] of viste) {
      expect(urlTile("http://t", layer, query)).toBe(archivio(nome));
    }
  });

  it("ciò che non c'è solleva un errore invece di chiedere un file", () => {
    for (const [layer, query] of [
      ["public.flood_events", ""],
      ["public.risk_at", "?hours_ago=24&p_hazard=flood"],
      ["public.risk_at", ""],
      ["public.risk_at", "?p_hazard=../x"],
      ["public.forecast_at", "?p_horizon=12"],
      ["mv_latest_risk", ""],
    ] as const) {
      expect(() => urlTile("http://t", layer, query)).toThrow(/demo/);
    }
  });

  it("le celle partono da zoom 7", () => {
    for (const ore of [0, 24]) {
      expect(riskTileSource("landslide", false, ore).cellMinZoom).toBe(7);
    }
    expect(ZOOM_ARCHIVI.celle).toEqual([7, 10]);
  });

  it("registra il protocollo pmtiles una volta sola", () => {
    const registra = vi.spyOn(maplibre, "addProtocol");
    assicuraPmtiles();
    assicuraPmtiles();
    expect(registra.mock.calls.length).toBeLessThanOrEqual(1);
  });
});

function monta(ui: JSX.Element): void {
  render(
    <HazardProvider>
      <MapStateProvider>{ui}</MapStateProvider>
    </HazardProvider>,
  );
}

describe("la mappa principale in demo", () => {
  it("legge solo archivi, senza superarne lo zoom, e non ha i livelli assenti", async () => {
    const rete = vi.spyOn(globalThis, "fetch");
    monta(<RiskMap overlayAttivi={new Set(ASSENTI)} />);
    await assestato();
    const { sources, layers } = ultimoStile().style;
    expect(sources["limen-risk"]).toMatchObject({
      tiles: [archivio("celle_landslide_0")],
      minzoom: 7,
      maxzoom: 10,
    });
    expect(sources["limen-region"]).toMatchObject({ tiles: [archivio("regioni")], maxzoom: 8 });
    expect(sources["limen-comune"]).toMatchObject({ tiles: [archivio("comuni")], maxzoom: 10 });
    expect(sources["ovl-dpc"]).toMatchObject({ tiles: [archivio("dpc")], maxzoom: 9 });
    expect(sources["ovl-bruciate"]).toMatchObject({ tiles: [archivio("bruciate")], maxzoom: 10 });
    const testo = JSON.stringify(sources);
    expect(testo).not.toContain(".pbf");
    expect(testo).not.toContain("WMS");
    for (const id of [
      "wms-pai",
      "wms-iffi",
      "ovl-idraulica",
      "ovl-alluvioni",
      "ovl-rarita",
      "ovl-fondo-valle",
      "ovl-copertura",
      "ovl-temporali",
      "ovl-stazioni",
      "limen-dem",
    ]) {
      expect(sources).not.toHaveProperty(id);
    }
    for (const l of layers) {
      if (l.source) expect(sources).toHaveProperty(l.source);
    }
    // Il livello delle celle resta visibile oltre lo zoom dell'archivio.
    expect(layers.find((l) => l.id === "limen-risk-fill")?.maxzoom).toBeUndefined();
    expect(rete).not.toHaveBeenCalled();
  });

  it("temporali e stazioni non si chiedono nemmeno a livello acceso", async () => {
    const carte = maplibre.Map.prototype as unknown as {
      once: (tipo: string, fn: () => void) => unknown;
      getSource: (id: string) => unknown;
    };
    const caricamenti: (() => void)[] = [];
    vi.spyOn(carte, "once").mockImplementation(function (this: unknown, tipo, fn) {
      if (tipo === "load") caricamenti.push(fn);
      return this;
    });
    const setData = vi.fn();
    vi.spyOn(carte, "getSource").mockReturnValue({ setData });
    monta(<RiskMap overlayAttivi={new Set(["temporali", "stazioni"])} />);
    await assestato();
    expect(caricamenti.length).toBeGreaterThan(0);
    setData.mockClear();
    for (const carica of caricamenti) carica();
    expect(setData).not.toHaveBeenCalled();
  });

  it("se l'archivio delle celle manca compare l'avviso", async () => {
    const su = new Map<string, (e: unknown) => void>();
    const mappaFinta = maplibre.Map.prototype as unknown as {
      on: (tipo: string, a: unknown) => unknown;
    };
    vi.spyOn(mappaFinta, "on").mockImplementation(function (this: unknown, tipo, a) {
      if (typeof a === "function") su.set(tipo, a as (e: unknown) => void);
      return this;
    });
    monta(<RiskMap />);
    await assestato();
    act(() => su.get("error")?.({ sourceId: "limen-risk", error: new Error("Bad response code: 404") }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("non è disponibile"));
  });
});

describe("le altre mappe in demo", () => {
  it("il confronto non offre le ore passate e un link che le ha apre l'adesso", async () => {
    window.history.replaceState(null, "", "/#/dashboard?confronta=landslide@-24|flood@+24");
    function ConConfronto(): JSX.Element | null {
      const { confronta } = useMapState();
      return confronta ? <CompareMaps confronto={confronta} /> : null;
    }
    expect(parseCompare("landslide@-24|flood@+24")).toEqual([
      { hazard: "landslide", offset: 0 },
      { hazard: "flood", offset: 24 },
    ]);
    expect(COMPARE_OFFSETS).toEqual([0, 24, 48, 72]);
    monta(<ConConfronto />);
    await assestato();
    const momento = screen.getAllByLabelText("Momento")[0] as HTMLSelectElement;
    expect(Array.from(momento.options, (o) => o.value)).toEqual(["0", "24", "48", "72"]);
    expect(momento.value).toBe("0");
    expect(screen.getByTestId("confronto-mappa-0").dataset["tileUrl"]).toBe(
      archivio("celle_landslide_0"),
    );
    expect(ultimoStile().style.sources["limen-risk"]).toMatchObject({ minzoom: 7, maxzoom: 10 });
  });

  it("divergenza e maturità del laboratorio", () => {
    render(<DivergenceMap />);
    expect(ultimoStile().style.sources["limen-divergence"]).toMatchObject({
      tiles: [archivio("divergenza")],
      minzoom: 7,
      maxzoom: 10,
    });
    render(<LabMaturityMap regions={[]} label="regioni" />);
    expect(ultimoStile().style.sources["lab-regioni"]).toMatchObject({
      tiles: [archivio("regioni")],
      maxzoom: 8,
    });
  });
});

describe("in demo un livello assente è spento con il motivo", () => {
  it("IT ed EN, e gli altri restano", () => {
    for (const o of OVERLAYS) {
      const assente = ASSENTI.includes(o.id);
      expect([o.id, overlayDisponibile(o)]).toEqual([o.id, !assente]);
      expect(motivoOverlayAssente(o, "it")).toBe(
        assente ? "Non incluso nella demo: disponibile installando Limen" : null,
      );
      expect(motivoOverlayAssente(o, "en")).toBe(
        assente ? "Not included in the demo: available by installing Limen" : null,
      );
    }
  });

  it("il rilievo pure, senza cercare le tile", async () => {
    const rete = vi.spyOn(globalThis, "fetch");
    await trovaRilievo();
    expect(rete).not.toHaveBeenCalled();
    expect(motivoSenzaRilievo("it", "http://x/dem.pmtiles", () => true)).toBe(
      "Non incluso nella demo: disponibile installando Limen",
    );
  });
});
