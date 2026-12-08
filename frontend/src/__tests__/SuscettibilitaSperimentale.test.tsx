// La suscettibilità senza IFFI nella scheda della cella (#815): sperimentale,
// detta tale, e assente quando la regione non ha un modello salvato.

import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuscettibilitaSperimentale, {
  SuscettibilitaSperimentaleVista,
} from "../components/SuscettibilitaSperimentale";
import { defaultApiClient } from "../lib/api-client";
import type { SusceptibilityExperimentalResponse } from "../types";

const MODELLO = {
  truth: "iffi",
  fitted_at: "2026-12-08T10:00:00+00:00",
  score: 1.2,
  percentile: 82,
  s_percentile: 64,
  contributions: { slope: 1.1, lithology: 0.1, land_cover: null, twi: null },
  classes: {
    slope: "25-30",
    lithology: "argille",
    land_cover: null,
    twi: null,
  },
  unknown: ["land_cover", "twi"],
  auc: { no_iffi: 0.676, s_static: 0.762, iffi_density: 0.728 },
};

const DATI: SusceptibilityExperimentalResponse = {
  cell_id: "it-puglia|3|4",
  aoi_id: "it-puglia",
  experimental: true,
  used_in_score: false,
  s_static: 0.41,
  model: MODELLO,
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("SuscettibilitaSperimentale", () => {
  it("si dichiara sperimentale e fuori dal punteggio", () => {
    render(<SuscettibilitaSperimentaleVista dati={DATI} />);
    expect(
      screen.getByText("sperimentale, non usata nel punteggio"),
    ).toBeTruthy();
    expect(
      screen.getByRole("region", {
        name: /Suscettibilità senza IFFI: sperimentale, non usata nel punteggio/,
      }),
    ).toBeTruthy();
  });

  it("mette accanto le due posizioni nella regione e gli strati ignoti", () => {
    const { container } = render(
      <SuscettibilitaSperimentaleVista dati={DATI} />,
    );
    expect(screen.getByText("82° percentile della regione")).toBeTruthy();
    expect(container.textContent).toContain("0,41");
    expect(container.textContent).toContain("64° percentile della regione");
    expect(container.textContent).toContain(
      "uso del suolo, indice topografico di umidità",
    );
    expect(container.textContent).toContain(
      "senza IFFI 0,68, S 0,76 (verità: inventario IFFI)",
    );
  });

  it("una cella senza strati noti lo dice, non scrive un percentile", () => {
    render(
      <SuscettibilitaSperimentaleVista
        dati={{ ...DATI, model: { ...MODELLO, score: null, percentile: null } }}
      />,
    );
    expect(
      screen.getByText("nessuno strato noto per questa cella"),
    ).toBeTruthy();
  });

  it("senza un modello salvato per la regione non compare", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getCellSusceptibilityExperimental")
      .mockResolvedValue({ ...DATI, model: null });
    const { container } = render(
      <SuscettibilitaSperimentale cellId="it-puglia|3|4" />,
    );
    await vi.waitFor(() =>
      expect(spia).toHaveBeenCalledWith("it-puglia|3|4", expect.anything()),
    );
    expect(container.textContent).toBe("");
  });

  it("chiede l'anteprima della cella e la mostra", async () => {
    vi.spyOn(
      defaultApiClient,
      "getCellSusceptibilityExperimental",
    ).mockResolvedValue(DATI);
    render(<SuscettibilitaSperimentale cellId="it-puglia|3|4" />);
    expect(
      await screen.findByText("82° percentile della regione"),
    ).toBeTruthy();
  });
});
