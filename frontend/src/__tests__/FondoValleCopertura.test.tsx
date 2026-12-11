// Quota sul fondo valle e qualità della copertura (#848): due livelli per
// cella serviti da `valley_height_at` e `data_coverage_at` (migrazione 137).
// La quota mancante è «non calcolato», in grigio, mai «fondo valle»; la
// copertura dice a parole quanti dati ha la cella.

import { fireEvent, render, screen } from "../test-utils";
import { describe, expect, it, vi } from "vitest";

import OverlayControl from "../components/OverlayControl";
import { costruisciCatalogo } from "../lib/catalogo-livelli";
import {
  CLASSI_COPERTURA,
  CLASSI_FONDO_VALLE,
  coloreCopertura,
  coloreFondoValle,
  OVERLAYS,
  schedaOverlay,
  testoOverlay,
} from "../lib/overlays";
import { COLORE_IGNOTO } from "../lib/risk-colors";

const fondo = OVERLAYS.find((o) => o.id === "fondo-valle")!;
const copertura = OVERLAYS.find((o) => o.id === "copertura")!;

describe("quota sul fondo valle", () => {
  it("si accende dal pannello, sotto Allagamenti, con la legenda a parole", () => {
    const onToggle = vi.fn();
    const { rerender } = render(<OverlayControl attivi={new Set()} onToggle={onToggle} />);
    fireEvent.click(screen.getByLabelText(/Quota sul fondo valle/));
    expect(onToggle).toHaveBeenCalledWith("fondo-valle");
    expect(fondo.gruppo).toBe("flood");
    rerender(<OverlayControl attivi={new Set(["fondo-valle"])} onToggle={onToggle} />);
    expect(screen.getByText(/meno di 5 m \(fondo valle\)/)).toBeInTheDocument();
    expect(screen.getByText(/non calcolato/)).toBeInTheDocument();
  });

  it("dice di essere un'approssimazione dell'HAND, in italiano e in inglese", () => {
    expect(fondo.label).toMatch(/≈ HAND/);
    const en = testoOverlay(fondo, "en");
    expect(en.label).toMatch(/≈ HAND/);
    expect(en.classi.map((c) => c.label)).toContain("not computed");
    expect(en.classi).toHaveLength(fondo.classi!.length);
  });

  it("una cella senza quota è grigia, prima di guardare i metri", () => {
    const colori = CLASSI_FONDO_VALLE.map((c) => c.colore);
    expect(new Set(colori).size).toBe(colori.length);
    expect(colori).not.toContain(COLORE_IGNOTO);
    const espr = coloreFondoValle();
    expect(espr.slice(0, 3)).toEqual(["case", ["==", ["get", "measured"], false], COLORE_IGNOTO]);
    const step = espr[3] as unknown[];
    expect(step.slice(0, 3)).toEqual(["step", ["get", "height_m"], CLASSI_FONDO_VALLE[0]!.colore]);
    expect(step.slice(3)).toEqual(CLASSI_FONDO_VALLE.slice(1).flatMap((c) => [c.da, c.colore]));
  });

  it("ha scheda, zoom minimo e la copertura del dato del catalogo", () => {
    expect(schedaOverlay(fondo, "it")).toEqual({
      unita: "metri sopra il fondo valle",
      risoluzione: "cella 1 km",
      crs: "EPSG:3857",
    });
    expect(fondo.minzoom).toBe(8);
    expect(fondo.dato).toBe("quota_sul_fondo");
  });
});

describe("qualità della copertura dei dati", () => {
  it("sta in un gruppo suo e la legenda dice ogni classe a parole", () => {
    render(<OverlayControl attivi={new Set(["copertura"])} onToggle={() => undefined} />);
    expect(screen.getByText("Dati di Limen, per cella")).toBeInTheDocument();
    expect(screen.getByText("nessun dato")).toBeInTheDocument();
    expect(screen.getByText("tutti i dati")).toBeInTheDocument();
    expect(copertura.gruppo).toBe("dati");
  });

  it("il colore viene dalla quota, con classi distinte e mai il grigio dell'ignoto", () => {
    const colori = CLASSI_COPERTURA.map((c) => c.colore);
    expect(new Set(colori).size).toBe(colori.length);
    expect(colori).not.toContain(COLORE_IGNOTO);
    const espr = coloreCopertura();
    expect(espr.slice(0, 3)).toEqual(["step", ["get", "share"], CLASSI_COPERTURA[0]!.colore]);
    expect(espr.slice(3)).toEqual(CLASSI_COPERTURA.slice(1).flatMap((c) => [c.da, c.colore]));
    expect(testoOverlay(copertura, "en").classi.map((c) => c.label)).toEqual(
      CLASSI_COPERTURA.map((c) => c.en),
    );
  });

  it("entrambi stanno nel catalogo dei livelli", () => {
    const voci = costruisciCatalogo({
      copertura: null,
      salute: [],
      pericoli: ["landslide", "flood", "wildfire"],
      motivoSenzaRilievo: null,
      lingua: "it",
    });
    expect(voci.find((v) => v.id === "overlay-fondo-valle")?.pericoli).toEqual(["flood"]);
    const voce = voci.find((v) => v.id === "overlay-copertura");
    expect(voce?.azione).toEqual({ tipo: "overlay", id: "copertura" });
    expect(voce?.scheda?.unita).toBe("quota dei dati presenti (0–1)");
  });

  it("la mappa chiede le tile alle due funzioni e disegna gli stessi colori", async () => {
    const maplibre = await import("maplibre-gl");
    const { default: RiskMap } = await import("../components/RiskMap");
    render(<RiskMap />);
    const stile = (
      maplibre.Map as unknown as {
        ultimeOpzioni: {
          style: {
            sources: Record<string, { tiles?: string[]; minzoom?: number; maxzoom?: number }>;
            layers: { id: string; minzoom?: number; paint?: Record<string, unknown> }[];
          };
        };
      }
    ).ultimeOpzioni.style;
    expect(stile.sources["ovl-fondo-valle"]?.tiles?.[0]).toMatch(
      /public\.valley_height_at\/\{z\}\/\{x\}\/\{y\}\.pbf$/,
    );
    expect(stile.sources["ovl-copertura"]?.tiles?.[0]).toMatch(
      /public\.data_coverage_at\/\{z\}\/\{x\}\/\{y\}\.pbf$/,
    );
    expect(stile.sources["ovl-copertura"]).toMatchObject({ minzoom: 8, maxzoom: 14 });
    const f = stile.layers.find((l) => l.id === "ovl-fondo-valle-fill");
    expect(f?.minzoom).toBe(8);
    expect(f?.paint?.["fill-color"]).toEqual(coloreFondoValle());
    const c = stile.layers.find((l) => l.id === "ovl-copertura-fill");
    expect(c?.paint?.["fill-color"]).toEqual(coloreCopertura());
  });
});
