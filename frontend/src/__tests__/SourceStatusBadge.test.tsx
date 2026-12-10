// L'etichetta dello stato di una fonte (#848) e l'avviso nella scheda della
// cella: compare solo quando una fonte del pericolo è in errore o in ritardo.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  CellSourcesNotice,
  dimenticaFonti,
  fontiCheNonStannoBene,
  SourceStatusBadge,
} from "../components/SourceStatusBadge";
import { defaultApiClient } from "../lib/api-client";
import { render, screen, waitFor } from "../test-utils";
import type { SourceHealth, SourceStatus } from "../types";

function fonte(
  id: string,
  status: SourceStatus,
  extra: Partial<SourceHealth> = {},
): SourceHealth {
  return {
    id,
    name: `Fonte ${id}`,
    static: false,
    status,
    last_ok: null,
    last_error: null,
    error: null,
    http_status: null,
    cadence_minutes: 60,
    stale_after_minutes: 180,
    feeds: [
      {
        hazard: "wildfire",
        component: "fwi",
        decides_measured: true,
        likely_cause: false,
        cells: null,
        municipalities: null,
      },
    ],
    ...extra,
  };
}

beforeEach(() => dimenticaFonti());
afterEach(() => vi.restoreAllMocks());

describe("etichetta", () => {
  it("dice lo stato a parole, e «in ritardo» con la soglia", () => {
    render(<SourceStatusBadge status="stale" staleAfterMinutes={180} />);
    expect(screen.getByText("In ritardo")).toBeInTheDocument();
    expect(
      screen.getByLabelText(/nessun dato nuovo da più di 3 ore/),
    ).toBeInTheDocument();
  });

  it("ignoto è «—», mai «Risponde»", () => {
    render(<SourceStatusBadge status="unknown" />);
    expect(screen.getByLabelText(/stato non noto/)).toHaveTextContent("—");
    expect(screen.queryByText("Risponde")).toBeNull();
  });

  it("parla inglese", () => {
    render(<SourceStatusBadge status="stale" staleAfterMinutes={1440} />, {
      lingua: "en",
    });
    expect(screen.getByText("Late")).toBeInTheDocument();
    expect(screen.getByLabelText(/more than 1 day/)).toBeInTheDocument();
  });
});

describe("fonti che non stanno bene per un pericolo", () => {
  it("solo dinamiche, del pericolo, in errore o in ritardo, e mai la verifica", () => {
    const fonti = [
      fonte("a", "error"),
      fonte("b", "stale"),
      fonte("c", "ok"),
      fonte("d", "unknown"),
      fonte("e", "error", { static: true }),
      fonte("f", "error", {
        feeds: [
          {
            hazard: "wildfire",
            component: "validation",
            decides_measured: false,
            likely_cause: false,
            cells: null,
            municipalities: null,
          },
        ],
      }),
    ];
    expect(fontiCheNonStannoBene(fonti, "wildfire").map((f) => f.id)).toEqual([
      "a",
      "b",
    ]);
    expect(fontiCheNonStannoBene(fonti, "flood")).toEqual([]);
  });
});

describe("avviso nella scheda della cella", () => {
  it("con le fonti in ordine non dice niente", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getSourcesHealth")
      .mockResolvedValue({ sources: [fonte("a", "ok")], coverage: [] });
    const { container } = render(<CellSourcesNotice hazard="wildfire" />);
    await waitFor(() => expect(spia).toHaveBeenCalled());
    expect(container.querySelector(".cella-fonti")).toBeNull();
  });

  it("dice quale fonte è in ritardo o in errore", async () => {
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue({
      sources: [
        fonte("a", "stale", { name: "Open-Meteo locale" }),
        fonte("b", "error", { name: "Radar DPC" }),
      ],
      coverage: [],
    });
    render(<CellSourcesNotice hazard="wildfire" />);
    expect(
      await screen.findByText("fonte in ritardo: Open-Meteo locale"),
    ).toBeInTheDocument();
    expect(screen.getByText("fonte in errore: Radar DPC")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Fonti" })).toHaveAttribute(
      "href",
      "#/fonti",
    );
  });

  it("non vale per un altro pericolo", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getSourcesHealth")
      .mockResolvedValue({ sources: [fonte("a", "error")], coverage: [] });
    const { container } = render(<CellSourcesNotice hazard="landslide" />);
    await waitFor(() => expect(spia).toHaveBeenCalled());
    expect(container.querySelector(".cella-fonti")).toBeNull();
  });

  it("con l'API giù non inventa niente", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getSourcesHealth")
      .mockRejectedValue(new Error("giù"));
    const { container } = render(<CellSourcesNotice hazard="wildfire" />);
    await waitFor(() => expect(spia).toHaveBeenCalled());
    expect(container.querySelector(".cella-fonti")).toBeNull();
  });
});
