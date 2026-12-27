// «Meteo» (#861): modelli, corse ferme, endpoint, consumatori. Fixture solo qui.

import { afterEach, describe, expect, it, vi } from "vitest";

import WeatherPage from "../components/WeatherPage";
import { defaultApiClient } from "../lib/api-client";
import { MENU_PUBBLICO, pageFromHash, vociAttive } from "../lib/navigation";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { WeatherModel, WeatherStatusResponse } from "../types";

function modello(extra: Partial<WeatherModel>): WeatherModel {
  return {
    id: "ecmwf_ifs025",
    name: "ECMWF IFS",
    roles: ["operational", "spread"],
    domain: "ecmwf_ifs025",
    status: "current",
    last_run: "2026-12-07T12:00:00Z",
    run_available: "2026-12-07T20:06:00Z",
    run_age_hours: 9.8,
    data_until: "2026-12-22T12:00:00Z",
    stalled_since: null,
    ...extra,
  };
}

function risposta(): WeatherStatusResponse {
  return {
    checked_at: "2026-12-07T21:00:00Z",
    operational_model: "ecmwf_ifs025",
    spread_models: ["dwd_icon_eu", "ecmwf_ifs025", "gfs_seamless"],
    models: [
      modello({}),
      modello({
        id: "dwd_icon_eu",
        name: "ICON-EU (DWD, Germania)",
        roles: ["spread"],
        domain: "dwd_icon_eu",
        status: "stalled",
        last_run: "2026-11-30T12:00:00Z",
        run_age_hours: 177.8,
        data_until: "2026-12-05T12:00:00Z",
        stalled_since: "2026-11-30T12:00:00Z",
      }),
      modello({
        id: "gfs_seamless",
        name: "GFS (NOAA, USA)",
        roles: ["spread"],
        domain: "ncep_gfs025",
        status: "unknown",
        last_run: null,
        run_age_hours: null,
        data_until: null,
      }),
    ],
    endpoints: [
      { id: "forecast", host: "own" },
      { id: "archive", host: "own" },
      { id: "flood", host: "public" },
      { id: "marine", host: "own" },
    ],
    consumers: [
      {
        name: "sweep",
        consumer: "sweep orario e previsioni",
        endpoint: "forecast",
        required: true,
        models: ["ecmwf_ifs025"],
        ok: true,
        error: null,
        series: [{ series: "precipitation", known: 72, total: 72, ok: true }],
      },
      {
        name: "archive-cerra",
        consumer: "limen train: feature di pioggia (cerra)",
        endpoint: "archive",
        required: false,
        models: ["cerra"],
        ok: false,
        error: null,
        series: [{ series: "precipitation", known: 0, total: 48, ok: false }],
      },
      {
        name: "marine",
        consumer: "onde",
        endpoint: "marine",
        required: false,
        models: [],
        ok: false,
        error: "HTTP 503",
        series: [],
      },
    ],
  };
}

afterEach(() => vi.restoreAllMocks());

describe("rotta", () => {
  it("#/meteo apre la pagina in Ricerca", () => {
    expect(pageFromHash("#/meteo")).toBe("meteo");
    expect(vociAttive(MENU_PUBBLICO, "meteo")[0]).toBe("data");
  });
});

