// L'export di un comune dalla mappa (#1066): gli stessi file del workspace.

import { beforeEach, describe, expect, it, vi } from "vitest";

import EsportaComune from "../components/EsportaComune";
import { defaultApiClient } from "../lib/api-client";
import { config } from "../lib/env";
import * as workspace from "../lib/workspace";
import { fireEvent, render, screen, waitFor } from "../test-utils";
import { comune } from "./fixtures-workspace";

const letture = () => [
  vi.spyOn(defaultApiClient, "getEventsAtlas"),
  vi.spyOn(defaultApiClient, "getComuniBoundaries"),
  vi.spyOn(defaultApiClient, "getLegend"),
  vi.spyOn(defaultApiClient, "getProvenienza"),
];

beforeEach(() => {
  vi.restoreAllMocks();
  letture().forEach((l) => l.mockRejectedValue(new Error("giù")));
});

describe("EsportaComune", () => {
  it("non legge niente finché non si apre", () => {
    render(<EsportaComune comune={comune()} />);
    letture().forEach((l) => expect(l).not.toHaveBeenCalled());
  });

  it("scarica CSV e GeoJSON come il workspace, e il PDF dall'API", async () => {
    const scarica = vi.spyOn(workspace, "download").mockImplementation(() => {});
    const c = comune();
    render(<EsportaComune comune={c} />);
    fireEvent.click(screen.getByRole("button", { name: "Esporta i dati del comune" }));

    const csv = screen.getByRole("button", { name: "Scarica CSV" });
    await waitFor(() => expect(csv).toBeEnabled());
    fireEvent.click(csv);
    fireEvent.click(screen.getByRole("button", { name: "Scarica GeoJSON" }));
    expect(scarica.mock.calls.map((x) => x[1])).toEqual([
      "text/csv;charset=utf-8",
      "application/geo+json",
    ]);
    expect(scarica.mock.calls[0]![2]).toContain(c.istat_code);
    // Gli eventi non si sono letti: nel file restano vuoti, non zero.
    const righe = scarica.mock.calls[0]![2].trimEnd().split("\r\n");
    expect(righe.at(-1)).toMatch(/,$/);
    const { features } = JSON.parse(scarica.mock.calls[1]![2]);
    expect(features).toHaveLength(1);
    expect(features[0].properties.verified_events).toBeNull();
    expect(screen.getByRole("link", { name: "Scarica PDF" })).toHaveAttribute(
      "href",
      workspace.dossierPdfUrl(config.apiUrl, [c.istat_code]),
    );
  });

  it("dice che mancano gli eventi e il confine, non che non ce ne sono", async () => {
    render(<EsportaComune comune={comune()} />);
    fireEvent.click(screen.getByRole("button", { name: "Esporta i dati del comune" }));
    expect(await screen.findByText(/non vuol dire che non ce ne siano/)).toBeInTheDocument();
    expect(await screen.findByText(/punto centrale del comune/)).toBeInTheDocument();
  });
});
