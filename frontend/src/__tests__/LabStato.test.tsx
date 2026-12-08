import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import LabStato, {
  durata,
  hrefImpronta,
  hrefIssue,
  risorse,
} from "../components/LabStato";
import LabStoria, {
  chiaveDaTesto,
  chiaveStoria,
} from "../components/LabStoria";
import { scheda } from "../components/LaboratorioPage";
import { defaultApiClient } from "../lib/api-client";
import { render as renderLingua } from "../test-utils";
import type { CorsaLab, StatoLab, StoriaLab } from "../types";

function corsa(over: Partial<CorsaLab>): CorsaLab {
  return {
    id: 7,
    name: "C9 Liguria +24 h",
    issue: 712,
    hazard: "landslide",
    command: "backtest",
    state: "in_corso",
    priority: 0,
    attempt: 2,
    runner: "lab:1",
    queued_at: "2026-12-08T06:00:00Z",
    started_at: "2026-12-08T08:00:00Z",
    finished_at: null,
    heartbeat_at: "2026-12-08T09:59:40Z",
    waiting_s: null,
    duration_s: 7200,
    heartbeat_age_s: 20,
    progress: 0.25,
    stage: "replay",
    requires: [],
    fingerprint: "abcdef0123456789",
    identity: "id",
    resources: { picco_gb: 1.7 },
    exit_code: null,
    error: null,
    over_timeout: false,
    stale_heartbeat: false,
    ...over,
  };
}

const BUDGET = {
  proposed: 10,
  proposed_cap: 10,
  proposals_left: 0,
  enqueued: 1,
  enqueued_cap: 3,
  enqueue_left: 2,
};

