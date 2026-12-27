// «Notifiche» sul sito pubblico (#1066): comuni previsti sopra soglia, avvisi
// partiti, e un elenco vuoto che dice perché è vuoto.

import { beforeEach, describe, expect, it, vi } from "vitest";

import NotificationsPage from "../components/NotificationsPage";
import { defaultApiClient } from "../lib/api-client";
import { render, screen, waitFor, within } from "../test-utils";
import type { ComuneAlertItem, ComuneAlertsResponse, ForecastSchedule, HazardType } from "../types";

const comune = (nome: string, alert: boolean | null): ComuneAlertItem => ({
  istat_code: nome,
  name: nome,
  aoi_id: "it-toscana",
  lon: null,
  lat: null,
  value: alert === null ? null : 0.5,
  cutoff: 0.4,
  alert,
  measured_now: alert !== null,
  level: alert ? "High" : null,
});

const risposta = (
  hazard: HazardType,
  horizon_h: number,
  items: ComuneAlertItem[],
  day: string | null = "2026-12-30",
): ComuneAlertsResponse => ({ hazard, horizon_h, day, items });

const programma = (notices_checked: boolean): ForecastSchedule => ({
  notices_checked,
  cells: { next_run_at: null, last_run_by_hazard: {} },
  interval_hours: 6,
  horizon_hours: 48,
  next_run_at: null,
  running_since: null,
  last_run: null,
});

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(defaultApiClient, "getForecastAlerts").mockResolvedValue({ items: [] });
  vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue(programma(true));
  vi.spyOn(defaultApiClient, "getComuneAlerts").mockImplementation((h, ore = 0) =>
    Promise.resolve(risposta(h, ore, [comune("Lucca", false)])),
  );
});

const sezione = (nome: string) => within(screen.getByRole("region", { name: nome }));

describe("NotificationsPage", () => {
  it("dice comune, pericolo e orizzonte, e conta i non misurati", async () => {
    vi.spyOn(defaultApiClient, "getComuneAlerts").mockImplementation((h, ore = 0) =>
      Promise.resolve(
        risposta(
          h,
          ore,
          h === "flood" && ore === 72
            ? [comune("Pisa", true), comune("Lucca", false), comune("Prato", null)]
            : [comune("Lucca", false)],
        ),
      ),
    );
    render(<NotificationsPage />);

    const allagamenti = sezione("Allagamento");
    expect(await allagamenti.findByText("1 comune sopra soglia")).toBeInTheDocument();
    const riga = allagamenti.getByText(/Pisa \(/).closest("li")!;
    expect(riga).toHaveTextContent("fra 72 ore, per il 30 dicembre");
    expect(riga).toHaveTextContent("1 comune non misurato: non si sa.");
    expect(riga).not.toHaveTextContent("Lucca");
    expect(sezione("Frana").getAllByText(/Nessun comune sopra soglia, su 1 misurati/)).toHaveLength(3);
  });

  it.each([
    ["senza corsa", () => Promise.resolve(risposta("flood", 24, [], null))],
    ["tutto non misurato", () => Promise.resolve(risposta("flood", 24, [comune("Pisa", null)]))],
    ["lettura fallita", () => Promise.reject(new Error("404"))],
  ])("%s: non calcolata, mai «nessun comune»", async (_nome, legge) => {
    vi.spyOn(defaultApiClient, "getComuneAlerts").mockImplementation(legge);
    render(<NotificationsPage />);

    await waitFor(() => expect(screen.getAllByText(/Non calcolata o non disponibile/)).toHaveLength(9));
    expect(screen.queryByText(/Nessun comune sopra soglia/)).toBeNull();
  });

  it("un avviso senza comune dice la regione e quante celle", async () => {
    vi.spyOn(defaultApiClient, "getForecastAlerts").mockResolvedValue({
      items: [
        {
          aoi_id: "it-toscana",
          hazard_type: "flood",
          horizon_h: 48,
          max_level: "High",
          max_score: 0.46,
          cells_alerted: 2,
          summary: null,
          dispatched_at: "2026-12-27T02:51:42Z",
          istat_code: null,
          comune: null,
        },
      ],
    });
    render(<NotificationsPage />);

    const riga = (await screen.findByText(/2 celle da 1 km²/)).closest("tr")!;
    expect(riga).toHaveTextContent("Allagamento");
    expect(riga).toHaveTextContent("fra 48 ore");
    expect(riga).toHaveTextContent("03:51");
  });

  it("nessun avviso: lo dice solo se il controllo è girato", async () => {
    const { unmount } = render(<NotificationsPage />);
    expect(await screen.findByText("Nessun avviso partito nelle ultime 72 ore.")).toBeInTheDocument();
    unmount();

    vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue(programma(false));
    render(<NotificationsPage />);
    expect(await screen.findByText(/non risulta che il controllo/)).toBeInTheDocument();
    expect(screen.queryByText("Nessun avviso partito nelle ultime 72 ore.")).toBeNull();
  });

  it("spiega come accendere il bot e non chiede niente al bot", () => {
    const bot = vi.spyOn(defaultApiClient, "getTelegramNotifications");
    const { container } = render(<NotificationsPage />);

    expect(screen.getByRole("link", { name: "@BotFather" })).toBeInTheDocument();
    expect(screen.getByText(/BOT_TOKEN=<token>/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/chat_id/);
    expect(bot).not.toHaveBeenCalled();
  });

  it("in inglese", async () => {
    render(<NotificationsPage />, { lingua: "en" });
    expect(await screen.findByText("No notice sent in the last 72 hours.")).toBeInTheDocument();
  });
});