describe("pagina Meteo", () => {
  it("un modello fermo dice da quando, l'ignoto è «—», mai «ok»", async () => {
    vi.spyOn(defaultApiClient, "getWeatherStatus").mockResolvedValue(
      risposta(),
    );
    render(<WeatherPage />);
    const riga = (id: string): HTMLElement => {
      const el = document.querySelector<HTMLElement>(`[data-modello="${id}"]`);
      expect(el).not.toBeNull();
      return el!;
    };
    await waitFor(() => riga("dwd_icon_eu"));
    expect(
      within(riga("dwd_icon_eu")).getByText(/Fermo dal 30\/11\/26/),
    ).toBeInTheDocument();
    expect(riga("dwd_icon_eu")).toHaveClass("semaforo-rosso");
    expect(
      within(riga("ecmwf_ifs025")).getByText("Aggiornato"),
    ).toBeInTheDocument();
    expect(
      within(riga("ecmwf_ifs025")).getByText("punteggio, forbice"),
    ).toBeInTheDocument();
    const gfs = riga("gfs_seamless");
    expect(gfs).toHaveClass("semaforo-ignoto");
    expect(within(gfs).getAllByText("—").length).toBeGreaterThanOrEqual(2);
    expect(within(gfs).getByText("corsa di ncep_gfs025")).toBeInTheDocument();
    expect(screen.getByText(/ECMWF IFS \(ecmwf_ifs025\)/)).toBeInTheDocument();
  });

  it("le tabelle che scorrono si raggiungono da tastiera, con un nome", async () => {
    vi.spyOn(defaultApiClient, "getWeatherStatus").mockResolvedValue(
      risposta(),
    );
    render(<WeatherPage />);
    await waitFor(() => expect(document.querySelector(".salute-tabella")).not.toBeNull());
    const tabelle = document.querySelectorAll<HTMLElement>(".salute-tabella");
    for (const tabella of tabelle) {
      expect(tabella).toHaveAttribute("tabindex", "0");
      expect(tabella).toHaveAttribute("role", "region");
      expect(tabella).toHaveAccessibleName();
    }
  });

  it("endpoint propri o pubblici, senza URL", async () => {
    vi.spyOn(defaultApiClient, "getWeatherStatus").mockResolvedValue(
      risposta(),
    );
    render(<WeatherPage />);
    const flood = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-endpoint="flood"]');
      expect(el).not.toBeNull();
      return el!;
    });
    expect(
      within(flood).getByText("API pubblica Open-Meteo"),
    ).toBeInTheDocument();
    expect(screen.getByText(/10\.000 richieste al giorno/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/https?:\/\//);
  });

  it("una serie vuota o una richiesta fallita è «senza dato»", async () => {
    vi.spyOn(defaultApiClient, "getWeatherStatus").mockResolvedValue(
      risposta(),
    );
    render(<WeatherPage />);
    const cerra = await waitFor(() => {
      const el = document.querySelector<HTMLElement>(
        '[data-consumatore="archive-cerra"]',
      );
      expect(el).not.toBeNull();
      return el!;
    });
    expect(within(cerra).getByText("Senza dato")).toBeInTheDocument();
    expect(
      within(cerra).getByText("precipitation: 0/48 (vuota)"),
    ).toBeInTheDocument();
    const marine = document.querySelector<HTMLElement>(
      '[data-consumatore="marine"]',
    )!;
    expect(
      within(marine).getByText("richiesta fallita (HTTP 503)"),
    ).toBeInTheDocument();
  });

  it("in inglese", async () => {
    vi.spyOn(defaultApiClient, "getWeatherStatus").mockResolvedValue(
      risposta(),
    );
    render(<WeatherPage />, { lingua: "en" });
    expect(await screen.findByText(/Stalled since/)).toBeInTheDocument();
    expect(screen.getByText("Up to date")).toBeInTheDocument();
  });

  it("l'API giù si dice, e si riprova", async () => {
    const spy = vi
      .spyOn(defaultApiClient, "getWeatherStatus")
      .mockRejectedValueOnce(new Error("giù"))
      .mockResolvedValue(risposta());
    render(<WeatherPage />);
    const avviso = await screen.findByRole("alert");
    fireEvent.click(within(avviso).getByRole("button", { name: "Riprova" }));
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("il «?» del titolo apre il capitolo del libro sulla corsa", async () => {
    vi.spyOn(defaultApiClient, "getWeatherStatus").mockResolvedValue(risposta());
    render(<WeatherPage />, { lingua: "en" });
    fireEvent.click(screen.getByRole("button", { name: "What is it: Weather model run" }));
    const nota = screen.getByRole("note");
    expect(
      within(nota).getByRole("link", { name: "The book, chapter 22 (in Italian)" }),
    ).toHaveAttribute("href", expect.stringMatching(/22-meteo-autonomo\/#la-corsa$/));
    await waitFor(() =>
      expect(document.querySelector('[data-modello="dwd_icon_eu"]')).not.toBeNull(),
    );
  });
});
