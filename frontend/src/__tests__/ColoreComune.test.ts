import { expression } from "@maplibre/maplibre-gl-style-spec";
import { describe, expect, it } from "vitest";
import type { HazardType } from "../types";
import { coloreComune, riskTileSource } from "../lib/risk-tiles";
import { COLORE_IGNOTO, riskColorsFor } from "../lib/risk-colors";

function colore(hazard: HazardType, multi: boolean, zoom: number, peggiore: string, classe: string, measured = true, nonMisurati?: string): string {
  const e = expression.createExpression(coloreComune(hazard, multi, 8), "fill-color");
  if (e.result === "error") throw new Error(JSON.stringify(e.value));
  return String(
    e.value.evaluate({ zoom }, {
      type: 3,
      properties: { worst_hazard: peggiore, worst_class: classe, measured, ...(nonMisurati === undefined ? {} : { unmeasured_hazards: nonMisurati }) },
    } as never),
  );
}

describe("il colore dei comuni", () => {
  it("non dipinge un incendio sotto «Rischio frana»", () => {
    expect(colore("landslide", false, 7.2, "wildfire", "Moderate")).toBe("rgba(0,0,0,0)");
    expect(colore("landslide", false, 7.2, "landslide", "Moderate")).toBe(riskColorsFor("landslide").Moderate);
  });

  it("dove si vedono le celle il comune non le tinge", () => {
    expect(colore("landslide", false, 8, "landslide", "High")).toBe("rgba(0,0,0,0)");
  });

  it("un comune mai misurato resta grigio anche sotto le celle", () => {
    expect(colore("flood", false, 9, "flood", "None", false)).toBe(COLORE_IGNOTO);
  });

  it("con tutti i pericoli resta il peggiore dei tre", () => {
    expect(colore("landslide", true, 9, "wildfire", "Moderate")).toBe(riskColorsFor("landslide").Moderate);
  });

  it("calmo sugli altri ma con le frane non misurate è grigio, non calmo", () => {
    for (const classe of ["None", "Low"]) {
      expect(colore("landslide", true, 7.2, "wildfire", classe, true, "landslide")).toBe(COLORE_IGNOTO);
      expect(colore("landslide", false, 7.2, "wildfire", classe, true, "landslide")).toBe(COLORE_IGNOTO);
    }
  });

  it("un pericolo da Moderato in su resta colorato anche se un altro non è misurato", () => {
    expect(colore("landslide", true, 7.2, "wildfire", "Moderate", true, "landslide")).toBe(
      riskColorsFor("landslide").Moderate,
    );
  });

  it("le celle della vista d'insieme non coprono il comune grigio con una classe calma", () => {
    const e = expression.createExpression(riskTileSource("landslide", true, 0).fillColor, "fill-color");
    if (e.result === "error") throw new Error(JSON.stringify(e.value));
    const cella = (worst_level: string, unmeasured_hazards: string): string =>
      String(e.value.evaluate({ zoom: 9 }, { type: 3, properties: { worst_level, unmeasured_hazards, measured: true } } as never));
    expect(cella("None", "landslide")).toBe(COLORE_IGNOTO);
    expect(cella("High", "landslide")).toBe(riskColorsFor("landslide").High);
    expect(cella("None", "")).toBe(riskColorsFor("landslide").None);
  });

  it("sotto le celle il comune senza misura del pericolo scelto è grigio, non vuoto", () => {
    expect(colore("flood", false, 9, "wildfire", "Low", true, "flood")).toBe(COLORE_IGNOTO);
  });

  it("il buco di un altro pericolo non ingrigisce quello scelto", () => {
    expect(colore("landslide", false, 7.2, "landslide", "Low", true, "flood")).toBe(riskColorsFor("landslide").Low);
  });

  it("tutto misurato resta com'era", () => {
    expect(colore("landslide", true, 7.2, "landslide", "Low", true, "")).toBe(riskColorsFor("landslide").Low);
  });
});
