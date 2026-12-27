// Catalogo dei livelli (#844): «non caricato» a parole e mai vuoto, lo stesso
// stato della mappa, l'attribuzione Copernicus dove c'è l'alluvione. Le
// fixture stanno solo qui.

import type { JSX } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import LayerCataloguePage from "../components/LayerCataloguePage";
import { defaultApiClient } from "../lib/api-client";
import { costruisciCatalogo, filtraCatalogo, statoStatico } from "../lib/catalogo-livelli";
import { MapStateProvider, useMapState } from "../lib/map-state";
import { MENU_PUBBLICO, pageFromHash, vociAttive } from "../lib/navigation";
import { OVERLAYS } from "../lib/overlays";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { LayersCoverageResponse, StaticLayerCoverage } from "../types";

const ORA = new Date("2026-12-07T10:00:00Z");

function statico(extra: Partial<StaticLayerCoverage>): StaticLayerCoverage {
  return {
    id: "dtm",
    name: "pendenza (DTM)",
    purpose: "La pendenza.",
    hazards: ["landslide", "wildfire"],
    level: "essenziale",
    source: "ISPRA DTM",
    url: null,
    licence: "CC BY 4.0",
    attribution: null,
    counted: "cells",
    loaded: 300,
    regions_missing: 0,
    ...extra,
  };
}

const COPERTURA: LayersCoverageResponse = {
  generated_at: "2026-12-07T09:55:00Z",
  total_cells: 300,
  regions: 2,
  static: [
    statico({}),
    statico({ id: "idraulica", name: "pericolosità idraulica ISPRA", hazards: ["flood"], loaded: 0, regions_missing: 2 }),
    statico({ id: "iffi", name: "densità frane storiche (IFFI)", loaded: 150, regions_missing: 1 }),
    statico({ id: "firms_storico", name: "storico FIRMS", level: "avanzato", counted: "rows", loaded: 12, regions_missing: null }),
  ],
  hazards: [
    {
      hazard: "landslide",
      assessed_cells: 300,
      unmeasured_cells: 0,
      last_assessed_at: "2026-12-07T09:30:00Z",
      last_forecast_at: "2026-12-07T08:10:00Z",
    },
    {
      hazard: "flood",
      assessed_cells: 300,
      unmeasured_cells: 40,
      last_assessed_at: "2026-12-07T02:00:00Z",
      last_forecast_at: null,
    },
  ],
};

function catalogo(copertura: LayersCoverageResponse | null = COPERTURA) {
  return costruisciCatalogo({
    copertura,
    salute: [],
    pericoli: ["landslide", "flood", "wildfire"],
    motivoSenzaRilievo: "Rilievo non disponibile",
    lingua: "it",
    ora: ORA,
  });
}

