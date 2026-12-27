import { describe, expect, it } from "vitest";

import { LabForecastChecks } from "../components/lab/LabForecastChecks";
import type { LabForecastCheck } from "../lib/lab-types";
import { render, screen } from "../test-utils";

const check = (over: Partial<LabForecastCheck>): LabForecastCheck => ({
  id: "acceptance_flood",
  issue: 345,
  hazard: "flood",
  title: { it: "Collaudo alluvioni", en: "Flood acceptance" },
  waits_for: { it: "30 eventi", en: "30 events" },
  criterion: { it: "Il 90 % colto", en: "90 % caught" },
  next_step: { it: "leggere il verdetto", en: "read the verdict" },
  every: "week",
  repeats: false,
  state: "waiting",
  reason: null,
  newest_run_state: null,
  needs_decision: false,
  progress: [
    { fact: "events_flood", value: 12, needed: 30 },
    { fact: "episodes_flood", value: null, needed: 10 },
  ],
  next_due: null,
  closed: null,
  last_run: null,
  ...over,
});

describe("i controlli sulle previsioni", () => {
  it("dice quanto manca, e «non misurato» invece di zero", () => {
    render(<LabForecastChecks checks={[check({})]} />);
    expect(screen.getByText("in attesa")).toBeInTheDocument();
    expect(screen.getByText("12 / 30")).toBeInTheDocument();
    expect(screen.getByText("non misurato")).toBeInTheDocument();
    expect(screen.getByText(/Il 90 % colto/)).toBeInTheDocument();
  });

  it("tiene l'ultimo rapporto quando la corsa dopo fallisce, e dice che cosa non si legge", () => {
    const c = check({
      state: "unknown",
      reason: { it: "non si legge: il registro degli eventi", en: "not readable" },
      newest_run_state: "fallito",
      last_run: { id: 41, state: "finito", finished_at: "2026-12-29T10:00:00Z", outcome: "GO" },
    });
    render(<LabForecastChecks checks={[c]} />);
    expect(screen.getByText("non si legge: il registro degli eventi")).toBeInTheDocument();
    expect(screen.getByText("l'ultima corsa è fallita")).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveTextContent("29/12/26");
  });

  it("chiede la decisione e porta all'ultimo rapporto, anche in inglese", () => {
    const c = check({
      state: "inconclusive",
      needs_decision: true,
      last_run: { id: 41, state: "finito", finished_at: "2026-12-29T10:00:00Z", outcome: "inconclusive" },
      next_due: "2027-01-04T00:00:00Z",
    });
    render(<LabForecastChecks checks={[c]} />, { lingua: "en" });
    expect(screen.getByText("too few cases")).toBeInTheDocument();
    expect(screen.getByText("a decision is needed")).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", "#/laboratorio/esperimenti");
  });
});
