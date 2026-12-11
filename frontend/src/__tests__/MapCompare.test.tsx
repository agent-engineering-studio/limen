import { fireEvent, render, screen, waitFor } from "../test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JSX } from "react";

import CompareMaps from "../components/CompareMaps";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import {
  defaultCompare,
  linkCameras,
  parseCompare,
  parseOffset,
  sameCamera,
  serializeCompare,
  type Camera,
  type SyncableMap,
} from "../lib/map-compare";
import { hashDaStato, MapStateProvider, STATO_INIZIALE, statoDaHash, useMapState } from "../lib/map-state";
import { riskTileSource, riskTileUrl } from "../lib/risk-tiles";
import type { ForecastSchedule, HazardsResponse } from "../types";

describe("formato del link del confronto", () => {
  it("legge e riscrive i due lati", () => {
    const c = parseCompare("landslide@now|flood@+24");
    expect(c).toEqual([
      { hazard: "landslide", offset: 0 },
      { hazard: "flood", offset: 24 },
    ]);
    expect(serializeCompare(c!)).toBe("landslide@now|flood@+24");
    expect(serializeCompare(parseCompare("wildfire@-24|wildfire@+72")!)).toBe(
      "wildfire@-24|wildfire@+72",
    );
  });

  it("accetta il `+` che URLSearchParams ha letto come spazio", () => {
    expect(parseOffset(" 48")).toBe(48);
    expect(parseCompare("flood@ 24|flood@now")?.[0].offset).toBe(24);
  });

  it("scarta un confronto a metà o con momenti che non esistono", () => {
    expect(parseCompare(null)).toBeNull();
    expect(parseCompare("landslide@now")).toBeNull();
    expect(parseCompare("landslide@now|flood@+24|wildfire@now")).toBeNull();
    expect(parseCompare("landslide@now|flood@+12")).toBeNull();
    expect(parseCompare("landslide@now|meteorite@now")).toBeNull();
    expect(parseCompare("multi@now|flood@now")).toBeNull();
    expect(parseOffset("-0")).toBeNull();
    expect(parseOffset("+0")).toBeNull();
  });

  it("apre sullo stesso pericolo, adesso contro +24 h", () => {
    expect(defaultCompare("flood")).toEqual([
      { hazard: "flood", offset: 0 },
      { hazard: "flood", offset: 24 },
    ]);
    expect(defaultCompare(null)[0].hazard).toBe("landslide");
  });

  it("fa il giro dell'hash della mappa, leggibile", () => {
    const confronta = parseCompare("landslide@now|flood@+24");
    const hash = hashDaStato("#/dashboard", { ...STATO_INIZIALE, confronta }, "multi");
    expect(hash).toBe("#/dashboard?confronta=landslide@now|flood@+24");
    expect(statoDaHash(hash).confronta).toEqual(confronta);
    expect(statoDaHash("#/dashboard?confronta=boh").confronta).toBeUndefined();
  });
});

describe("sorgente delle tile, condivisa con la mappa principale", () => {
  it("passato con risk_at e hours_ago, previsione con forecast_at", () => {
    const passato = riskTileSource("landslide", false, -24);
    expect(riskTileUrl("http://t/", passato)).toBe(
      "http://t/public.risk_at/{z}/{x}/{y}.pbf?hours_ago=24&p_hazard=landslide",
    );
    expect(passato.sourceLayer).toBe("public.v_risk_tiles");
    const futuro = riskTileSource("flood", false, 48);
    expect(riskTileUrl("http://t", futuro)).toBe(
      "http://t/public.forecast_at/{z}/{x}/{y}.pbf?p_horizon=48&p_hazard=flood",
    );
    expect(futuro.sourceLayer).toBe("public.v_forecast_tiles");
    expect(futuro.copernicus).toBe(true);
  });

  it("adesso: la vista per le frane, risk_at per gli altri", () => {
    expect(riskTileSource("landslide", false, 0).tileLayer).toBe("public.v_risk_tiles");
    expect(riskTileSource("landslide", false, 0).copernicus).toBe(false);
    expect(riskTileSource("wildfire", false, 0).tileQuery).toBe("?p_hazard=wildfire");
    expect(riskTileSource("wildfire", true, 0).classAttribute).toBe("worst_level");
  });
});

/** Una mappa finta con gli eventi sincroni, come MapLibre per `jumpTo`. */
class MappaFinta implements SyncableMap {
  camera: Camera = { center: [12, 42], zoom: 6, bearing: 0 };
  salti = 0;
  private ascolta = new Set<() => void>();
  on(_t: "move", fn: () => void): this {
    this.ascolta.add(fn);
    return this;
  }
  off(_t: "move", fn: () => void): this {
    this.ascolta.delete(fn);
    return this;
  }
  getCenter(): { lng: number; lat: number } {
    return { lng: this.camera.center[0], lat: this.camera.center[1] };
  }
  getZoom(): number {
    return this.camera.zoom;
  }
  getBearing(): number {
    return this.camera.bearing;
  }
  jumpTo(c: Camera): this {
    this.salti += 1;
    this.camera = { ...c };
    this.ascolta.forEach((f) => f());
    return this;
  }
  /** Un gesto dell'utente: cambia la camera ed emette `move`. */
  muovi(c: Camera): void {
    this.camera = c;
    this.ascolta.forEach((f) => f());
  }
}

