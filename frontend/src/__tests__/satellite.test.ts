import { describe, expect, it, vi } from "vitest";

import { ApiClient } from "../lib/api-client";
import { creaFetchDemo } from "../lib/demo-fetch";
import { angoliDi, primaImmagine, urlImmagine } from "../lib/satellite";
import { assente, presente, RISPOSTA, SANGIANO } from "./fixtures-satellite";

describe("foto satellitari: le funzioni pure", () => {
  it("indirizza le immagini all'API, o ai dati della demo, mai a Copernicus", () => {
    const api = urlImmagine(SANGIANO.id, "radar_after.webp", false);
    const demo = urlImmagine(SANGIANO.id, "radar_after.webp", true);
    expect(api).toBe(
      "http://localhost:8080/api/satellite/images/20261225-012120-wildfire/radar_after.webp",
    );
    expect(demo).toBe(
      `${window.location.origin}/data/satellite/20261225-012120-wildfire/radar_after.webp`,
    );
    for (const u of [api, demo]) expect(u).not.toMatch(/copernicus|sentinel-?hub|dataspace/i);
  });

  it("mette gli angoli in senso orario da in alto a sinistra", () => {
    expect(angoliDi([8.5, 45.78, 8.76, 45.96])).toEqual([
      [8.5, 45.96],
      [8.76, 45.96],
      [8.76, 45.78],
      [8.5, 45.78],
    ]);
  });

  it("mostra per prima l'ottica dopo, poi radar dopo, ottica prima, radar prima", () => {
    const tutte = [
      presente("optical", "before"),
      presente("optical", "after"),
      presente("radar", "before"),
      presente("radar", "after"),
    ];
    const scelta = (images: typeof tutte) => {
      const i = primaImmagine({ ...SANGIANO, images });
      return i && `${i.kind} ${i.moment}`;
    };
    expect(scelta(tutte)).toBe("optical after");
    tutte[1] = assente("optical", "after", "cloudy");
    expect(scelta(tutte)).toBe("radar after");
    tutte[3] = assente("radar", "after", "not_yet");
    expect(scelta(tutte)).toBe("optical before");
    tutte[0] = assente("optical", "before", "cloudy");
    expect(scelta(tutte)).toBe("radar before");
    tutte[2] = assente("radar", "before", "failed");
    expect(scelta(tutte)).toBeNull();
  });
});

describe("foto satellitari nella demo", () => {
  it("legge l'elenco da data/api/satellite_images.json", async () => {
    const scarica = vi.fn(
      async (_url: RequestInfo | URL) => new Response(JSON.stringify(RISPOSTA)),
    );
    const api = new ApiClient({ fetchImpl: creaFetchDemo("https://sito.test/data/", scarica) });
    await expect(api.getSatelliteImages()).resolves.toEqual(RISPOSTA);
    expect(String(scarica.mock.calls[0]?.[0])).toBe(
      "https://sito.test/data/api/satellite_images.json",
    );
  });

  it("una fotografia più vecchia, senza il file, risponde 404", async () => {
    const scarica = async () => new Response("<html>", { status: 404 });
    const api = new ApiClient({ fetchImpl: creaFetchDemo("https://sito.test/data/", scarica) });
    await expect(api.getSatelliteImages()).rejects.toMatchObject({ status: 404 });
  });
});
