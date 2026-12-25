import { describe, expect, it } from "vitest";

import { vistaIniziale } from "../lib/env";

describe("dove si apre la mappa", () => {
  it("il sito pubblico mostra l'Italia intera, più da lontano sul telefono", () => {
    const pc = vistaIniziale(true, 1280);
    const telefono = vistaIniziale(true, 390);
    expect(pc.zoom).toBeLessThan(6);
    expect(telefono.zoom).toBeLessThan(pc.zoom);
    expect(pc.lon).toBeCloseTo(12.6);
  });

  it("l'installazione resta sulle regioni pilota", () => {
    expect(vistaIniziale(false, 1280)).toEqual({ lon: 16.6, lat: 40.5, zoom: 7 });
  });
});
