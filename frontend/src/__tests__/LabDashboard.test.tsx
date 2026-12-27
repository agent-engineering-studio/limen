import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LabDashboardPage } from "../components/lab/LabDashboardPage";
import { ApiClient } from "../lib/api-client";
import {
  compactTokens,
  decisionsSince,
  decisionTone,
  labApi,
  lessons,
  nextAiJob,
  percent,
  runCounts,
  runsByDay,
  stackByDay,
} from "../lib/lab-dashboard";
import type {
  LabAiActivity,
  LabAiDecision,
  LabAiJob,
  LabAiJobs,
  LabAiUsage,
  LabChampion,
  LabOverview,
  LabTerritory,
  LabTimeline,
} from "../lib/lab-types";
import { pageFromHash, redirectOf } from "../lib/navigation";
import { render, screen, waitFor } from "../test-utils";
import type { StatoLab } from "../types";

const ORA = "2026-12-08T12:00:00+00:00";

const job = (over: Partial<LabAiJob>): LabAiJob => ({
  job_id: "limen-lab-planner",
  description: "Il planner del laboratorio.",
  kind: "daily",
  interval_minutes: null,
  hour_utc: 7,
  minute: 0,
  next_run_at: "2026-12-09T07:00:00+00:00",
  overdue: false,
  last_run: null,
  ...over,
});

const JOBS: LabAiJobs = {
  generated_at: ORA,
  service_heartbeat_at: ORA,
  jobs: [
    job({
      last_run: {
        started_at: "2026-12-08T07:00:00+00:00",
        finished_at: "2026-12-08T07:01:00+00:00",
        status: "error",
        duration_s: 60,
        error: "BudgetSuperatoError: tetto mensile del budget LLM raggiunto",
        model: "claude-haiku-5-5",
      },
    }),
    job({
      job_id: "limen-briefing-enrichment",
      description: "Racconta le regioni.",
      kind: "interval",
      interval_minutes: 10,
      hour_utc: null,
      minute: null,
      next_run_at: "2026-12-08T12:05:00+00:00",
    }),
    job({
      job_id: "limen-lab-decider",
      description: "Decide su proposte, esperimenti e parametri dentro i cancelli; ricorda gli esiti.",
      kind: "interval",
      interval_minutes: 60,
      hour_utc: null,
      minute: null,
      next_run_at: "2026-12-08T13:00:00+00:00",
    }),
    job({
      job_id: "limen-live-eval",
      description: "Verifica gli agenti su un modello vero.",
      kind: "weekly",
      hour_utc: 5,
      minute: 30,
      weekday: 6,
      next_run_at: "2026-12-13T05:30:00+00:00",
      last_run: {
        started_at: "2026-12-06T05:30:00+00:00",
        finished_at: "2026-12-06T05:31:00+00:00",
        status: "ok",
        duration_s: 60,
        error: null,
        model: null,
        verdict: "inconclusive",
        gates: [
          { gate: "G3", verdict: "inconclusive", reasons: ["ground_truth: non eseguita, endpoint non raggiungibile"] },
        ],
      },
    }),
  ],
};

const USAGE: LabAiUsage = {
  month: "2026-12",
  cap_used_percent: 6,
  paused: false,
  resumes_on: null,
  calls: 40,
  input_tokens: 1000,
  output_tokens: 500,
  by_role: [{ key: "Planner", calls: 4, input_tokens: 100, output_tokens: 50 }],
  by_model: [],
};

const OVERVIEW: LabOverview = {
  verified_events: 312,
  compared_events: 280,
  proposals: 17,
  experiments_total: 95,
  experiments_month: 12,
  active_parameters: 2,
};

const TERRITORY: LabTerritory = {
  hazard: "landslide",
  hit_window_hours: 72,
  levels: [{ level: 1, min_events: 3, min_lift: 0 }],
  regions: [
    { aoi_id: "it-liguria", name: "Liguria", events: 30, hit_rate: 0.6, base_rate: 0.2, maturity: 3 },
    { aoi_id: "it-molise", name: "Molise", events: 0, hit_rate: null, base_rate: null, maturity: null },
  ],
  curve: [
    { month: "2026-10", events: 10, hit_rate: 0.5, base_rate: 0.3 },
    { month: "2026-11", events: 30, hit_rate: 0.6, base_rate: 0.2 },
  ],
};

