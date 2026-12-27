import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import OsservatorioPage, {
  intervallo,
  pct,
  periodo,
  quota,
  rapporto,
  urlReport,
} from "../components/OsservatorioPage";
import { defaultApiClient } from "../lib/api-client";
import { MENU_PUBBLICO, pageFromHash, vociAttive } from "../lib/navigation";
import { render } from "../test-utils";
import type { LetturaOss, Osservatorio } from "../types";

const LETTURA: LetturaOss = {
  threshold: 0.42,
  events: 11,
  hit_rate: { value: 0.8, numerator: 8, denominator: 10 },
  hit_rate_lead: { value: 0.7778, numerator: 7, denominator: 9 },
  base_rate: {
    value: 0.1,
    numerator: null,
    denominator: 1000,
    definition: "alert_load",
  },
  lift: 8,
  alert_load: { value: 0.1, numerator: null, denominator: 1000 },
  far: { value: 0.8, numerator: null, denominator: null },
  precision: 0.2,
  pr_auc: 0.31,
  lead_time: {
    kind: "caught_by_days",
    denominator: 10,
    days: { "1": 7, "2": 2 },
  },
};

const DATI: Osservatorio = {
  generated_at: "2026-12-08T10:00:00+00:00",
  degraded: [],
  champion: { engine: "deterministic", mode: "shadow", promotion: "operator" },
  hazards: [
    {
      hazard: "landslide",
      live: {
        source: "verifiche",
        unit: "event",
        period: {
          from: "2026-11-02T00:00:00+00:00",
          to: "2026-11-06T00:00:00+00:00",
        },
        events: 4,
        unverifiable: 1,
        hit_rate: { value: 0.75, numerator: 3, denominator: 4 },
        base_rate: {
          value: 0.25,
          numerator: 1,
          denominator: 4,
          definition: "background_moderate",
        },
        lift: 3,
        anticipated: { value: 0.5, numerator: 2, denominator: 4 },
        missed: 1,
        far: null,
        alert_load: null,
        lead_time: { kind: "median_hours", value: 30, n: 2 },
        interval: null,
      },
      benchmark: {
        source: "benchmark",
        unit: "comune_day",
        experiment_id: 3,
        name: "#826 frane",
        finished_at: "2026-12-03T00:00:00+00:00",
        test_period: { from: "2025-01-01", to: "2025-06-30", days: 181 },
        calibration_period: null,
        manifest: "benchmark_landslide_abc.manifest.json",
        champion: "v1",
        engines: [
          {
            engine: "v1",
            role: "champion",
            at_fixed_load: LETTURA,
            at_public_thresholds: null,
            interval_hit_rate: { estimate: 0.8, low: 0.6, high: 0.95 },
            interval_hit_rate_lead: { estimate: 0.77, low: 0.5, high: 0.9 },
            interval_public_hit_rate: null,
            gate: null,
            difference: null,
            non_regression: null,
          },
          {
            engine: "ml",
            role: "challenger",
            at_fixed_load: LETTURA,
            at_public_thresholds: null,
            interval_hit_rate: null,
            interval_hit_rate_lead: null,
            interval_public_hit_rate: null,
            gate: { outcome: "GO", reasons: [] },
            difference: { estimate: 0.05, low: -0.01, high: 0.1 },
            non_regression: true,
          },
        ],
        decision: null,
        decision_note: null,
      },
      backtest: null,
    },
    { hazard: "flood", live: null, benchmark: null, backtest: null },
    { hazard: "wildfire", live: null, benchmark: null, backtest: null },
  ],
  experiments: [
    {
      id: 3,
      name: "#826 frane",
      hazard: "landslide",
      command: "benchmark",
      issue: 826,
      status: "finito",
      finished_at: "2026-12-03T00:00:00+00:00",
      metric: { key: "hit_rate_lead_at_fixed_load", value: 0.77 },
      decision: "NO-GO",
      decision_note: "campione piccolo",
      decision_at: "2026-12-04T00:00:00+00:00",
      commit: "abc1234def",
      report_url: "/api/lab/esperimenti/3/report",
    },
    {
      id: 8,
      name: "in coda",
      hazard: null,
      command: "verifications-report",
      issue: null,
      status: "in_coda",
      finished_at: null,
      metric: null,
      decision: null,
      decision_note: null,
      decision_at: null,
      commit: null,
      report_url: null,
    },
  ],
};

afterEach(() => vi.restoreAllMocks());

