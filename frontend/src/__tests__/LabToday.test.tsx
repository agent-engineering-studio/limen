import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LabTodayPage } from "../components/lab/LabTodayPage";
import { labApi } from "../lib/lab-dashboard";
import { compare, decisionStage, plainStatus, regionName } from "../lib/lab-today";
import type { LabAiDecision, LabBeforeAfter, LabToday } from "../lib/lab-types";
import { pageFromHash } from "../lib/navigation";
import { fireEvent, render, screen, within } from "../test-utils";

const ORA = "2026-12-10T08:00:00+00:00";
const VUOTO: LabBeforeAfter = {
  events: null,
  episodes: null,
  lead_recall: null,
  reference_lead_recall: null,
  load: null,
  reference_load: null,
};

const decisione = (over: Partial<LabAiDecision>): LabAiDecision => ({
  id: 1,
  decided_at: ORA,
  subject_kind: "parameter_version",
  subject_id: 1,
  subject_label: "landslide alert_rule #1",
  decision: "activate",
  rationale_it: "GO del modello: token e gate superati, confidenza 0.91.",
  gate_passed: true,
  model: "claude-haiku-5-5",
  outcome: "pending",
  outcome_at: null,
  outcome_note: null,
  actor: "ai-decider:claude-haiku-5-5",
  hazard_type: "landslide",
  region: null,
  confidence: 0.91,
  summary: {
    before_after: {
      events: 12,
      episodes: 7,
      lead_recall: 0.7,
      reference_lead_recall: 0.6,
      load: 0.03,
      reference_load: 0.03,
    },
    checks: [
      { id: "gate", passed: true },
      { id: "cadence", passed: true },
      { id: "prospective", passed: null },
    ],
    confidence_level: "high",
  },
  ...over,
});

const DECISIONS: LabAiDecision[] = [
  decisione({}),
  decisione({
    id: 2,
    subject_kind: "experiment",
    decision: "no_go",
    hazard_type: "flood",
    region: "it-puglia",
    confidence: null,
    summary: {
      before_after: VUOTO,
      checks: [{ id: "alert_load", passed: false }],
      confidence_level: null,
    },
  }),
  decisione({
    id: 3,
    subject_kind: "parameter_version",
    decision: "hold",
    hazard_type: "wildfire",
    summary: { before_after: VUOTO, checks: [], confidence_level: "low" },
  }),
  decisione({ id: 4, subject_kind: "experiment", decision: "inconclusive", hazard_type: "landslide" }),
  decisione({ id: 5, subject_kind: "planner_proposal", decision: "accept", hazard_type: "landslide" }),
  decisione({ id: 6, decision: "activate", outcome: "reverted", hazard_type: "flood" }),
];

const TODAY: LabToday = {
  generated_at: ORA,
  observation_days: 14,
  hazards: [
    { hazard: "landslide", active: null, approved: 0, pending: 1, trial: 1 },
    { hazard: "flood", active: null, approved: 0, pending: 0, trial: 0 },
    { hazard: "wildfire", active: null, approved: 0, pending: 2, trial: 0 },
  ],
  pipeline: { idea: 2, trial: 1, checks: 1, observation: 0, service: 0 },
  runs: [
    {
      id: 9,
      hazard: "landslide",
      command: "tune-alert-rule",
      state: "in_corso",
      progress: 0.6,
      queued_at: ORA,
      started_at: ORA,
    },
    {
      id: 10,
      hazard: null,
      command: "truth-catalog",
      state: "in_coda",
      progress: null,
      queued_at: ORA,
      started_at: null,
    },
  ],
  hit_window_hours: 72,
  monthly: {
    landslide: [
      { month: "2026-10", events: 10, hits: 7, hit_rate: 0.7, base_rate: 0.3, lift: 7 / 3 },
      { month: "2026-11", events: 0, hits: 0, hit_rate: null, base_rate: null, lift: null },
      { month: "2026-12", events: 4, hits: 2, hit_rate: 0.5, base_rate: 0.25, lift: 2 },
    ],
    flood: [],
    wildfire: [],
  },
  trials_end: { at: "2026-12-14T10:00:00+00:00", runs: 2, unestimated: 1 },
  false_alarms: {
    landslide: {
      since: "2026-12-08",
      months: [
        { month: "2026-10", measured_days: null, alerts: null, false_alarms: null, pending: null, share: null },
        { month: "2026-11", measured_days: null, alerts: null, false_alarms: null, pending: null, share: null },
        { month: "2026-12", measured_days: 7900, alerts: 20, false_alarms: 15, pending: 4, share: 0.75 },
      ],
    },
  },
};

function mockApi(today: LabToday = TODAY, decisions: LabAiDecision[] = DECISIONS): void {
  vi.spyOn(labApi, "getLabToday").mockImplementation(async () => today);
  vi.spyOn(labApi, "getLabAiDecisions").mockImplementation(async () => decisions);
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.restoreAllMocks());