function stato(over: Partial<StatoLab> = {}): StatoLab {
  return {
    generated_at: "2026-12-08T10:00:00Z",
    health: {
      state: "ok",
      last_heartbeat_at: "2026-12-08T09:59:40Z",
      last_started_at: "2026-12-08T08:00:00Z",
      last_finished_at: null,
      last_activity_at: "2026-12-08T09:59:40Z",
      idle_s: 20,
      running: 1,
      queued: 1,
      failed_24h: 1,
      lease_s: 300,
      timeout_s: 86400,
      alerts: [],
    },
    runs: [
      corsa({}),
      corsa({
        id: 8,
        name: "C9 Lombardia",
        state: "in_coda",
        attempt: 0,
        started_at: null,
        duration_s: null,
        waiting_s: 5400,
        progress: null,
        resources: null,
        fingerprint: null,
        requires: ["C9 Liguria +24 h"],
      }),
      corsa({
        id: 9,
        name: "Rotta",
        state: "fallito",
        progress: null,
        error: "uscito con -9",
        exit_code: -9,
        resources: { picco_gb: 2.9 },
      }),
    ],
    planner: {
      day: "2026-12-08",
      mode: "propose_only",
      caps: { max_proposals_per_day: 10, max_enqueued_per_day: 3 },
      budget: {
        model: BUDGET,
        baseline: {
          ...BUDGET,
          proposed: 0,
          proposals_left: 10,
          enqueued: 0,
          enqueue_left: 3,
        },
      },
      sessions: [
        {
          id: 1,
          hazard: "landslide",
          proposer: "model",
          model: null,
          outcome: "skipped",
          requests: 0,
          registered: 0,
          enqueued: 0,
          reasons: ["circuit breaker aperto", "over_cap:2"],
          recorded_at: "2026-12-08T03:00:00Z",
        },
      ],
      proposals: [
        {
          id: 3,
          hazard: "landslide",
          name: "planner · nodi 0,2",
          command: "backtest",
          state: "rifiutata",
          source: "qwen",
          proposer: "model",
          hypothesis: "Più nodi vicini anticipano le frane",
          evidence: ["esperimento:35"],
          reasons: ["finestra nel periodo sigillato"],
          experiment_id: null,
          decided_by: "broker",
          decided_at: "2026-12-08T03:00:00Z",
          created_at: "2026-12-08T03:00:00Z",
        },
      ],
    },
    ...over,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("stato del laboratorio (pure)", () => {
  it("scrive le durate senza inventare quelle assenti", () => {
    expect(durata(null)).toBe("—");
    expect(durata(42)).toBe("42 s");
    expect(durata(600)).toBe("10 min");
    expect(durata(3 * 3600 + 5 * 60)).toBe("3 h 05 min");
    expect(durata(50 * 3600, "g")).toBe("2 g 2 h");
  });

  it("le risorse registrate, o niente", () => {
    expect(risorse(null)).toBeNull();
    expect(risorse({})).toBeNull();
    expect(risorse({ picco_gb: 1.7, cpu_s: 30 })).toBe("1.70 GB · cpu_s 30");
  });

  it("i link alla storia", () => {
    expect(hrefImpronta("abcdef0123456789ffff")).toBe(
      "#/laboratorio/storia?impronta=abcdef012345",
    );
    expect(hrefIssue(712)).toBe("#/laboratorio/storia?issue=712");
  });

  it("le schede dall'hash", () => {
    expect(scheda("#/laboratorio")).toBe("esperimenti");
    expect(scheda("#/laboratorio/stato")).toBe("stato");
    expect(scheda("#/laboratorio/storia?issue=712")).toBe("storia");
    expect(scheda("#/laboratorio/benchmark")).toBe("benchmark");
  });

  it("la chiave della storia: un'issue o un'impronta esadecimale", () => {
    expect(chiaveStoria("#/laboratorio/storia?issue=712")).toEqual({
      issue: 712,
    });
    expect(chiaveStoria("#/laboratorio/storia?impronta=ABCDEF")).toEqual({
      impronta: "abcdef",
    });
    expect(chiaveStoria("#/laboratorio/storia?impronta=abc")).toBeNull();
    expect(chiaveStoria("#/laboratorio/storia?impronta=zzzzzz")).toBeNull();
    expect(chiaveStoria("#/laboratorio/storia")).toBeNull();
    expect(chiaveDaTesto(" #879 ")).toEqual({ issue: 879 });
    expect(chiaveDaTesto("deadbeef")).toEqual({ impronta: "deadbeef" });
    expect(chiaveDaTesto("")).toBeNull();
  });
});

describe("LabStato", () => {
  it("mostra salute, coda con tentativi e risorse, e il planner contro i tetti", async () => {
    vi.spyOn(defaultApiClient, "getStatoLab").mockResolvedValue(stato());
    render(<LabStato />);
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("attivo"),
    );
    expect(
      screen.getByText(/1 in corso · 1 in coda · 1 tentativi falliti/),
    ).toBeInTheDocument();
    const righe = screen.getAllByRole("row");
    const liguria = righe.find((r) =>
      r.textContent?.includes("C9 Liguria +24 h"),
    )!;
    expect(
      within(liguria).getByText("25 %", { exact: false }),
    ).toBeInTheDocument();
    expect(within(liguria).getByText("2 h 00 min")).toBeInTheDocument();
    expect(within(liguria).getByText("1.70 GB")).toBeInTheDocument();
    expect(
      within(liguria).getByRole("link", { name: "abcdef012345" }),
    ).toHaveAttribute("href", "#/laboratorio/storia?impronta=abcdef012345");
    expect(
      within(liguria).getByRole("link", { name: "storia di #712" }),
    ).toHaveAttribute("href", "#/laboratorio/storia?issue=712");
    const coda = righe.find((r) => r.textContent?.includes("C9 Lombardia"))!;
    expect(within(coda).getByText("mai partita")).toBeInTheDocument();
    expect(
      within(coda).getByText("in attesa da 1 h 30 min"),
    ).toBeInTheDocument();
    expect(within(coda).getByText("non registrate")).toBeInTheDocument();
    expect(
      within(coda).getByText("dopo: C9 Liguria +24 h"),
    ).toBeInTheDocument();
    expect(screen.getByText("uscito con -9")).toBeInTheDocument();

    expect(screen.getByText(/Solo proposte/)).toBeInTheDocument();
    expect(screen.getByText(/10 di 10 · tetto raggiunto/)).toBeInTheDocument();
    expect(screen.getByText(/1 di 3 · ne restano 2/)).toBeInTheDocument();
    expect(screen.getByText("saltata")).toBeInTheDocument();
    expect(screen.getByText("circuit breaker aperto")).toBeInTheDocument();
    expect(screen.getByText("2 oltre il tetto del giorno")).toBeInTheDocument();
    expect(
      screen.getByText("finestra nel periodo sigillato"),
    ).toBeInTheDocument();
    expect(screen.getByText(/prove: esperimento:35/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("la pausa dell'operatore si legge come testo, non solo come colore", async () => {
    const s = stato();
    s.control = {
      paused: true,
      changed_at: "2026-12-08T09:00:00Z",
      changed_by: "cli:gzileni",
    };
    vi.spyOn(defaultApiClient, "getStatoLab").mockResolvedValue(s);
    render(<LabStato />);
    expect(await screen.findByText("in pausa")).toBeInTheDocument();
    expect(screen.getByText(/messa da cli:gzileni/)).toBeInTheDocument();
  });

  it("senza pausa non c'è l'avviso", async () => {
    const s = stato();
    s.control = { paused: false, changed_at: null, changed_by: null };
    vi.spyOn(defaultApiClient, "getStatoLab").mockResolvedValue(s);
    render(<LabStato />);
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("attivo"),
    );
    expect(screen.queryByText("in pausa")).toBeNull();
  });

  it("gli allarmi sono frasi, non solo colore", async () => {
    const s = stato();
    s.health = {
      ...s.health,
      state: "alert",
      alerts: [
        {
          code: "over_timeout",
          run: 7,
          name: "C9 Liguria +24 h",
          seconds: 90000,
          limit_s: 86400,
        },
        { code: "queue_idle", queued: 2, seconds: 7200, limit_s: 300 },
      ],
    };
    s.runs = [corsa({ over_timeout: true })];
    vi.spyOn(defaultApiClient, "getStatoLab").mockResolvedValue(s);
    render(<LabStato />);
    const allarme = await screen.findByRole("alert");
    expect(allarme).toHaveTextContent(
      "«C9 Liguria +24 h» è in corso da 25 h 00 min, oltre il limite di 24 h 00 min.",
    );
    expect(allarme).toHaveTextContent(
      /2 corse in coda e nessuna in corso da 2 h 00 min/,
    );
    expect(screen.getByRole("status")).toHaveTextContent("allarme");
    expect(screen.getByText("oltre il tempo")).toBeInTheDocument();
  });

  it("un laboratorio mai partito non è «attivo», e un errore lo dice", async () => {
    const s = stato({ runs: [] });
    s.health = { ...s.health, state: "unknown", last_activity_at: null };
    vi.spyOn(defaultApiClient, "getStatoLab").mockResolvedValue(s);
    render(<LabStato />);
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("mai partito"),
    );
    expect(screen.getByText(/nessuna corsa registrata/)).toBeInTheDocument();
    expect(
      screen.getByText(
        "Niente in corso, in coda o fallito nelle ultime 24 ore.",
      ),
    ).toBeInTheDocument();
  });

  it("dice quando non riesce a leggere", async () => {
    vi.spyOn(defaultApiClient, "getStatoLab").mockRejectedValue(
      new Error("500"),
    );
    render(<LabStato />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Impossibile leggere lo stato del laboratorio.",
    );
  });

  it("in inglese", async () => {
    vi.spyOn(defaultApiClient, "getStatoLab").mockResolvedValue(stato());
    renderLingua(<LabStato />, { lingua: "en" });
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("active"),
    );
    expect(screen.getByText(/10 of 10 · cap reached/)).toBeInTheDocument();
    expect(screen.getByText("2 over the daily cap")).toBeInTheDocument();
  });
});

const STORIA: StoriaLab = {
  issue: 712,
  impronta: null,
  esperimenti: [
    {
      id: 41,
      name: "C9 Liguria +24 h",
      description: "",
      issue: 712,
      command: "backtest",
      hazard: "landslide",
      parameters: {},
      arguments: [],
      identity: "id0123456789ab",
      fingerprint: "abcdef0123456789",
      state: "finito",
      created_at: "2026-12-05T10:00:00Z",
      finished_at: "2026-12-05T14:00:00Z",
      metrics: { per_comune: { eventi: 9 } },
      error: null,
      decision: "NO-GO",
      decision_note: "carico oltre il 10 %",
      decided_at: "2026-12-06T09:00:00Z",
      attempts: [
        {
          attempt: 2,
          state: "finito",
          runner: "lab:1",
          started_at: "2026-12-05T12:00:00Z",
          finished_at: "2026-12-05T14:00:00Z",
          commit: "83e835aabc",
          exit_code: 0,
          error: null,
          metrics: null,
          resources: { picco_gb: 2.1 },
          fingerprint: "abcdef0123456789",
        },
        {
          attempt: 1,
          state: "fallito",
          runner: "lab:1",
          started_at: "2026-12-05T10:00:00Z",
          finished_at: "2026-12-05T10:30:00Z",
          commit: null,
          exit_code: -9,
          error: "uscito con -9",
          metrics: null,
          resources: null,
          fingerprint: null,
        },
      ],
    },
  ],
};

describe("LabStoria", () => {
  it("senza chiave chiede che cosa cercare e non legge niente", () => {
    const spia = vi.spyOn(defaultApiClient, "getStoriaLab");
    render(<LabStoria hash="#/laboratorio/storia" />);
    expect(
      screen.getByText(/Scegli un'issue o un'impronta/),
    ).toBeInTheDocument();
    expect(spia).not.toHaveBeenCalled();
  });

  it("la storia di un'issue: tentativi e decisione con la nota", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getStoriaLab")
      .mockResolvedValue(STORIA);
    render(<LabStoria hash="#/laboratorio/storia?issue=712" />);
    expect(await screen.findByText("NO-GO")).toBeInTheDocument();
    expect(spia.mock.calls[0]?.[0]).toEqual({ issue: 712 });
    expect(screen.getByText("carico oltre il 10 %")).toBeInTheDocument();
    expect(screen.getByText("2 h 00 min")).toBeInTheDocument();
    expect(screen.getByText("2.10 GB")).toBeInTheDocument();
    expect(screen.getByText("83e835a")).toBeInTheDocument();
    expect(screen.getByText("uscito con -9")).toBeInTheDocument();
    expect(screen.getByText("non registrate")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Storia dell'issue #712" }),
    ).toBeInTheDocument();
  });

  it("un'impronta senza corse lo dice", async () => {
    vi.spyOn(defaultApiClient, "getStoriaLab").mockResolvedValue({
      issue: null,
      impronta: "ffffff",
      esperimenti: [],
    });
    render(<LabStoria hash="#/laboratorio/storia?impronta=ffffff" />);
    expect(
      await screen.findByText("Nessuna corsa registrata per questa chiave."),
    ).toBeInTheDocument();
  });
});