describe("pure", () => {
  it("non misurato è un trattino, mai zero", () => {
    expect(pct(null)).toBe("—");
    expect(pct(0)).toBe("0.0 %");
    expect(quota({ value: null, numerator: 0, denominator: 0 }, "su")).toBe(
      "—",
    );
    expect(quota({ value: 0.75, numerator: 3, denominator: 4 }, "su")).toBe(
      "75.0 % (3 su 4)",
    );
    expect(
      quota({ value: 0.1, numerator: null, denominator: 1000 }, "su"),
    ).toBe("10.0 %");
    expect(rapporto(null)).toBe("—");
    expect(rapporto(3)).toBe("×3.0");
  });

  it("un intervallo assente si dice, non si sottintende", () => {
    expect(intervallo(null, "intervallo non disponibile")).toBe(
      "intervallo non disponibile",
    );
    expect(intervallo({ estimate: 0.7, low: 0.5, high: 0.9 }, "x")).toBe(
      "[50.0 % – 90.0 %]",
    );
  });

  it("il periodo porta i giorni quando ci sono", () => {
    expect(periodo(null, "giorni")).toBe("—");
    expect(
      periodo({ from: "2025-01-01", to: "2025-06-30", days: 181 }, "giorni"),
    ).toBe("2025-01-01 → 2025-06-30 (181 giorni)");
  });

  it("il report si scarica dall'API", () => {
    expect(urlReport(DATI.experiments[0]!, "https://x.it/")).toBe(
      "https://x.it/api/lab/esperimenti/3/report",
    );
    expect(urlReport(DATI.experiments[1]!, "https://x.it")).toBeNull();
  });

  it("la rotta sta nella modalità Ricerca", () => {
    expect(pageFromHash("#/osservatorio")).toBe("osservatorio");
    expect(vociAttive(MENU_PUBBLICO, "osservatorio")[0]).toBe("laboratory");
  });
});

describe("OsservatorioPage", () => {
  it("mette il tasso di base accanto al hit rate, con denominatore e periodo", async () => {
    vi.spyOn(defaultApiClient, "getOsservatorio").mockResolvedValue(DATI);
    render(<OsservatorioPage />);
    const live = await screen.findByRole("region", {
      name: "Verifiche dal vivo",
    });
    expect(within(live).getByText("75.0 % (3 su 4)")).toBeInTheDocument();
    expect(
      within(live).getByText(/Tasso di base \(comune già ≥ Moderato/),
    ).toBeInTheDocument();
    expect(within(live).getByText("25.0 % (1 su 4)")).toBeInTheDocument();
    expect(within(live).getByText("×3.0")).toBeInTheDocument();
    expect(
      within(live).getByText(/2026-11-02 → 2026-11-06/),
    ).toBeInTheDocument();
    expect(
      within(live).getByText("non misurato da questa fonte"),
    ).toBeInTheDocument();
    // Le verifiche non danno intervalli: lo dicono.
    expect(
      within(live).getAllByText("intervallo non disponibile").length,
    ).toBeGreaterThan(0);
  });

  it("mostra gli intervalli bootstrap del benchmark e non promuove nessuno", async () => {
    vi.spyOn(defaultApiClient, "getOsservatorio").mockResolvedValue(DATI);
    render(<OsservatorioPage />);
    const bench = await screen.findByRole("region", {
      name: "Benchmark champion–challenger",
    });
    expect(within(bench).getByText("[50.0 % – 90.0 %]")).toBeInTheDocument();
    expect(
      within(bench).getByText(/2025-01-01 → 2025-06-30 \(181 giorni\)/),
    ).toBeInTheDocument();
    expect(within(bench).getByText(/GO/)).toBeInTheDocument();
    expect(within(bench).getByText("non ancora decisa")).toBeInTheDocument();
    expect(
      screen.getByText(/un gate superato non promuove niente/),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText("Nessuna misura per questo pericolo."),
    ).toHaveLength(2);
  });

  it("il registro ha metrica, decisione con nota e link al report", async () => {
    vi.spyOn(defaultApiClient, "getOsservatorio").mockResolvedValue(DATI);
    render(<OsservatorioPage />);
    const registro = await screen.findByRole("table", {
      name: "Registro degli esperimenti",
    });
    expect(
      within(registro).getByText(
        "hit rate con anticipo, a carico fisso: 77.0 %",
      ),
    ).toBeInTheDocument();
    expect(within(registro).getByText("NO-GO")).toBeInTheDocument();
    expect(within(registro).getByText("campione piccolo")).toBeInTheDocument();
    const link = within(registro).getByRole("link", { name: /Markdown/ });
    expect(link.getAttribute("href")).toMatch(
      /\/api\/lab\/esperimenti\/3\/report$/,
    );
    expect(
      within(registro).getByRole("link", { name: "#826" }),
    ).toHaveAttribute(
      "href",
      "https://github.com/agent-engineering-studio/limen/issues/826",
    );
  });

  it("parla inglese", async () => {
    vi.spyOn(defaultApiClient, "getOsservatorio").mockResolvedValue(DATI);
    render(<OsservatorioPage />, { lingua: "en" });
    expect(
      await screen.findByRole("region", { name: "Live checks" }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText("interval not available").length,
    ).toBeGreaterThan(0);
  });

  it("dice quando una lettura non è riuscita", async () => {
    vi.spyOn(defaultApiClient, "getOsservatorio").mockResolvedValue({
      ...DATI,
      degraded: ["verifiche"],
    });
    render(<OsservatorioPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Lettura non riuscita: verifiche/,
    );
  });

  it("un errore dell'API è un avviso, non una pagina vuota", async () => {
    vi.spyOn(defaultApiClient, "getOsservatorio").mockRejectedValue(
      new Error("giù"),
    );
    render(<OsservatorioPage />);
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Impossibile leggere l'osservatorio.",
      ),
    );
  });
});