const CHAMPION: LabChampion = {
  hazards: [
    {
      hazard: "landslide",
      champion: "V1",
      challenger_version: "7",
      challenger_seen_at: ORA,
      promoted: false,
      gate: [
        { id: "spatial_cv", value: null, threshold: null, passed: true },
        { id: "backtest_hit_rate", value: 0.5, threshold: 0.7, passed: false },
        { id: "backtest_far", value: null, threshold: 0.3, passed: null },
        { id: "backtest_lead_hours", value: null, threshold: 18, passed: null },
      ],
    },
  ],
};

const ACTIVITY: LabAiActivity = {
  days: 30,
  rows: [
    { day: "2026-12-07", role: "Planner", tokens: 1200 },
    { day: "2026-12-07", role: "Briefing", tokens: 800 },
    { day: "2026-12-08", role: "Planner", tokens: 400 },
    { day: "2026-12-08", role: "Decider", tokens: 300 },
  ],
};

const TIMELINE: LabTimeline = {
  days: 30,
  runs: [
    {
      id: 5,
      name: "Frane · Liguria 2019",
      issue: 894,
      hazard: "landslide",
      command: "backtest",
      state: "finito",
      created_at: "2026-12-01T00:00:00+00:00",
      started_at: "2026-12-01T01:00:00+00:00",
      finished_at: "2026-12-01T05:00:00+00:00",
    },
  ],
};

const DECISIONS: LabAiDecision[] = [
  {
    id: 1,
    decided_at: ORA,
    subject_kind: "experiment",
    subject_id: 5,
    subject_label: "Frane · Liguria 2019",
    decision: "go",
    rationale_it: "Prende più eventi a pari carico.",
    gate_passed: true,
    model: "claude-sonnet-5-5",
    outcome: "confirmed",
    outcome_at: ORA,
    outcome_note: null,
  },
  {
    id: 2,
    decided_at: ORA,
    subject_kind: "planner_proposal",
    subject_id: 9,
    subject_label: "Soglia incendi",
    decision: "reject",
    rationale_it: "Fuori dallo spazio dei parametri.",
    gate_passed: null,
    model: null,
    outcome: "reverted",
    outcome_at: ORA,
    outcome_note: "Rimessa in coda dopo la revisione.",
    actor: "lab-runner:gate",
    hazard_type: "wildfire",
    region: "Sardegna",
    confidence: 0.8,
  },
];

const STATO = {
  generated_at: ORA,
  control: { paused: false, changed_at: null, changed_by: null },
  health: { state: "ok" },
  runs: [
    {
      id: 7,
      name: "Benchmark frane · settimana 50",
      issue: 884,
      hazard: "landslide",
      command: "benchmark",
      state: "in_corso",
      progress: 0.4,
    },
    { id: 8, name: "Halving · Liguria", issue: null, command: "backtest", state: "in_coda", progress: null },
  ],
  planner: {},
} as unknown as StatoLab;

type Metodi = Record<string, () => Promise<unknown>>;

function mockApi(over: Partial<Metodi> = {}): void {
  const base: Metodi = {
    getStatoLab: async () => STATO,
    getLabAiJobs: async () => JOBS,
    getLabAiUsage: async () => USAGE,
    getLabAiActivity: async () => ACTIVITY,
    getLabOverview: async () => OVERVIEW,
    getLabTerritory: async () => TERRITORY,
    getLabChampion: async () => CHAMPION,
    getLabTimeline: async () => TIMELINE,
    getLabPlannerSessions: async () => ({
      sessions: [
        {
          id: 3,
          hazard: "landslide",
          proposer: "model",
          model: "claude-haiku-5-5",
          outcome: "call_error",
          mode: null,
          requests: 0,
          registered: 0,
          enqueued: 0,
          rejected: 0,
          duplicates: 0,
          over_cap: 0,
          errors: ["TimeoutError: il gateway non ha risposto"],
          recorded_at: ORA,
        },
      ],
    }),
    getLabAiDecisions: async () => DECISIONS,
    getLabForecastChecks: async () => ({ generated_at: ORA, checks: [] }),
    getLabScheduledChecks: async () => ({ generated_at: ORA, checks: [] }),
    getLabObjectives: async () => ({ generated_at: ORA, objectives: [] }),
  };
  for (const [nome, fn] of Object.entries({ ...base, ...over })) {
    vi.spyOn(labApi as unknown as Metodi, nome).mockImplementation(fn!);
  }
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.restoreAllMocks());

