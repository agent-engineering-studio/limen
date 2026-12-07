// «Salute delle sorgenti» (#842): stato per fonte, cosa alimenta, celle non
// misurate per causa probabile. Fixture solo qui, nei test.

import { afterEach, describe, expect, it, vi } from "vitest";

import SourceHealthPanel, {
  contaStati,
  tempoFa,
} from "../components/SourceHealthPanel";
import { defaultApiClient } from "../lib/api-client";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { SourceHealth, SourcesHealthResponse } from "../types";

const ADESSO = "2026-12-07T12:00:00Z";

function fonte(extra: Partial<SourceHealth>): SourceHealth {
  return {
    id: "dpc",
    name: "Radar DPC (pioggia osservata)",
    static: false,
    status: "unknown",
    last_ok: null,
    last_error: null,
    error: null,
    http_status: null,
    feeds: [
      {
        hazard: "flood",
        component: "pluvial",
        decides_measured: true,
        likely_cause: false,
        cells: null,
        municipalities: null,
      },
    ],
    ...extra,
  };
}

function risposta(): SourcesHealthResponse {
  return {
    sources: [
      fonte({
        id: "openmeteo",
        name: "Open-Meteo pubblico",
        status: "error",
        last_ok: "2026-12-07T09:00:00Z",
        last_error: ADESSO,
        error:
          "Quota esaurita (429): la fonte rifiuta altre richieste per ora.",
        http_status: 429,
        feeds: [
          {
            hazard: "wildfire",
            component: "fwi",
            decides_measured: true,
            likely_cause: true,
            cells: { unmeasured: 12000, total: 312550 },
            municipalities: { unmeasured: 80, total: 7800 },
          },
          {
            hazard: "landslide",
            component: "H",
            decides_measured: false,
            likely_cause: false,
            cells: null,
            municipalities: null,
          },
        ],
      }),
      fonte({ id: "glofas", name: "GloFAS", status: "ok", last_ok: ADESSO }),
      fonte({ id: "dpc" }),
    ],
    coverage: [
      {
        hazard: "wildfire",
        cells: { unmeasured: 12000, total: 312550 },
        municipalities: { unmeasured: 80, total: 7800 },
        likely_causes: ["openmeteo"],
      },
      {
        hazard: "flood",
        cells: { unmeasured: 0, total: 312550 },
        municipalities: null,
        likely_causes: [],
      },
    ],
  };
}

afterEach(() => vi.restoreAllMocks());

describe("regole pure", () => {
  it("conta gli stati senza confondere ignoto con ok", () => {
    expect(contaStati(risposta().sources)).toEqual({
      ok: 1,
      error: 1,
      unknown: 1,
    });
  });

  it("dice quanto tempo fa", () => {
    const t = Date.parse(ADESSO);
    expect(tempoFa("2026-12-07T09:00:00Z", "it-IT", t)).toMatch(/3/);
    expect(tempoFa("2026-12-07T09:00:00Z", "en-GB", t)).toMatch(/3 h/);
  });
});

describe("pannello", () => {
  it("mostra stato, HTTP, cosa alimenta e le celle non misurate per causa sua", async () => {
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue(
      risposta(),
    );
    render(<SourceHealthPanel />);

    const om = await waitFor(() => {
      const riga = document.querySelector<HTMLElement>(
        '[data-fonte="openmeteo"]',
      );
      expect(riga).not.toBeNull();
      return riga!;
    });
    expect(within(om).getByText("In errore")).toBeInTheDocument();
    expect(within(om).getByText(/HTTP 429/)).toBeInTheDocument();
    expect(within(om).getByText(/Quota esaurita/)).toBeInTheDocument();
    expect(within(om).getByText(/Incendio · FWI, meteo/)).toBeInTheDocument();
    expect(within(om).getByText(/Frana · H, idraulica/)).toBeInTheDocument();
    expect(
      within(om).getByText("Incendio: 12.000 celle, 80 comuni"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("1 rispondono · 1 in errore · 1 senza notizie"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("12.000 celle su 312.550 non misurate"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("causa probabile: Open-Meteo pubblico"),
    ).toBeInTheDocument();
    expect(screen.getByText("tutte misurate")).toBeInTheDocument();
  });

  it("una fonte mai chiamata è «—», mai «Risponde»", async () => {
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue(
      risposta(),
    );
    render(<SourceHealthPanel />);
    const dpc = await waitFor(() => {
      const riga = document.querySelector<HTMLElement>('[data-fonte="dpc"]');
      expect(riga).not.toBeNull();
      return riga!;
    });
    expect(within(dpc).queryByText("Risponde")).toBeNull();
    expect(within(dpc).getByLabelText(/stato non noto/)).toHaveTextContent("—");
    expect(dpc.className).toContain("semaforo-ignoto");
    expect(within(dpc).getByText("nessuna attribuita")).toBeInTheDocument();
  });

  it("parla inglese", async () => {
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue(
      risposta(),
    );
    render(<SourceHealthPanel />, { lingua: "en" });
    expect(await screen.findByText("Source health")).toBeInTheDocument();
    expect(
      await screen.findByText("Wildfire: 12,000 cells, 80 municipalities"),
    ).toBeInTheDocument();
  });

  it("con l'API giù dice l'errore e permette di riprovare", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getSourcesHealth")
      .mockRejectedValueOnce(new Error("giù"))
      .mockResolvedValue(risposta());
    render(<SourceHealthPanel />);
    const avviso = await screen.findByRole("alert");
    expect(avviso).toHaveTextContent(/non risponde/);
    fireEvent.click(within(avviso).getByRole("button", { name: "Riprova" }));
    expect(
      await screen.findByText("12.000 celle su 312.550 non misurate"),
    ).toBeInTheDocument();
    expect(spia).toHaveBeenCalledTimes(2);
  });

  it("senza valutazioni non inventa coperture", async () => {
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue({
      sources: [fonte({})],
      coverage: [],
    });
    render(<SourceHealthPanel />);
    expect(
      await screen.findByText(/Nessuna valutazione ancora/),
    ).toBeInTheDocument();
  });
});