describe("la vista «Oggi» di #/lab", () => {
  it("#/lab apre «Oggi», #/lab/tecnico la dashboard tecnica", () => {
    expect(pageFromHash("#/lab")).toBe("lab");
    expect(pageFromHash("#/lab/tecnico")).toBe("labTechnical");
  });

  it("dice le regole di sempre, i riquadri e i passaggi", async () => {
    mockApi();
    render(<LabTodayPage />);
    expect(await screen.findByText("Oggi le allerte usano le regole di sempre.")).toBeInTheDocument();
    const frane = screen.getByRole("article", { name: "Frane" });
    expect(within(frane).getByText("Regole di sempre")).toBeInTheDocument();
    expect(within(frane).getByText("1 prova in corso")).toBeInTheDocument();
    expect(within(screen.getByRole("article", { name: "Incendi" })).getByText("2 in attesa di decisione")).toBeInTheDocument();
    expect(screen.getByLabelText("Passaggio 1 di 5, Idea: 2 adesso")).toBeInTheDocument();
    expect(screen.getByLabelText("Passaggio 5 di 5, In servizio: nessuna modifica adesso")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Dettagli tecnici" })).toHaveAttribute("href", "#/lab/tecnico");
  });

  it("una regola modificata in servizio cambia la frase", async () => {
    mockApi({
      ...TODAY,
      hazards: [
        { hazard: "landslide", active: { id: 4, activated_at: "2026-12-03T10:00:00+00:00" }, approved: 1, pending: 0, trial: 0 },
        ...TODAY.hazards.slice(1),
      ],
    });
    render(<LabTodayPage />);
    expect(await screen.findByText("Oggi è in servizio una regola modificata.")).toBeInTheDocument();
    expect(screen.getByText(/^Frane: regola modificata in servizio dal 3 dicembre 2026\.$/)).toBeInTheDocument();
    expect(screen.getByText("Linea tratteggiata: da qui è in servizio la regola modificata.")).toBeInTheDocument();
  });

  it("ogni stato ha parola e icona, e il dettaglio è costruito dai numeri", async () => {
    mockApi();
    render(<LabTodayPage />);
    for (const stato of [
      "Approvato",
      "Respinto",
      "In attesa di più dati",
      "Non valutabile",
      "Prova avviata",
      "Tornati alle regole di sempre",
    ]) {
      expect((await screen.findAllByText(stato)).length).toBeGreaterThan(0);
    }
    // Il dettaglio della prima: «In breve» dai numeri, non dal testo del decisore.
    expect(
      screen.getByText(
        "Approvata. Rifatta sugli eventi già accaduti, la modifica avrebbe avvisato in anticipo 7 eventi su 10, contro 6 con le regole di sempre, con le stesse allerte. Provata su 12 eventi.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/confidenza 0.91/)).not.toBeInTheDocument();
    expect(screen.getByText("Alta")).toBeInTheDocument();
    expect(screen.getByText("Provata su anni che non aveva mai visto")).toBeInTheDocument();
    expect(screen.getByLabelText("da verificare")).toBeInTheDocument();
    expect(screen.getByLabelText("Arrivata al passaggio 4 di 5: Osservazione")).toBeInTheDocument();
    expect(screen.getByText(/Per 14 giorni si confronta con gli eventi nuovi/)).toBeInTheDocument();
  });

  it("un numero che manca è «non misurato», mai zero", async () => {
    mockApi();
    render(<LabTodayPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Respinto/ }));
    expect(screen.getByText("Per questa decisione non ci sono numeri da confrontare: non misurato.")).toBeInTheDocument();
    expect(screen.getByText("Non si può ancora dire")).toBeInTheDocument();
    expect(screen.getByText(/Controllo non superato: dice quante allerte/)).toBeInTheDocument();
    expect(screen.getByLabelText("Arrivata al passaggio 2 di 5: Prova sul passato, fermata qui")).toBeInTheDocument();
    // Il mese senza eventi, in tutti e due i grafici.
    expect(screen.getAllByRole("img", { name: "Novembre 2026: non misurato" })).toHaveLength(2);
    expect(
      screen.getByText("Dicembre 2026: 5 su 10 avvisati in anticipo; a caso se ne prenderebbero 3 su 10"),
    ).toBeInTheDocument();
    expect(screen.getByText("Quanti se ne prenderebbero a caso, con le allerte già in corso")).toBeInTheDocument();
    expect(screen.getByText(/sopra il segno del caso/)).toBeInTheDocument();
    // La regione viene dalla lettura pubblica.
    expect(screen.getAllByText(/Puglia/).length).toBeGreaterThan(0);
  });

  it("il filtro per pericolo restringe l'elenco", async () => {
    mockApi();
    render(<LabTodayPage />);
    await screen.findAllByText("Approvato");
    const filtri = screen.getAllByRole("group", { name: "Filtra per pericolo" })[0]!;
    fireEvent.click(within(filtri).getByRole("button", { name: "Incendi" }));
    expect(within(filtri).getByRole("button", { name: "Incendi" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByText("In attesa di più dati").length).toBeGreaterThan(0);
    expect(screen.queryByText("Prova avviata")).not.toBeInTheDocument();
    expect(screen.getByText("Bassa: si aspetta")).toBeInTheDocument();
  });

  it("il titolo concorda col pericolo, e senza pericolo parla di tutti", async () => {
    mockApi(TODAY, [
      decisione({ id: 11, subject_kind: "experiment", hazard_type: "wildfire" }),
      decisione({ id: 12, subject_kind: "experiment", hazard_type: null }),
      decisione({ id: 13, subject_kind: "parameter_version", hazard_type: null }),
      decisione({ id: 14, subject_kind: "planner_proposal", hazard_type: "wildfire" }),
    ]);
    render(<LabTodayPage />);
    expect((await screen.findAllByText("Una prova sugli incendi già accaduti")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Una prova sugli eventi già accaduti").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Una regola d'allerta per tutti i pericoli").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Un'idea per gli incendi").length).toBeGreaterThan(0);
    expect(screen.queryByText(/sulle tutti|per le tutti|sulle incendi/)).toBeNull();
  });

  it("le prove in corso hanno un nome a parole e l'avanzamento", async () => {
    mockApi();
    render(<LabTodayPage />);
    expect(await screen.findByText("Frane: cercare una regola d'allerta che avvisi prima")).toBeInTheDocument();
    expect(screen.getByText("60 %")).toBeInTheDocument();
    expect(screen.getByText("Una prova del laboratorio")).toBeInTheDocument();
  });

  it("le allerte senza evento hanno il totale accanto, e prima dell'allerta per comune sono non misurate", async () => {
    mockApi();
    render(<LabTodayPage />);
    const grafico = await screen.findByRole("figure", { name: "Su 10 allerte, quante senza un evento" });
    expect(
      within(grafico).getByRole("img", {
        name: "Dicembre 2026: 24 allerte, 15 senza un evento su 20 già giudicabili (8 su 10); 4 ancora da giudicare",
      }),
    ).toBeInTheDocument();
    expect(within(grafico).getByRole("img", { name: "Novembre 2026: non misurato" })).toBeInTheDocument();
    expect(within(grafico).getAllByText("24")).toHaveLength(2);
    expect(within(grafico).getByText("7900")).toBeInTheDocument();
    expect(screen.getByText(/Si contano dal 8 dicembre 2026/)).toBeInTheDocument();
  });

  it("dice quando finiscono le prove, e quante non si sanno stimare", async () => {
    mockApi();
    render(<LabTodayPage />);
    expect(
      await screen.findByText(
        "Le 2 prove, una dopo l'altra, dovrebbero finire verso 14 dicembre 2026. Una non ha ancora una durata nota: può volerci di più.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("fine stimata 14 dicembre 2026")).toBeInTheDocument();
  });

  it("non nomina mai AI, modelli, token né GO, in italiano e in inglese", async () => {
    for (const lingua of ["it", "en"] as const) {
      mockApi();
      const { unmount } = render(<LabTodayPage />, { lingua });
      await screen.findAllByRole("article");
      await screen.findByText(lingua === "it" ? "Prove in corso" : "Trials in progress");
      const testo = document.body.textContent ?? "";
      expect(testo).not.toMatch(/\bAI\b|\bIA\b|modell|\bmodel\b|token|\bGO\b|NO-GO|planner|campagn|claude|\$/i);
      unmount();
    }
  });
});

describe("le funzioni della vista «Oggi»", () => {
  it("mappa gli stati", () => {
    const s = (subject_kind: LabAiDecision["subject_kind"], decision: LabAiDecision["decision"], outcome: LabAiDecision["outcome"] = "pending") =>
      plainStatus({ subject_kind, decision, outcome });
    expect(s("parameter_version", "activate")).toBe("approved");
    expect(s("experiment", "go")).toBe("approved");
    expect(s("planner_proposal", "accept")).toBe("started");
    expect(s("planner_proposal", "reject")).toBe("rejected");
    expect(s("experiment", "no_go")).toBe("rejected");
    expect(s("experiment", "inconclusive")).toBe("unclear");
    expect(s("parameter_version", "hold")).toBe("waiting");
    expect(s("parameter_version", "rollback")).toBe("reverted");
    expect(s("parameter_version", "activate", "reverted")).toBe("reverted");
    expect(decisionStage({ subject_kind: "parameter_version", decision: "activate", outcome: "confirmed" })).toEqual({ stage: 4, stop: null });
    expect(decisionStage({ subject_kind: "planner_proposal", decision: "hold", outcome: "pending" })).toEqual({ stage: 0, stop: "wait" });
  });

  it("confronta e dà i nomi delle regioni", () => {
    expect(compare(0.6, 0.7, true)).toBe("better");
    expect(compare(0.03, 0.04, false)).toBe("worse");
    expect(compare(null, 0.7, true)).toBeNull();
    expect(regionName("it-emilia-romagna")).toBe("Emilia romagna");
    expect(regionName(null)).toBeNull();
  });
});
