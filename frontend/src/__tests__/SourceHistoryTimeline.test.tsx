// Lo storico di una fonte (#848): un segno per giorno, «—» se nessuno l'ha chiamata.

import { afterEach, describe, expect, it, vi } from "vitest";

import SourceHistoryTimeline, {
  esitoGiorno,
} from "../components/SourceHistoryTimeline";
import { defaultApiClient } from "../lib/api-client";
import { render, screen, waitFor } from "../test-utils";
import type { SourceHealthHistoryResponse } from "../types";

function storico(): SourceHealthHistoryResponse {
  return {
    source: "dpc",
    days: [
      { day: "2026-12-01", ok: 0, errors: 0 },
      { day: "2026-12-02", ok: 24, errors: 0 },
      { day: "2026-12-03", ok: 0, errors: 5 },
      { day: "2026-12-04", ok: 20, errors: 2 },
      { day: "2026-12-05", ok: 24, errors: 0 },
      { day: "2026-12-06", ok: 24, errors: 0 },
      { day: "2026-12-07", ok: 10, errors: 0 },
    ],
    recent_errors: [],
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("esitoGiorno", () => {
  it("un giorno senza chiamate non è ok", () => {
    expect(esitoGiorno({ day: "2026-12-01", ok: 0, errors: 0 })).toBe("vuoto");
    expect(esitoGiorno({ day: "2026-12-01", ok: 3, errors: 0 })).toBe("ok");
    expect(esitoGiorno({ day: "2026-12-01", ok: 0, errors: 1 })).toBe(
      "errore",
    );
    expect(esitoGiorno({ day: "2026-12-01", ok: 3, errors: 1 })).toBe("misto");
  });
});

describe("timeline", () => {
  it("chiede sette giorni e li dice a parole, dal più vecchio", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getSourceHealthHistory")
      .mockResolvedValue(storico());
    render(<SourceHistoryTimeline source="dpc" />);
    const lista = await screen.findByRole("list", { name: "Ultimi 7 giorni" });
    expect(spia).toHaveBeenCalledWith("dpc", 7, expect.anything());
    const giorni = lista.querySelectorAll("li");
    expect(giorni).toHaveLength(7);
    expect([...giorni].map((g) => g.dataset.esito)).toEqual([
      "vuoto",
      "ok",
      "errore",
      "misto",
      "ok",
      "ok",
      "ok",
    ]);
    expect(giorni[0]!.textContent).toBe("—");
    expect(giorni[2]!.getAttribute("aria-label")).toMatch(
      /solo errori \(0 battiti con dati, 5 con errori\)/,
    );
  });

  it("in inglese", async () => {
    vi.spyOn(defaultApiClient, "getSourceHealthHistory").mockResolvedValue(
      storico(),
    );
    render(<SourceHistoryTimeline source="dpc" />, { lingua: "en" });
    const lista = await screen.findByRole("list", { name: "Last 7 days" });
    const misto = lista.querySelectorAll("li")[3]!;
    expect(misto.getAttribute("aria-label")).toMatch(
      /data and errors \(20 heartbeats with data, 2 with errors\)/,
    );
  });

  it("un'API che non risponde lo dice, senza inventare giorni", async () => {
    vi.spyOn(defaultApiClient, "getSourceHealthHistory").mockRejectedValue(
      new Error("giù"),
    );
    render(<SourceHistoryTimeline source="dpc" />);
    await waitFor(() =>
      expect(screen.getByText("storico non disponibile")).toBeInTheDocument(),
    );
    expect(screen.queryByRole("list")).toBeNull();
  });
});
