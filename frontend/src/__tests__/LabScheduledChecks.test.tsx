import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LabDashboardPage } from "../components/lab/LabDashboardPage";
import { LabScheduledChecks } from "../components/lab/LabScheduledChecks";
import { labApi } from "../lib/lab-dashboard";
import type { LabScheduledCheck } from "../lib/lab-types";
import { render, screen, within } from "../test-utils";

const ORA = new Date("2026-12-09T10:00:00Z");

const check = (over: Partial<LabScheduledCheck>): LabScheduledCheck => ({
  name: "#891 Verifica di produzione · frane",
  issue: 891,
  command: "production-check",
  hazard: "landslide",
  cadence: "week",
  not_before: null,
  prerequisites: [],
  next_due: "2026-12-14T00:00:00+00:00",
  overdue: false,
  last_run: {
    id: 41,
    name: "#891 Verifica di produzione · frane · 2026-W50",
    state: "finito",
    finished_at: "2026-12-08T03:00:00+00:00",
    outcome: "NO-GO",
    decision: null,
  },
  ...over,
});

const CHECKS: LabScheduledCheck[] = [
  check({}),
  check({
    name: "#891 Checkpoint produzione frane v1.1",
    cadence: "once",
    not_before: "2026-12-11T14:00:00+00:00",
    next_due: "2026-12-11T14:00:00+00:00",
    last_run: null,
  }),
  check({
    name: "#870 Report del planner",
    issue: 870,
    command: "planner-report",
    hazard: null,
    overdue: true,
    next_due: "2026-12-07T00:00:00+00:00",
    last_run: {
      id: 42,
      name: "#870 Report del planner · 2026-W49",
      state: "finito",
      finished_at: "2026-12-01T03:00:00+00:00",
      outcome: "inconclusive",
      decision: "GO",
    },
  }),
  check({
    name: "#876 Benchmark dopo le serie",
    issue: 876,
    command: "benchmark",
    cadence: "once",
    next_due: null,
    prerequisites: ["#876 Serie A"],
    last_run: {
      id: 43,
      name: "#876 Benchmark dopo le serie",
      state: "finito",
      finished_at: "2026-12-02T03:00:00+00:00",
      outcome: null,
      decision: null,
    },
  }),
];

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.restoreAllMocks());

describe("i controlli programmati", () => {
  it("mostra cadenza, scadenza, prerequisiti ed esito in italiano", () => {
    render(<LabScheduledChecks checks={CHECKS} now={ORA} />);
    const righe = screen.getAllByRole("row");
    expect(righe).toHaveLength(5);
    expect(screen.getByText(/4 controlli · 0 falliti all'ultima corsa · 1 in ritardo/)).toBeInTheDocument();
    const settimanale = within(righe[1]!);
    expect(settimanale.getByText("ogni settimana")).toBeInTheDocument();
    expect(settimanale.getByText("NO-GO")).toHaveClass("is-ko");
    const ckpt = within(righe[2]!);
    expect(ckpt.getByText("una volta")).toBeInTheDocument();
    expect(ckpt.getByText(/non prima del/)).toBeInTheDocument();
    expect(ckpt.getByText("mai")).toBeInTheDocument();
    const planner = within(righe[3]!);
    expect(planner.getByText("inconcludente")).toHaveClass("is-wait");
    expect(planner.getByText(/in ritardo/)).toBeInTheDocument();
    expect(planner.getByText("decisione GO")).toBeInTheDocument();
    const dopo = within(righe[4]!);
    // I prerequisiti si contano, l'elenco si apre a richiesta.
    expect(dopo.getByText("dopo 1 corsa")).toBeInTheDocument();
    expect(dopo.getByText("#876 Serie A")).toBeInTheDocument();
    expect(dopo.getByText("finito")).toHaveClass("is-ok");
    expect(dopo.getByText("fatto")).toBeInTheDocument();
    // Un esito che il report non scrive non è un GO.
    expect(dopo.getByText("—")).toBeInTheDocument();
  });

  it("dice quando non ce n'è nessuno, e parla inglese", () => {
    const { unmount } = render(<LabScheduledChecks checks={[]} />);
    expect(screen.getByText("Nessun controllo programmato.")).toBeInTheDocument();
    unmount();
    render(<LabScheduledChecks checks={CHECKS} now={ORA} />, { lingua: "en" });
    expect(screen.getAllByText("weekly")).toHaveLength(2);
    expect(screen.getByText("inconclusive")).toBeInTheDocument();
  });

  it("è una sezione della dashboard, letta da /api/lab/scheduled-checks", async () => {
    const spia = vi
      .spyOn(labApi, "getLabScheduledChecks")
      .mockResolvedValue({ generated_at: ORA.toISOString(), checks: CHECKS });
    render(<LabDashboardPage />);
    expect(await screen.findByText("Controlli programmati")).toBeInTheDocument();
    expect(await screen.findByText("#870 Report del planner")).toBeInTheDocument();
    expect(spia).toHaveBeenCalled();
  });
});
