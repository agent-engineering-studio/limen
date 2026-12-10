import { afterEach, describe, expect, it, vi } from "vitest";

import CoperturaDati from "../components/CoperturaDati";
import { defaultApiClient } from "../lib/api-client";
import { render, screen, within } from "../test-utils";
import type { ComuneLayerCoverage, ComuneLayersCoverageResponse } from "../types";

function livello(over: Partial<ComuneLayerCoverage>): ComuneLayerCoverage {
  return {
    id: "dtm",
    name: "pendenza (DTM)",
    hazards: ["landslide"],
    level: "essenziale",
    source: "IRPI-CNR",
    coverage: 0.75,
    version: "abcdef123456",
    loaded_at: "2026-11-20T10:00:00Z",
    ...over,
  };
}

function risposta(layers: ComuneLayerCoverage[]): ComuneLayersCoverageResponse {
  return {
    generated_at: "2026-12-08T09:00:00Z",
    istat_code: "076063",
    name: "Potenza",
    aoi_id: "it-basilicata",
    cells: 200,
    layers,
  };
}

afterEach(() => vi.restoreAllMocks());

describe("CoperturaDati", () => {
  it("mostra quota e data per ogni dato", async () => {
    vi.spyOn(defaultApiClient, "getComuneLayersCoverage").mockResolvedValue(
      risposta([livello({})]),
    );
    render(<CoperturaDati istat="076063" />);
    const riga = (await screen.findByText("pendenza (DTM)")).closest("tr");
    expect(riga).not.toBeNull();
    const celle = within(riga as HTMLElement);
    expect(celle.getByText(/75\s?%/)).toBeInTheDocument();
    expect(celle.getByText(/2026/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Copertura dei dati" })).toBeInTheDocument();
  });

  it("scrive «non disponibile» per ciò che non si sa, mai 0 %", async () => {
    vi.spyOn(defaultApiClient, "getComuneLayersCoverage").mockResolvedValue(
      risposta([livello({ id: "corine", name: "CORINE", coverage: null, loaded_at: null, version: null })]),
    );
    render(<CoperturaDati istat="076063" />);
    const riga = (await screen.findByText("CORINE")).closest("tr") as HTMLElement;
    expect(within(riga).getAllByText("non disponibile")).toHaveLength(2);
    expect(within(riga).queryByText(/0\s?%/)).toBeNull();
  });

  it("una quota piccola non diventa 0 %", async () => {
    vi.spyOn(defaultApiClient, "getComuneLayersCoverage").mockResolvedValue(
      risposta([livello({ coverage: 0.001 })]),
    );
    render(<CoperturaDati istat="076063" />);
    expect(await screen.findByText("< 1 %")).toBeInTheDocument();
  });

  it("un errore dell'API è un avviso, non una tabella vuota", async () => {
    vi.spyOn(defaultApiClient, "getComuneLayersCoverage").mockRejectedValue(new Error("giù"));
    render(<CoperturaDati istat="076063" />);
    expect(await screen.findByText("La copertura dei dati non si legge.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