describe("la dashboard #/lab", () => {
  it("mostra i numeri dell'API, senza dollari", async () => {
    mockApi();
    render(<LabDashboardPage />);
    expect((await screen.findAllByText("312")).length).toBeGreaterThan(0);
    expect(screen.getByText("90 % dei verificati")).toBeInTheDocument();
    expect(screen.getByText("6 % del tetto mensile")).toBeInTheDocument();
    expect(screen.getByText(/^1[.,]?500$/)).toBeInTheDocument();
    expect(screen.getByText("Laboratorio attivo")).toBeInTheDocument();
    // Le fasi del ciclo sono nodi del diagramma, la quinta è la decisione dell'AI.
    const quinta = screen.getAllByLabelText(/^Fase 5: Decisione AI, 2\./);
    expect(quinta[0]).toHaveAttribute("role", "button");
    expect(quinta[0]).toHaveAttribute("aria-pressed", "false");
    await screen.findByText("Liguria");
    expect(screen.getByText("60 %")).toBeInTheDocument();
    expect(screen.getAllByText(/non ancora misurato/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Molise/)).toBeInTheDocument();
    expect((await screen.findAllByText("ML v7")).length).toBeGreaterThan(0);
    // Un cancello senza misura è «non misurato», non un «non superato».
    expect(screen.getAllByLabelText(/non misurato/).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByLabelText("Frane, Backtest: eventi presi: non superato 50 %")).toBeInTheDocument();
    expect((await screen.findAllByText("Planner")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Decisore AI").length).toBeGreaterThan(0);
    expect(screen.getByText("Verifica degli agenti")).toBeInTheDocument();
    expect(screen.getByText("ogni domenica 05:30 UTC")).toBeInTheDocument();
    expect(screen.getAllByText("inconcludente").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Decisore").length).toBeGreaterThan(0);
    expect(screen.getByText("errore del modello")).toBeInTheDocument();
    expect(screen.getByText("Prende più eventi a pari carico.")).toBeInTheDocument();
    expect(screen.getByText("cancello automatico")).toBeInTheDocument();
    expect(screen.getByText("Sardegna")).toBeInTheDocument();
    expect(screen.getByText("fiducia 80 %")).toBeInTheDocument();
    const lezioni = screen.getByLabelText("Lezioni");
    expect(lezioni.textContent).toContain("1 confermate");
    expect(lezioni.textContent).toContain("1 annullate");
    expect(lezioni.textContent).toContain("0 in attesa");
    expect(await screen.findByText("Benchmark frane · settimana 50")).toBeInTheDocument();
    expect(screen.getByLabelText("Benchmark frane · settimana 50: 40 %")).toBeInTheDocument();
    expect(screen.getByText("Halving · Liguria")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\$|USD|dollar/i);
  });

  it("dice quando non c'è ancora niente", async () => {
    mockApi({
      getLabAiDecisions: async () => [],
      getLabAiActivity: async () => ({ days: 30, rows: [] }),
      getLabTimeline: async () => ({ days: 30, runs: [] }),
      getLabPlannerSessions: async () => ({ sessions: [] }),
      getLabTerritory: async () => ({ ...TERRITORY, regions: [TERRITORY.regions[1]!], curve: [] }),
      getStatoLab: async () => ({ ...STATO, runs: [] }),
    });
    render(<LabDashboardPage />);
    expect(await screen.findByText("L'AI non ha ancora preso decisioni.")).toBeInTheDocument();
    expect(screen.getByText(/Nessuna chiamata ai modelli/)).toBeInTheDocument();
    expect(screen.getByText("Nessuna corsa negli ultimi 30 giorni.")).toBeInTheDocument();
    expect(screen.getByText("Il planner non ha ancora fatto sessioni.")).toBeInTheDocument();
    expect(screen.getAllByText(/Ancora nessun evento confrontato/).length).toBeGreaterThan(0);
    expect(await screen.findByText("Nessuna corsa in corso o in coda.")).toBeInTheDocument();
  });

  it("ogni sezione mostra il suo errore e le altre restano", async () => {
    const giu = async (): Promise<never> => {
      throw new Error("giù");
    };
    mockApi({ getLabAiJobs: giu, getLabTerritory: giu, getLabAiDecisions: giu });
    render(<LabDashboardPage />);
    await waitFor(() => expect(screen.getAllByRole("alert").length).toBe(3));
    expect(screen.getAllByText("312").length).toBeGreaterThan(0);
    expect(screen.getByText(/Prossima AI: nessun job AI/)).toBeInTheDocument();
  });

  it("parla inglese con l'interruttore", async () => {
    mockApi();
    render(<LabDashboardPage />, { lingua: "en" });
    expect(await screen.findByText("The AI's decisions")).toBeInTheDocument();
    expect(screen.getByText("Tokens this month")).toBeInTheDocument();
    expect(screen.getByText("6 % of the monthly cap")).toBeInTheDocument();
  });
});

describe("le decisioni dell'AI dal client", () => {
  it("legge il wrapper; un 404 è una lista vuota, un 500 un errore", async () => {
    const risposta = (status: number, body = "{}"): typeof fetch =>
      (async () => new Response(body, { status })) as typeof fetch;
    const pieno = new ApiClient({
      baseUrl: "http://x",
      fetchImpl: risposta(200, JSON.stringify({ decisions: DECISIONS })),
    });
    expect(await pieno.getLabAiDecisions()).toHaveLength(2);
    const vuoto = new ApiClient({ baseUrl: "http://x", fetchImpl: risposta(404) });
    expect(await vuoto.getLabAiDecisions()).toEqual([]);
    const rotto = new ApiClient({ baseUrl: "http://x", fetchImpl: risposta(500) });
    await expect(rotto.getLabAiDecisions()).rejects.toThrow();
  });
});

describe("la rotta", () => {
  it("#/lab apre la dashboard, #/laboratorio ci rimanda, le schede restano", () => {
    expect(pageFromHash("#/lab")).toBe("lab");
    expect(redirectOf("#/laboratorio")).toBe("#/lab");
    expect(redirectOf("#/lab")).toBeNull();
    expect(pageFromHash("#/laboratorio/stato")).toBe("laboratorio");
    expect(redirectOf("#/laboratorio/storia?issue=7")).toBeNull();
  });
});

describe("le funzioni pure", () => {
  it("il prossimo job è il più vicino", () => {
    expect(nextAiJob(JOBS.jobs)?.job_id).toBe("limen-briefing-enrichment");
    expect(nextAiJob([job({ next_run_at: null })])).toBeNull();
  });

  it("una quota assente non è zero", () => {
    expect(percent(null, "non misurato")).toBe("non misurato");
    expect(percent(0, "non misurato")).toBe("0 %");
  });

  it("impila i token per giorno", () => {
    const s = stackByDay(ACTIVITY);
    expect(s.days).toEqual(["2026-12-07", "2026-12-08"]);
    expect(s.max).toBe(2000);
  });

  it("conta le corse per giorno e per stato, con i giorni vuoti a zero", () => {
    const r = runsByDay(TIMELINE.runs, new Date("2026-12-10T12:00:00Z"), 30);
    expect(r.days).toHaveLength(30);
    expect(r.days[r.days.length - 1]).toBe("2026-12-10");
    expect(r.values["2026-12-01"]).toEqual({ finito: 1 });
    expect(r.max).toBe(1);
    // Fuori dalla finestra non conta.
    expect(runsByDay(TIMELINE.runs, new Date("2027-02-01T00:00:00Z"), 30).max).toBe(0);
    expect(runCounts([{ state: "finito" }, { state: "finito" }, { state: "in_coda" }])).toEqual({
      finito: 2,
      in_coda: 1,
    });
  });

  it("le decisioni della settimana e il loro tono", () => {
    const vecchia = { ...DECISIONS[0]!, id: 9, decided_at: "2026-11-01T00:00:00+00:00" };
    expect(decisionsSince([...DECISIONS, vecchia], new Date("2026-12-09T00:00:00Z"), 7)).toHaveLength(2);
    expect(decisionTone("go")).toBe("is-ok");
    expect(decisionTone("no_go")).toBe("is-ko");
    expect(decisionTone("inconclusive")).toBe("is-wait");
  });

  it("i token in forma compatta, mai in dollari", () => {
    expect(compactTokens(1_047_634, "it-IT")).toBe("1,05 M");
    expect(compactTokens(361_225, "en")).toBe("361 k");
    expect(compactTokens(950, "it-IT")).toBe("950");
  });

  it("conta le lezioni", () => {
    expect(lessons(DECISIONS)).toEqual({ confirmed: 1, reverted: 1, pending: 0 });
  });
});