describe("aggancio delle camere", () => {
  it("segue nei due sensi senza rimbalzare", () => {
    const a = new MappaFinta();
    const b = new MappaFinta();
    const slega = linkCameras(a, b);
    a.muovi({ center: [16, 40.5], zoom: 9, bearing: 10 });
    expect(b.camera).toEqual({ center: [16, 40.5], zoom: 9, bearing: 10 });
    expect(b.salti).toBe(1);
    expect(a.salti).toBe(0);
    b.muovi({ center: [15, 41], zoom: 10, bearing: 0 });
    expect(a.camera).toEqual({ center: [15, 41], zoom: 10, bearing: 0 });
    expect(a.salti).toBe(1);
    expect(b.salti).toBe(1);
    slega();
    a.muovi({ center: [9, 45], zoom: 7, bearing: 0 });
    expect(b.camera.center).toEqual([15, 41]);
  });

  it("non salta quando le camere sono già uguali", () => {
    const a = new MappaFinta();
    const b = new MappaFinta();
    linkCameras(a, b);
    a.muovi({ ...a.camera });
    expect(b.salti).toBe(0);
    expect(sameCamera(a.camera, b.camera)).toBe(true);
  });
});

const TRE: HazardsResponse = {
  items: [
    { hazard: "landslide", label_it: "Frana" },
    { hazard: "flood", label_it: "Alluvione" },
    { hazard: "wildfire", label_it: "Incendio" },
  ],
  default: "landslide",
};

function Sonda(): JSX.Element {
  const { confronta } = useMapState();
  return <output data-testid="sonda">{confronta ? serializeCompare(confronta) : "-"}</output>;
}

function ConConfronto(): JSX.Element | null {
  const { confronta } = useMapState();
  return confronta ? <CompareMaps confronto={confronta} /> : null;
}

describe("CompareMaps", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(TRE);
    vi.spyOn(defaultApiClient, "getLegend").mockRejectedValue(new Error("offline"));
    vi.spyOn(defaultApiClient, "getForecastSchedule").mockRejectedValue(new Error("offline"));
    window.location.hash = "#/dashboard?confronta=landslide@now|flood@+24";
  });
  afterEach(() => {
    window.location.hash = "";
  });

  it("disegna due mappe con le loro sorgenti, legende e attribuzione", async () => {
    render(
      <HazardProvider>
        <MapStateProvider>
          <ConConfronto />
          <Sonda />
        </MapStateProvider>
      </HazardProvider>,
    );
    expect(screen.getByRole("region", { name: "Confronto fra due mappe affiancate" })).toBeInTheDocument();
    expect(screen.getByTestId("confronto-mappa-0").dataset["tileUrl"]).toContain("public.v_risk_tiles");
    expect(screen.getByTestId("confronto-mappa-1").dataset["tileUrl"]).toContain(
      "public.forecast_at/{z}/{x}/{y}.pbf?p_horizon=24&p_hazard=flood",
    );
    // La legenda dice classi e fasce, non solo colori.
    expect(screen.getAllByText("0.00-0.15").length).toBeGreaterThan(0);
    // L'alluvione porta l'attribuzione Copernicus, la frana no.
    expect(
      screen.getAllByText(/Copernicus Emergency Management Service/),
    ).toHaveLength(1);

    const momenti = screen.getAllByLabelText("Momento");
    fireEvent.change(momenti[0] as HTMLElement, { target: { value: "-24" } });
    await waitFor(() =>
      expect(screen.getByTestId("sonda")).toHaveTextContent("landslide@-24|flood@+24"),
    );
    expect(screen.getByTestId("confronto-mappa-0").dataset["tileUrl"]).toContain("hours_ago=24");

    fireEvent.click(screen.getByRole("button", { name: "Chiudi il confronto" }));
    await waitFor(() => expect(screen.getByTestId("sonda")).toHaveTextContent("-"));
  });

  it("non fa passare per tranquilla una previsione che non c'è", async () => {
    const t = new Date().toISOString();
    vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue({
      cells: { next_run_at: null, last_run_by_hazard: { landslide: t } },
    } as unknown as ForecastSchedule);
    render(
      <HazardProvider>
        <MapStateProvider>
          <ConConfronto />
        </MapStateProvider>
      </HazardProvider>,
    );
    expect(
      await screen.findByText(/non c'è una corsa previsionale/),
    ).toBeInTheDocument();
    const momentoB = screen.getAllByLabelText("Momento")[1] as HTMLSelectElement;
    const piu48 = Array.from(momentoB.options).find((o) => o.value === "48");
    expect(piu48?.disabled).toBe(true);
    expect(piu48?.textContent).toContain("corsa mancante");
  });
});
