// «Salute delle sorgenti» (#842): stato per fonte, cosa alimenta, celle non
// misurate per causa probabile. Fixture solo qui, nei test.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SourceHealthPanel, {
  contaStati,
  filtraPerPericolo,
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

beforeEach(() => {
  vi.spyOn(defaultApiClient, "getSourceHealthHistory").mockResolvedValue({
    source: "x",
    days: [{ day: "2026-12-07", ok: 0, errors: 3 }],
    recent_errors: [],
  });
});
afterEach(() => vi.restoreAllMocks());

describe("regole pure", () => {
  it("conta gli stati senza confondere ignoto con ok", () => {
    expect(contaStati(risposta().sources)).toEqual({
      ok: 1,
      error: 1,
      unknown: 1,
      stale: 0,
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
    expect(
      await within(om).findByRole("list", { name: "Ultimi 7 giorni" }),
    ).toBeInTheDocument();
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

  it("la tabella che scorre si raggiunge da tastiera, con un nome", async () => {
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue(risposta());
    render(<SourceHealthPanel />);
    const tabella = await waitFor(() => {
      const el = document.querySelector<HTMLElement>(".salute-tabella");
      expect(el).not.toBeNull();
      return el!;
    });
    expect(tabella).toHaveAttribute("tabindex", "0");
    expect(tabella).toHaveAccessibleName(/Salute delle sorgenti|sorgenti/i);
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

describe("in ritardo, filtri e consumatori del meteo (#848)", () => {
  it("il filtro per pericolo toglie le fonti e le coperture degli altri", () => {
    const solo = filtraPerPericolo(risposta(), "wildfire");
    expect(solo.sources.map((s) => s.id)).toEqual(["openmeteo"]);
    expect(solo.sources[0]?.feeds.map((f) => f.hazard)).toEqual(["wildfire"]);
    expect(solo.coverage.map((c) => c.hazard)).toEqual(["wildfire"]);
    expect(filtraPerPericolo(risposta(), null).sources).toHaveLength(3);
  });

  it("una fonte in ritardo è «In ritardo», non errore né «—»", async () => {
    const r = risposta();
    r.sources[1] = fonte({
      id: "glofas",
      name: "GloFAS",
      status: "stale",
      last_ok: "2026-12-03T12:00:00Z",
      cadence_minutes: 1440,
      stale_after_minutes: 4320,
    });
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue(r);
    vi.spyOn(defaultApiClient, "getAoiList").mockResolvedValue({ items: [] });
    render(<SourceHealthPanel />);
    const riga = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-fonte="glofas"]');
      expect(el).not.toBeNull();
      return el!;
    });
    expect(within(riga).getByText("In ritardo")).toBeInTheDocument();
    expect(riga.className).toContain("semaforo-giallo");
    expect(within(riga).getByText(/attesa ogni 1 giorno/)).toBeInTheDocument();
    expect(
      screen.getByText(
        "0 rispondono · 1 in errore · 1 senza notizie · 1 in ritardo",
      ),
    ).toBeInTheDocument();
  });

  it("il pericolo filtra la tabella, la regione richiede i conteggi all'API", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getSourcesHealth")
      .mockResolvedValue(risposta());
    vi.spyOn(defaultApiClient, "getAoiList").mockResolvedValue({
      items: [{ id: "it-puglia", name: "Puglia", kind: "region" }],
    });
    render(<SourceHealthPanel />);
    await screen.findByText("12.000 celle su 312.550 non misurate");

    fireEvent.change(screen.getByLabelText("Pericolo"), {
      target: { value: "flood" },
    });
    expect(document.querySelector('[data-fonte="openmeteo"]')).toBeNull();
    expect(document.querySelector('[data-fonte="dpc"]')).not.toBeNull();
    expect(screen.queryByText(/12.000 celle/)).toBeNull();
    expect(screen.getByText("tutte misurate")).toBeInTheDocument();

    await screen.findByRole("option", { name: "Puglia" });
    fireEvent.change(screen.getByLabelText("Territorio"), {
      target: { value: "it-puglia" },
    });
    await waitFor(() =>
      expect(spia).toHaveBeenLastCalledWith(expect.anything(), "it-puglia"),
    );
    expect(
      screen.getByText(/stato delle fonti è nazionale/),
    ).toBeInTheDocument();
  });

  it("dice quale consumatore del meteo non ha ricevuto dati, e «—» se non si sa", async () => {
    const r = risposta();
    r.weather_consumers = {
      checked_at: ADESSO,
      status: "ok",
      consumers: [
        {
          probe: "sweep",
          consumer: "sweep orario",
          required: true,
          status: "ok",
        },
        {
          probe: "marine",
          consumer: "onde",
          required: false,
          status: "failing",
        },
        {
          probe: "glofas",
          consumer: "portata GloFAS",
          required: false,
          status: "unknown",
        },
      ],
    };
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue(r);
    vi.spyOn(defaultApiClient, "getAoiList").mockResolvedValue({ items: [] });
    render(<SourceHealthPanel />);
    const onde = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-sonda="marine"]');
      expect(el).not.toBeNull();
      return el!;
    });
    expect(onde).toHaveTextContent("serie vuote o richiesta fallita");
    const sweep = document.querySelector<HTMLElement>('[data-sonda="sweep"]')!;
    expect(sweep).toHaveTextContent("riceve dati");
    expect(sweep).toHaveTextContent("indispensabile al punteggio");
    const ignota = document.querySelector<HTMLElement>(
      '[data-sonda="glofas"]',
    )!;
    expect(ignota).toHaveTextContent("—");
    expect(ignota).not.toHaveTextContent("riceve dati");
  });

  it("senza canary lo dice", async () => {
    vi.spyOn(defaultApiClient, "getSourcesHealth").mockResolvedValue(
      risposta(),
    );
    vi.spyOn(defaultApiClient, "getAoiList").mockResolvedValue({ items: [] });
    render(<SourceHealthPanel />);
    expect(await screen.findByText(/non ha ancora girato/)).toBeInTheDocument();
  });
});