describe("il catalogo", () => {
  it("elenca rischio, previsione, dati statici, ogni livello di contesto e il rilievo", () => {
    const voci = catalogo();
    const ids = voci.map((v) => v.id);
    expect(ids).toContain("rischio-flood");
    expect(ids).toContain("previsione-wildfire");
    expect(ids).toContain("statico-dtm");
    for (const o of OVERLAYS) expect(ids).toContain(`overlay-${o.id}`);
    expect(ids).toContain("rilievo");
  });

  it("dice «non caricato» per un dato a zero celle e «non so» per una copertura illeggibile", () => {
    const voci = catalogo();
    expect(voci.find((v) => v.id === "statico-idraulica")?.stato).toBe("non_caricato");
    expect(voci.find((v) => v.id === "statico-iffi")?.stato).toBe("parziale");
    expect(voci.find((v) => v.id === "statico-dtm")?.copertura).toBe("300 celle su 300");
    expect(statoStatico(statico({ loaded: null }))).toBe("ignoto");
    // Senza risposta il pericolo è «non so», non «mai valutato».
    expect(catalogo(null).find((v) => v.id === "rischio-landslide")?.stato).toBe("ignoto");
  });

  it("un pericolo mai valutato è non caricato, le celle non misurate lo rendono parziale", () => {
    const voci = catalogo();
    expect(voci.find((v) => v.id === "rischio-wildfire")?.stato).toBe("non_caricato");
    const alluvione = voci.find((v) => v.id === "rischio-flood")!;
    expect(alluvione.stato).toBe("parziale");
    expect(alluvione.copertura).toContain("40 non misurate");
    // Otto ore fa: oltre tre giri del rischio orario.
    expect(alluvione.vecchio).toBe(true);
    expect(voci.find((v) => v.id === "previsione-flood")?.stato).toBe("non_caricato");
  });

  it("separa ciò che entra nel punteggio da ciò che si guarda e basta", () => {
    const voci = catalogo();
    expect(voci.find((v) => v.id === "statico-dtm")?.nelPunteggio).toBe(true);
    expect(voci.find((v) => v.id === "statico-firms_storico")?.nelPunteggio).toBe(false);
    expect(voci.filter((v) => v.gruppo === "contesto").every((v) => !v.nelPunteggio)).toBe(true);
    const edifici = statico({ id: "edifici_sensibili", level: "consigliato", in_score: false });
    const con = catalogo({ ...COPERTURA, static: [edifici] });
    expect(con.find((v) => v.id === "statico-edifici_sensibili")?.nelPunteggio).toBe(false);
  });

  it("un dato statico che ha un livello di contesto si accende da quello", () => {
    const voci = catalogo();
    expect(voci.find((v) => v.id === "statico-iffi")?.azione).toEqual({ tipo: "overlay", id: "iffi" });
    expect(voci.find((v) => v.id === "statico-dtm")?.azione).toBeNull();
  });

  it("i PMTiles non configurati sono non caricati e senza interruttore", () => {
    const pai = catalogo().find((v) => v.id === "overlay-pai-pmtiles")!;
    expect(pai.stato).toBe("non_caricato");
    expect(pai.azione).toBeNull();
    expect(catalogo().find((v) => v.id === "rilievo")?.stato).toBe("non_caricato");
  });

  it("l'alluvione porta l'attribuzione Copernicus", () => {
    const voce = catalogo().find((v) => v.id === "rischio-flood")!;
    expect(voce.attribuzione).toContain("Copernicus Emergency Management Service");
  });

  it("la ricerca guarda nome, fonte e licenza", () => {
    const voci = catalogo();
    expect(filtraCatalogo(voci, "dtm").map((v) => v.id)).toContain("statico-dtm");
    expect(filtraCatalogo(voci, "zzz")).toEqual([]);
  });
});

describe("la rotta", () => {
  it("#/livelli apre il catalogo, nel monitoraggio", () => {
    expect(pageFromHash("#/livelli")).toBe("livelli");
    expect(vociAttive(MENU_PUBBLICO, "livelli")[0]).toBe("analysis");
  });
});

function SpiaOverlay(): JSX.Element {
  const { overlayAttivi } = useMapState();
  return <output data-testid="spia">{[...overlayAttivi].join(",")}</output>;
}

describe("la pagina", () => {
  afterEach(() => vi.restoreAllMocks());

  it("accende un livello nello stato della mappa", async () => {
    vi.spyOn(defaultApiClient, "getLayersCoverage").mockResolvedValue(COPERTURA);
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue({ sources: [], coverage: [] });
    render(
      <MapStateProvider>
        <LayerCataloguePage />
        <SpiaOverlay />
      </MapStateProvider>,
    );
    const voce = await screen.findByRole("listitem", { name: "Alluvioni osservate" });
    fireEvent.click(within(voce).getByRole("checkbox", { name: "Sulla mappa" }));
    expect(screen.getByTestId("spia").textContent).toBe("alluvioni");
    const idraulica = screen.getByRole("listitem", { name: "pericolosità idraulica ISPRA" });
    expect(within(idraulica).getByText("non caricato")).toBeInTheDocument();
    expect(screen.getAllByText(/Copernicus Emergency Management Service/).length).toBeGreaterThan(0);
  });

  it("senza API dice perché e offre di riprovare, senza svuotare l'elenco", async () => {
    vi.spyOn(defaultApiClient, "getLayersCoverage").mockRejectedValue(new Error("giù"));
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockRejectedValue(new Error("giù"));
    render(
      <MapStateProvider>
        <LayerCataloguePage />
      </MapStateProvider>,
      { lingua: "en" },
    );
    await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Observed floods" })).toBeInTheDocument();
    expect(screen.getAllByText("coverage unknown").length).toBeGreaterThan(0);
  });
});
