import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LabDashboardPage } from "../components/lab/LabDashboardPage";
import { achieved, formatGap, LabObjectives } from "../components/lab/LabObjectives";
import { labApi } from "../lib/lab-dashboard";
import type { LabObjective, LabObjectiveCriterion } from "../lib/lab-types";
import { render, screen, within } from "../test-utils";

const crit = (over: Partial<LabObjectiveCriterion>): LabObjectiveCriterion => ({
  id: "recall_72h",
  metric: "anticipated.share_gated",
  relative: false,
  direction: "at_least",
  target: 0.8,
  latest: 0.74,
  best: 0.83,
  gap: 0.06,
  met: false,
  ...over,
});

const FRANA: LabObjective = {
  id: "landslide_712",
  epic: 712,
  hazard: "landslide",
  title: "Frana: ≥ 80 % delle frane entro 72 h con ≤ 10 % di comuni-giorno in allerta (in produzione)",
  campaign: "landslide",
  status: "below",
  current_stage: "production",
  stages: [
    {
      id: "production",
      title: "In produzione: comuni presi entro 72 h e carico a +24 h",
      command: "production-check",
      parameters: { LIMEN_PRODUCTION_CHECK_HAZARD: "landslide" },
      window: "operation",
      status: "below",
      run_id: 41,
      measured_at: "2026-12-08T03:00:00+00:00",
      official_runs: 2,
      criteria: [
        crit({}),
        crit({
          id: "load_comune_days",
          metric: "load.plus24.share_gated",
          direction: "at_most",
          target: 0.1,
          latest: 0.097,
          best: 0.09,
          gap: 0,
          met: true,
        }),
      ],
    },
  ],
};

const ALLUVIONE: LabObjective = {
  id: "flood_713",
  epic: 713,
  hazard: "flood",
  title: "Alluvione: falsi allarmi ≤ 30 %, poi 90 % entro 72 h",
  campaign: null,
  status: "not_measured",
  current_stage: "false_alarms",
  stages: [
    {
      id: "false_alarms",
      title: "Rigioco sul periodo di prova",
      command: "backtest-flood",
      parameters: {},
      window: "test",
      status: "not_measured",
      run_id: null,
      measured_at: null,
      official_runs: 0,
      criteria: [
        crit({
          id: "far",
          direction: "at_most",
          target: 0.3,
          latest: null,
          best: null,
          gap: null,
          met: null,
        }),
      ],
    },
    {
      id: "load",
      title: "In produzione: comuni-giorno in allerta",
      command: "production-check",
      parameters: {},
      window: "operation",
      status: "reached",
      run_id: 50,
      measured_at: "2026-12-08T03:00:00+00:00",
      official_runs: 1,
      criteria: [crit({ id: "load_comune_days", direction: "at_most", target: 0.1, latest: 0.05, gap: 0, met: true })],
    },
  ],
};

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.restoreAllMocks());

describe("gli obiettivi del laboratorio", () => {
  it("mostra soglia, ultimo valore, migliore, distanza e link all'epica", () => {
    render(<LabObjectives objectives={[FRANA]} />);
    const scheda = within(screen.getByRole("article"));
    expect(scheda.getByText("epica #712")).toHaveAttribute(
      "href",
      "https://github.com/agent-engineering-studio/limen/issues/712",
    );
    expect(scheda.getAllByText("sotto il traguardo")[0]).toHaveClass("is-ko");
    expect(scheda.getByText("traguardo ≥ 80 %")).toBeInTheDocument();
    expect(scheda.getByText("74 %")).toBeInTheDocument();
    expect(scheda.getByText("migliore: 83 %")).toBeInTheDocument();
    expect(scheda.getByText("manca 6 pt")).toBeInTheDocument();
    expect(scheda.getByText("tappa corrente")).toBeInTheDocument();
    expect(scheda.getByText(/production-check · produzione · misurato il/)).toBeInTheDocument();
    expect(scheda.getAllByRole("progressbar")).toHaveLength(2);
  });

  it("non misurato non è zero: nessuna barra, nessuna distanza, tappe in ordine", () => {
    render(<LabObjectives objectives={[ALLUVIONE]} />);
    const tappe = screen.getAllByRole("listitem").filter((li) => li.classList.contains("lab-objective-stage"));
    expect(tappe).toHaveLength(2);
    const prima = within(tappe[0]!);
    expect(prima.getByText("Tappa 1 di 2")).toBeInTheDocument();
    expect(prima.getByText("tappa corrente")).toBeInTheDocument();
    expect(prima.getByText("nessuna misura ufficiale", { exact: false })).toBeInTheDocument();
    expect(prima.getAllByText("non misurato").length).toBeGreaterThan(0);
    expect(prima.queryByRole("progressbar")).toBeNull();
    expect(prima.queryByText(/manca/)).toBeNull();
    expect(within(tappe[1]!).getByText("raggiunto")).toHaveClass("is-ok");
  });

  it("formati e avanzamento puri", () => {
    expect(formatGap({ id: "lead_hours", gap: 4 }, "it")).toBe("4 h");
    expect(formatGap({ id: "far", gap: 0 }, "it")).toBeNull();
    expect(formatGap({ id: "far", gap: null }, "it")).toBeNull();
    expect(achieved(crit({ latest: null }))).toBeNull();
    expect(achieved(crit({ latest: 0.4, target: 0.8 }))).toBe(50);
    expect(achieved(crit({ direction: "at_most", target: 0.1, latest: 0.2 }))).toBe(50);
    // Un esito testuale non ha barra, né raggiunto né mancato.
    expect(achieved(crit({ direction: "equals", target: "GO", latest: "NO-GO", met: false }))).toBeNull();
    expect(achieved(crit({ direction: "equals", target: "GO", latest: "GO", met: true }))).toBeNull();
  });

  it("parla inglese", () => {
    render(<LabObjectives objectives={[FRANA]} />, { lingua: "en" });
    expect(screen.getByText("epic #712")).toBeInTheDocument();
    expect(screen.getByText("6 pt to go")).toBeInTheDocument();
  });

  it("è la sezione in cima alla dashboard, letta da /api/lab/objectives", async () => {
    const spia = vi
      .spyOn(labApi, "getLabObjectives")
      .mockResolvedValue({ generated_at: "2026-12-10T00:00:00Z", objectives: [FRANA] });
    render(<LabDashboardPage />);
    expect(await screen.findByRole("heading", { name: "Obiettivi" })).toBeInTheDocument();
    expect(await screen.findByText("epica #712")).toBeInTheDocument();
    expect(spia).toHaveBeenCalled();
  });
});
