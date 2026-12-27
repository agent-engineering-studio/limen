import { afterEach, describe, expect, it } from "vitest";

import { MENU_PUBBLICO, pageFromHash, vociAttive } from "../lib/navigation";
import {
  MAX_PINS,
  STORAGE_KEY,
  boundaryPath,
  buildCsv,
  buildGeoJson,
  buildProvenance,
  csvCell,
  hazardSummaries,
  loadPins,
  parseIstatList,
  pinComune,
  shareHash,
  viewFromHash,
} from "../lib/workspace";
import { comune, evento } from "./fixtures-workspace";

const provenienza = () =>
  buildProvenance({
    lingua: "it",
    now: new Date("2026-12-08T10:00:00Z"),
    modelVersions: { landslide: "limen-deterministic-v1.1", flood: "flood-v1.4.0" },
    engine: "deterministic",
    weatherModel: "ecmwf_ifs025",
  });

afterEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, "", "#/");
});

describe("il workspace: rotta e stato", () => {
  it("ha la sua rotta in Analisi, con il dossier come sotto-rotta", () => {
    expect(pageFromHash("#/workspace")).toBe("workspace");
    expect(pageFromHash("#/workspace?comuni=072006")).toBe("workspace");
    expect(pageFromHash("#/workspace/dossier/072006")).toBe("workspace");
    expect(vociAttive(MENU_PUBBLICO, "workspace")[0]).toBe("analysis");
    expect(viewFromHash("#/workspace/dossier/072006")).toEqual({ kind: "dossier", istat: "072006" });
    expect(viewFromHash("#/workspace")).toEqual({ kind: "list", shared: null });
    expect(viewFromHash("#/workspace?comuni=072006,071024")).toEqual({
      kind: "list",
      shared: ["072006", "071024"],
    });
  });

  it("il link accetta solo codici ISTAT, senza doppioni e fino al tetto", () => {
    expect(parseIstatList("072006, x, 072006,<b>,07100")).toEqual(["072006"]);
    const tanti = Array.from({ length: MAX_PINS + 5 }, (_, i) => String(100000 + i)).join(",");
    expect(parseIstatList(tanti)).toHaveLength(MAX_PINS);
    expect(shareHash(["072006", "071024"])).toBe("#/workspace?comuni=072006,071024");
    expect(shareHash([])).toBe("#/workspace");
  });

  it("i fissati stanno nel localStorage e non superano il tetto", () => {
    expect(pinComune("072006")).toEqual(["072006"]);
    expect(pinComune("072006")).toEqual(["072006"]);
    expect(pinComune("abc")).toEqual(["072006"]);
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("072006");
    expect(loadPins()).toEqual(["072006"]);
  });
});

describe("il workspace: contenuto ed export", () => {
  it("un pericolo non misurato non ha classe, e il picco assente non è «Basso»", () => {
    const righe = hazardSummaries(comune());
    const flood = righe.find((r) => r.hazard === "flood")!;
    expect(flood.measured).toBe(false);
    expect(flood.class).toBeNull();
    expect(flood.score).toBeNull();
    expect(righe.find((r) => r.hazard === "landslide")!.forecastClass).toBe("High");
    expect(righe.find((r) => r.hazard === "wildfire")!.forecastClass).toBeNull();
  });

  it("una cella CSV non diventa mai una formula", () => {
    expect(csvCell("=HYPERLINK(\"x\")")).toBe("\"'=HYPERLINK(\"\"x\"\")\"");
    expect(csvCell("+39")).toBe("'+39");
    expect(csvCell("-1")).toBe("'-1");
    expect(csvCell("@SUM(A1)")).toBe("'@SUM(A1)");
    expect(csvCell(-0.5)).toBe("-0.5");
    expect(csvCell("a,b")).toBe('"a,b"');
    expect(csvCell(null)).toBe("");
  });

  it("il CSV porta provenienza, attribuzione Copernicus e avvertenza", () => {
    const csv = buildCsv(
      [{ comune: comune({ name: "=cmd|' /C calc'!A0" }), events: [evento()] }],
      provenienza(),
    );
    const righe = csv.trimEnd().split("\r\n");
    expect(righe[0]).toBe("# format: limen-workspace/1");
    expect(csv).toContain("# generated_at: 2026-12-08T10:00:00.000Z");
    expect(csv).toContain("landslide=limen-deterministic-v1.1; flood=flood-v1.4.0; wildfire=unknown");
    expect(csv).toContain("Contiene informazioni modificate del Copernicus Emergency Management Service, 2026");
    expect(csv).toContain("Protezione Civile");
    expect(csv).toContain("ISTAT");
    const dati = righe.filter((r) => !r.startsWith("#"));
    expect(dati[0]).toMatch(/^istat_code,name,/);
    expect(dati).toHaveLength(4);
    expect(dati[1]).toBe(
      "072006,'=cmd|' /C calc'!A0,it-puglia,landslide,limen-deterministic-v1.1,true,Moderate,0.42,High,0.6,2026-12-10T12:00:00Z,1",
    );
    expect(dati[2]).toBe("072006,'=cmd|' /C calc'!A0,it-puglia,flood,flood-v1.4.0,false,,,,,,0");
  });

  it("il GeoJSON ha un punto per comune e la provenienza in metadata", () => {
    const gj = buildGeoJson([{ comune: comune(), events: [evento()] }], provenienza());
    expect(gj.type).toBe("FeatureCollection");
    expect(gj.metadata.model_versions.flood).toBe("flood-v1.4.0");
    expect(gj.metadata.disclaimer).toMatch(/non è un sistema di allertamento ufficiale/);
    const f = gj.features[0]!;
    expect(f.geometry.coordinates).toEqual([16.87, 41.12]);
    const hz = f.properties!.hazards as Record<string, { measured: boolean; class: string | null }>;
    expect(hz.flood).toMatchObject({ measured: false, class: null });
    expect((f.properties!.verified_events as unknown[]).length).toBe(1);
  });

  it("con il confine il GeoJSON porta il poligono e tiene il centroide fra le proprietà", () => {
    const geometry: GeoJSON.Polygon = {
      type: "Polygon",
      coordinates: [[[16.7, 41.0], [17.0, 41.0], [17.0, 41.2], [16.7, 41.0]]],
    };
    const gj = buildGeoJson(
      [{ comune: comune(), events: [], boundary: { geometry, tolerance_m: 30 } }],
      provenienza(),
    );
    const f = gj.features[0]!;
    expect(f.geometry).toEqual(geometry);
    expect(f.properties).toMatchObject({ centroid: [16.87, 41.12], boundary_tolerance_m: 30 });
  });

  it("la sagoma SVG sta nel riquadro e accorcia la longitudine", () => {
    const { d, width, height } = boundaryPath(
      { type: "MultiPolygon", coordinates: [[[[16.0, 41.0], [17.0, 41.0], [17.0, 42.0], [16.0, 41.0]]]] },
      100,
    );
    expect(height).toBe(100);
    expect(width).toBeCloseTo(100 * Math.cos((41.5 * Math.PI) / 180), 3);
    expect(d.startsWith("M0.0,100.0")).toBe(true);
    expect(d.endsWith("Z")).toBe(true);
  });
});
