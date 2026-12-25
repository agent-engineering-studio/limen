// Dagli algoritmi alla mappa: sotto «Frane», «Allagamenti» e «Incendi» il sito
// pubblico mostra una cella vera della fotografia, presa dal manifest.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AlgoritmiPage from "../components/AlgoritmiPage";
import { cellaDaHash } from "../lib/link-cella";
import { config } from "../lib/env";
import { statoDaHash } from "../lib/map-state";
import { render, screen } from "../test-utils";

const demo = vi.hoisted(() => ({
  esempi: undefined as unknown,
  assente: false,
  letture: 0,
}));

vi.mock("../lib/demo", async (originale) => ({
  ...(await originale<typeof import("../lib/demo")>()),
  useManifest: () => {
    demo.letture += 1;
    return demo.assente ? null : { esempi: demo.esempi };
  },
}));

const FRANA = { cell_id: "it-puglia|117|52", lon: 16.1234, lat: 41.1234, score: 0.207, level: "Low" };
const acceso = (v: boolean): void => {
  (config as { demo: boolean }).demo = v;
};
const righe = (): HTMLElement[] => screen.queryAllByRole("link", { name: /Aprila sulla mappa|Open it on the map/ });

beforeEach(() => {
  acceso(true);
  demo.esempi = { landslide: FRANA };
  demo.assente = false;
  demo.letture = 0;
});
afterEach(() => acceso(false));

describe("una cella vera sotto ogni pericolo", () => {
  it("punteggio e classe nella lingua, e un link che la mappa sa leggere", () => {
    render(<AlgoritmiPage />);
    const [link] = righe();
    expect(righe()).toHaveLength(1);
    expect(link!.closest("p")!.textContent).toBe(
      "Una cella vera della fotografia: punteggio 0,21, «basso». Aprila sulla mappa",
    );
    const href = link!.getAttribute("href")!;
    expect(href.startsWith("#/dashboard?hazard=landslide&cella=it-puglia%7C117%7C52&")).toBe(true);
    expect(cellaDaHash(href)).toEqual({ cellId: FRANA.cell_id, lon: FRANA.lon, lat: FRANA.lat });
    expect(statoDaHash(href).pericolo).toBe("landslide");
    // Il posto sta anche nell'area: cambiando pericolo la mappa rinasce, e un
    // volo interrotto a metà la lasciava lontana dalla cella.
    expect(statoDaHash(href).area).toEqual({ lon: FRANA.lon, lat: FRANA.lat, zoom: 13 });
    // Sta subito sotto il titolo «Frane».
    const riga = link!.closest("p")!;
    expect(riga.previousElementSibling!.querySelector("h2")!.id).toBe("guida-frane");
  });

  it("in inglese, e per tutti e tre i pericoli", () => {
    demo.esempi = { landslide: FRANA, flood: FRANA, wildfire: { ...FRANA, level: "VeryHigh", score: 0.9 } };
    render(<AlgoritmiPage />, { lingua: "en" });
    expect(righe()).toHaveLength(3);
    expect(righe()[0]!.closest("p")!.textContent).toBe(
      'A real cell from the snapshot: score 0.21, "low". Open it on the map',
    );
    expect(righe()[2]!.closest("p")!.textContent).toContain('score 0.90, "very high"');
    expect(righe()[1]!.getAttribute("href")).toContain("hazard=flood&");
    expect(righe()[2]!.getAttribute("href")).toContain("hazard=wildfire&");
  });

  it.each([
    ["manifest assente", () => (demo.assente = true)],
    ["campo assente", () => (demo.esempi = undefined)],
    ["campo nullo", () => (demo.esempi = null)],
    ["campo non oggetto", () => (demo.esempi = "x")],
    ["pericolo assente", () => (demo.esempi = {})],
    ["voce nulla", () => (demo.esempi = { landslide: null })],
    ["id malformato", () => (demo.esempi = { landslide: { ...FRANA, cell_id: "x" } })],
    ["punteggio assente", () => (demo.esempi = { landslide: { ...FRANA, score: null } })],
    ["coordinate fuori scala", () => (demo.esempi = { landslide: { ...FRANA, lat: 200 } })],
    ["classe ignota", () => (demo.esempi = { landslide: { ...FRANA, level: "Boh" } })],
  ])("%s: nessuna riga", (_nome, prepara) => {
    prepara();
    render(<AlgoritmiPage />);
    expect(righe()).toHaveLength(0);
    expect(screen.getByRole("heading", { name: "Frane" })).toBeInTheDocument();
  });

  it("fuori dalla demo non compare e il manifest non si legge", () => {
    acceso(false);
    render(<AlgoritmiPage />);
    expect(righe()).toHaveLength(0);
    expect(demo.letture).toBe(0);
  });
});
