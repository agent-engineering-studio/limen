import * as maplibregl from "maplibre-gl";
import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import RiskMap, { type FotoMappa } from "../components/RiskMap";

type Livello = { id: string; type: string; source?: string; paint?: Record<string, unknown> };
type Stile = { sources: Record<string, { type: string; url?: string }>; layers: Livello[] };

const Finta = maplibregl.Map as unknown as {
  ultimeOpzioni: { style: Stile };
  prototype: Record<string, unknown>;
};

type Metodo = (...a: unknown[]) => unknown;

const FOTO: FotoMappa = {
  url: "http://api.test/api/satellite/images/a/optical_after.webp",
  coordinates: [
    [8.5, 45.96],
    [8.76, 45.96],
    [8.76, 45.78],
    [8.5, 45.78],
  ],
};

const RIEMPIMENTI = ["limen-region-fill", "limen-comune-fill", "limen-risk-fill"];

afterEach(() => vi.restoreAllMocks());

describe("la foto sulla mappa", () => {
  it("nasce sopra la base e sotto celle e contorni, con le celle attenuate", () => {
    render(<RiskMap foto={FOTO} />);
    const { sources, layers } = Finta.ultimeOpzioni.style;
    const ordine = layers.map((l) => l.id);
    expect(sources["limen-foto"]).toMatchObject({ type: "image", url: FOTO.url });
    expect(ordine.indexOf("limen-foto")).toBe(1);
    expect(ordine.indexOf("limen-foto")).toBeLessThan(ordine.indexOf("limen-risk-fill"));
    for (const id of RIEMPIMENTI) {
      expect(layers.find((l) => l.id === id)?.paint?.["fill-opacity"]).toBe(0.15);
    }
  });

  it("senza foto non c'è sorgente e le celle restano piene", () => {
    render(<RiskMap />);
    const { sources, layers } = Finta.ultimeOpzioni.style;
    expect(sources["limen-foto"]).toBeUndefined();
    for (const id of RIEMPIMENTI) {
      expect(layers.find((l) => l.id === id)?.paint?.["fill-opacity"]).toBe(0.7);
    }
  });

  it("si mette, si cambia e si toglie senza ricostruire la mappa", () => {
    const sorgenti = new Map<string, { updateImage: ReturnType<typeof vi.fn> }>();
    const addSource = vi.fn((id: unknown) => sorgenti.set(String(id), { updateImage: vi.fn() }));
    const addLayer = vi.fn();
    const removeLayer = vi.fn();
    const removeSource = vi.fn((id: unknown) => sorgenti.delete(String(id)));
    const setPaintProperty = vi.fn();
    const p = Finta.prototype as unknown as Record<string, Metodo>;
    Object.assign(p, { removeLayer: () => {}, removeSource: () => {} });
    const finge = (nome: string, come: Metodo) => vi.spyOn(p, nome).mockImplementation(come);
    finge("isStyleLoaded", () => true);
    finge("addSource", addSource);
    finge("addLayer", addLayer);
    finge("removeLayer", removeLayer);
    finge("removeSource", removeSource);
    finge("setPaintProperty", setPaintProperty);
    finge("getSource", (id) => sorgenti.get(String(id)));
    finge("getLayer", () => ({ type: "fill" }));

    const vista = render(<RiskMap />);
    const stile = Finta.ultimeOpzioni;
    vista.rerender(<RiskMap foto={FOTO} />);
    expect(addSource).toHaveBeenCalledWith("limen-foto", {
      type: "image",
      url: FOTO.url,
      coordinates: FOTO.coordinates,
    });
    expect(addLayer).toHaveBeenCalledWith(
      expect.objectContaining({ id: "limen-foto", type: "raster" }),
      "wms-pai-layer",
    );
    expect(setPaintProperty).toHaveBeenCalledWith("limen-risk-fill", "fill-opacity", 0.15);

    const altra = { ...FOTO, url: FOTO.url.replace("after", "before") };
    vista.rerender(<RiskMap foto={altra} />);
    expect(sorgenti.get("limen-foto")?.updateImage).toHaveBeenCalledWith({
      url: altra.url,
      coordinates: altra.coordinates,
    });

    vista.rerender(<RiskMap foto={{ ...altra, url: "http://api.test/water.webp", resampling: "nearest" }} />);
    expect(setPaintProperty).toHaveBeenCalledWith("limen-foto", "raster-resampling", "nearest");
    vista.rerender(<RiskMap foto={altra} />);
    expect(setPaintProperty).toHaveBeenCalledWith("limen-foto", "raster-resampling", "linear");

    vista.rerender(<RiskMap foto={null} />);
    expect(removeLayer).toHaveBeenCalledWith("limen-foto");
    expect(removeSource).toHaveBeenCalledWith("limen-foto");
    expect(setPaintProperty).toHaveBeenLastCalledWith("limen-risk-fill", "fill-opacity", 0.7);
    expect(Finta.ultimeOpzioni).toBe(stile);
  });

  it("l'acqua nasce senza sfumare i colori delle classi, le foto no", () => {
    const paint = () =>
      Finta.ultimeOpzioni.style.layers.find((l) => l.id === "limen-foto")?.paint;
    render(<RiskMap foto={{ ...FOTO, resampling: "nearest" }} />);
    expect(paint()).toEqual({ "raster-resampling": "nearest" });
    expect(Finta.ultimeOpzioni.style.sources["limen-foto"]).toEqual({
      type: "image",
      url: FOTO.url,
      coordinates: FOTO.coordinates,
    });
    render(<RiskMap foto={FOTO} />);
    expect(paint()).toEqual({ "raster-resampling": "linear" });
  });

  it("un errore della sua sorgente avvisa chi l'ha chiesta", () => {
    const gestori: Record<string, (e: unknown) => void> = {};
    const p = Finta.prototype as unknown as Record<string, Metodo>;
    vi.spyOn(p, "on").mockImplementation(function (this: unknown, ...a: unknown[]) {
      if (a[0] === "error") gestori["error"] = a[1] as (e: unknown) => void;
      return this;
    });
    const errore = vi.fn();
    render(<RiskMap foto={FOTO} onErroreFoto={errore} />);
    gestori["error"]?.({ sourceId: "limen-foto" });
    expect(errore).toHaveBeenCalledWith(FOTO.url);
  });
});
