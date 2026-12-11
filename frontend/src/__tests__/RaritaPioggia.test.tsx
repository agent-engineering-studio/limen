// La rarità della pioggia caduta (#848): un livello che legge il tempo di
// ritorno che il giro orario dell'alluvione già calcola dal radar DPC, servito
// da `rain_rarity_at` (migrazione 136). Dove il numero manca la cella è
// «non misurata», in grigio, mai la classe «ordinaria».

import { fireEvent, render, screen } from "../test-utils";
import { describe, expect, it, vi } from "vitest";

import OverlayControl from "../components/OverlayControl";
import { costruisciCatalogo } from "../lib/catalogo-livelli";
import {
  CLASSI_RARITA,
  coloreRarita,
  OVERLAYS,
  schedaOverlay,
  testoOverlay,
} from "../lib/overlays";
import { COLORE_IGNOTO } from "../lib/risk-colors";

const rarita = OVERLAYS.find((o) => o.id === "rarita")!;

describe("rarità della pioggia", () => {
  it("si accende e si spegne dal pannello, sotto Allagamenti", () => {
    const onToggle = vi.fn();
    const { rerender } = render(<OverlayControl attivi={new Set()} onToggle={onToggle} />);
    const casella = screen.getByLabelText(/Rarità della pioggia/) as HTMLInputElement;
    expect(casella.checked).toBe(false);
    fireEvent.click(casella);
    expect(onToggle).toHaveBeenCalledWith("rarita");
    rerender(<OverlayControl attivi={new Set(["rarita"])} onToggle={onToggle} />);
    expect((screen.getByLabelText(/Rarità della pioggia/) as HTMLInputElement).checked).toBe(true);
    expect(rarita.gruppo).toBe("flood");
  });

  it("accesa, la legenda dice ogni classe a parole, «non misurato» compreso", () => {
    render(<OverlayControl attivi={new Set(["rarita"])} onToggle={() => undefined} />);
    expect(screen.getByText(/meno di 2 anni \(ordinaria\)/)).toBeInTheDocument();
    expect(screen.getByText(/20 anni e oltre/)).toBeInTheDocument();
    expect(screen.getAllByText(/non misurato/).length).toBeGreaterThan(0);
  });

  it("le classi hanno etichette e colori distinti, e il grigio è solo dell'ignoto", () => {
    const colori = CLASSI_RARITA.map((c) => c.colore);
    expect(new Set(colori).size).toBe(colori.length);
    expect(colori).not.toContain(COLORE_IGNOTO);
    expect(rarita.classi?.at(-1)).toEqual({ colore: COLORE_IGNOTO, label: "non misurato" });
    const en = testoOverlay(rarita, "en");
    expect(en.label).toMatch(/Rarity of the rain/);
    expect(en.classi.map((c) => c.label)).toContain("not measured");
    expect(en.classi).toHaveLength(rarita.classi!.length);
  });

  it("una cella non misurata è grigia, prima di guardare gli anni", () => {
    const espr = coloreRarita();
    expect(espr[0]).toBe("case");
    expect(espr[1]).toEqual(["==", ["get", "measured"], false]);
    expect(espr[2]).toBe(COLORE_IGNOTO);
    const step = espr[3] as unknown[];
    expect(step.slice(0, 3)).toEqual(["step", ["get", "years"], CLASSI_RARITA[0]!.colore]);
    expect(step.slice(3)).toEqual(CLASSI_RARITA.slice(1).flatMap((c) => [c.da, c.colore]));
  });

  it("ha la sua scheda: unità, risoluzione, CRS, e uno zoom minimo", () => {
    expect(schedaOverlay(rarita, "it")).toEqual({
      unita: "anni (tempo di ritorno, tetto 50)",
      risoluzione: "cella 1 km",
      crs: "EPSG:3857",
    });
    expect(schedaOverlay(rarita, "en").unita).toBe("years (return period, cap 50)");
    expect(rarita.minzoom).toBe(7);
  });

  it("sta nel catalogo dei livelli, con la salute del radar DPC", () => {
    const voci = costruisciCatalogo({
      copertura: null,
      salute: [],
      pericoli: ["landslide", "flood", "wildfire"],
      motivoSenzaRilievo: null,
      lingua: "it",
    });
    const voce = voci.find((v) => v.id === "overlay-rarita");
    expect(voce).toBeDefined();
    expect(voce?.azione).toEqual({ tipo: "overlay", id: "rarita" });
    expect(voce?.pericoli).toEqual(["flood"]);
    expect(voce?.scheda?.risoluzione).toBe("cella 1 km");
  });

  it("la mappa chiede le tile a rain_rarity_at e disegna lo stesso colore", async () => {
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
    const sorgente = stile.sources["ovl-rarita"];
    expect(sorgente?.tiles?.[0]).toMatch(/public\.rain_rarity_at\/\{z\}\/\{x\}\/\{y\}\.pbf$/);
    expect(sorgente).toMatchObject({ minzoom: 7, maxzoom: 14 });
    const livello = stile.layers.find((l) => l.id === "ovl-rarita-fill");
    expect(livello?.minzoom).toBe(7);
    expect(livello?.paint?.["fill-color"]).toEqual(coloreRarita());
  });
});
