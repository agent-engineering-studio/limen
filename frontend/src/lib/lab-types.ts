// I tipi della dashboard `#/lab`: le letture di `limen.lab_api.dashboard`
// (`/api/lab/ai-jobs`, `ai-usage`, `ai-activity`, `overview`, `territory`,
// `champion`, `timeline`, `planner-sessions`) e il contratto delle decisioni
// dell'AI (`/api/lab/ai-decisions`). Un `null` è «non misurato», mai zero.
// Nessun importo in dollari attraversa questi tipi: del tetto mensile esce
// solo la quota usata, in percento.

import type { HazardType } from "../types";

export interface LabJobRun {
  started_at: string;
  finished_at: string | null;
  status: string;
  duration_s: number | null;
  error: string | null;
  /** Il modello che ha risposto nella finestra della corsa; null = nessuna chiamata. */
  model: string | null;
  /** Il verdetto di un job che misura (la verifica degli agenti); null = il job non ne dà. */
  verdict?: LabVerdict | null;
  gates?: LabGateVerdict[];
}

export type LabVerdict = "GO" | "NO-GO" | "inconclusive";

export interface LabGateVerdict {
  gate: string;
  verdict: LabVerdict | null;
  reasons: string[];
}

export interface LabAiJob {
  job_id: string;
  description: string;
  kind: "interval" | "daily" | "weekly";
  interval_minutes: number | null;
  hour_utc: number | null;
  minute: number | null;
  /** Il giorno dei job settimanali, 0 = lunedì; null per gli altri. */
  weekday?: number | null;
  next_run_at: string | null;
  overdue: boolean;
  last_run: LabJobRun | null;
}

export interface LabAiJobs {
  generated_at: string;
  service_heartbeat_at: string | null;
  jobs: LabAiJob[];
}

export interface LabTokenUsage {
  key: string;
  calls: number;
  input_tokens: number;
  output_tokens: number;
}

export interface LabAiUsage {
  month: string;
  /** La quota del tetto mensile usata, intera; null con il tetto a zero. */
  cap_used_percent: number | null;
  paused: boolean;
  resumes_on: string | null;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  by_role: LabTokenUsage[];
  by_model: LabTokenUsage[];
}

export interface LabAiActivity {
  days: number;
  rows: { day: string; role: string; tokens: number }[];
}

export interface LabOverview {
  verified_events: number;
  compared_events: number;
  proposals: number;
  experiments_total: number;
  experiments_month: number;
  active_parameters: number;
}

export interface LabRates {
  events: number;
  hit_rate: number | null;
  base_rate: number | null;
}

export interface LabRegion extends LabRates {
  aoi_id: string;
  name: string;
  /** 0-4; null = «non ancora misurato». */
  maturity: number | null;
}

export interface LabMaturityLevel {
  level: number;
  min_events: number;
  min_lift: number;
}

export interface LabTerritory {
  hazard: HazardType;
  hit_window_hours: number;
  levels: LabMaturityLevel[];
  regions: LabRegion[];
  curve: (LabRates & { month: string })[];
}

export type LabGateId =
  | "spatial_cv"
  | "backtest_hit_rate"
  | "backtest_far"
  | "backtest_lead_hours";

export interface LabGateItem {
  id: LabGateId;
  value: number | null;
  threshold: number | null;
  passed: boolean | null;
}

export interface LabChampionHazard {
  hazard: HazardType;
  champion: string;
  challenger_version: string | null;
  challenger_seen_at: string | null;
  promoted: boolean | null;
  gate: LabGateItem[];
}

export interface LabChampion {
  hazards: LabChampionHazard[];
}

export interface LabTimelineRun {
  id: number;
  name: string;
  issue: number | null;
  hazard: string | null;
  command: string;
  state: string;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface LabTimeline {
  days: number;
  runs: LabTimelineRun[];
}

/** L'esito che un controllo programmato scrive nelle metriche del suo report. */
export type LabCheckOutcome = "GO" | "NO-GO" | "inconclusive";

/** Una riga di `GET /api/lab/scheduled-checks` (#891, #870, #876). */
export interface LabScheduledCheck {
  name: string;
  issue: number;
  command: string;
  hazard: string | null;
  cadence: "day" | "week" | "month" | "once";
  not_before: string | null;
  prerequisites: string[];
  next_due: string | null;
  overdue: boolean;
  last_run: {
    id: number;
    name: string;
    state: string;
    finished_at: string | null;
    outcome: LabCheckOutcome | null;
    decision: string | null;
  } | null;
}

export interface LabScheduledChecks {
  generated_at: string;
  checks: LabScheduledCheck[];
}

export type LabForecastCheckState =
  | "waiting"
  | "mature"
  | "running"
  | "passed"
  | "failed"
  | "inconclusive"
  | "unknown";

type LabText = { it: string; en: string };

/** Una riga di `GET /api/lab/forecast-checks` (#1048). */
export interface LabForecastCheck {
  id: string;
  issue: number;
  hazard: string | null;
  title: LabText;
  waits_for: LabText;
  criterion: LabText;
  next_step: LabText;
  every: "day" | "week" | "month" | null;
  repeats: boolean;
  state: LabForecastCheckState;
  /** Che cosa non si è letto, solo con `unknown`. */
  reason: LabText | null;
  /** Lo stato della corsa più recente, anche in coda o fallita. */
  newest_run_state: string | null;
  needs_decision: boolean;
  /** `value` `null`: il conteggio non si è potuto leggere, non è zero. */
  progress: { fact: string; value: number | null; needed: number }[];
  next_due: string | null;
  closed: { state: string; on: string; note: string } | null;
  last_run: {
    id: number;
    state: string;
    finished_at: string | null;
    outcome: LabCheckOutcome | null;
  } | null;
}

export interface LabForecastChecks {
  generated_at: string;
  checks: LabForecastCheck[];
}

/** Lo stato di un obiettivo o di una sua tappa: «non misurato» non è zero. */
export type LabObjectiveStatus = "not_measured" | "below" | "reached";

/** Un criterio di una tappa: una chiave delle metriche contro una soglia. */
export interface LabObjectiveCriterion {
  id: string;
  metric: string;
  /** Differenza con una corsa di riferimento (il modello di ripiego contro la V1). */
  relative: boolean;
  direction: "at_least" | "at_most" | "equals";
  target: number | string;
  latest: number | string | null;
  best: number | string | null;
  /** Quanto manca, nell'unità del criterio: 0 = raggiunto, null = non misurato. */
  gap: number | null;
  met: boolean | null;
}

export interface LabObjectiveStage {
  id: string;
  title: string;
  command: string;
  parameters: Record<string, string | string[]>;
  window: "operation" | "test";
  status: LabObjectiveStatus;
  run_id: number | null;
  measured_at: string | null;
  official_runs: number;
  criteria: LabObjectiveCriterion[];
}

/** Un obiettivo di `GET /api/lab/objectives`, preso da un'epica. */
export interface LabObjective {
  id: string;
  epic: number;
  hazard: "landslide" | "flood" | "wildfire" | "weather";
  title: string;
  campaign: string | null;
  status: LabObjectiveStatus;
  current_stage: string | null;
  stages: LabObjectiveStage[];
}

export interface LabObjectives {
  generated_at: string;
  objectives: LabObjective[];
}

export interface LabPlannerSession {
  id: number;
  hazard: string;
  proposer: string;
  model: string | null;
  outcome: string;
  mode: string | null;
  requests: number;
  registered: number;
  enqueued: number;
  rejected: number;
  duplicates: number;
  over_cap: number;
  errors: string[];
  recorded_at: string;
}

/** Una voce di `GET /api/lab/ai-decisions?limit=50` (lo scrive il decisore),
 *  che risponde `{decisions: [...]}`. Le righe del cancello deterministico
 *  hanno `actor` `lab-runner:gate` e `model` null. */
export interface LabAiDecision {
  id: number;
  decided_at: string;
  subject_kind: "planner_proposal" | "experiment" | "parameter_version";
  subject_id: number;
  subject_label: string;
  decision:
    | "accept"
    | "reject"
    | "go"
    | "no_go"
    | "inconclusive"
    | "activate"
    | "hold"
    | "rollback";
  rationale_it: string;
  gate_passed: boolean | null;
  model: string | null;
  outcome: "pending" | "confirmed" | "reverted";
  outcome_at: string | null;
  outcome_note: string | null;
  actor?: string | null;
  hazard_type?: HazardType | null;
  region?: string | null;
  /** Fra 0 e 1. */
  confidence?: number | null;
  /** La proiezione pubblica per la vista «Oggi» (#993). */
  summary?: LabDecisionSummary;
}

/** I numeri «prima e dopo», rifatti sugli eventi già accaduti: regola di
 *  sempre (`reference_*`) contro la modifica. `null` = non misurato. */
export interface LabBeforeAfter {
  events: number | null;
  episodes: number | null;
  lead_recall: number | null;
  reference_lead_recall: number | null;
  load: number | null;
  reference_load: number | null;
}

export type LabPlainCheckId =
  | "gate"
  | "cadence"
  | "prospective"
  | "base_rate"
  | "split_declared"
  | "sealed_period"
  | "sample_and_intervals"
  | "truth_independence"
  | "provenance"
  | "alert_load"
  | "decision_consistency";

export interface LabDecisionSummary {
  before_after: LabBeforeAfter;
  checks: { id: LabPlainCheckId; passed: boolean | null }[];
  confidence_level: "low" | "medium" | "high" | null;
}

/** `GET /api/lab/today`: la vista «Oggi» (#993). */
export interface LabTodayHazard {
  hazard: HazardType;
  /** La versione in servizio; null = regole di sempre. */
  active: { id: number; activated_at: string | null } | null;
  approved: number;
  pending: number;
  trial: number;
}

export interface LabTodayRun {
  id: number;
  hazard: string | null;
  command: string;
  state: string;
  /** 0-1; null = avanzamento non noto. */
  progress: number | null;
  queued_at: string | null;
  started_at: string | null;
}

export interface LabMonth {
  month: string;
  events: number;
  hits: number;
  /** null = nessun evento nel mese: non misurato. */
  hit_rate: number | null;
  /** Il tasso di base: la quota che il comune aveva già in allerta nei giorni
   *  di fondo, quanti si prenderebbero per caso. null = non misurato. */
  base_rate: number | null;
  /** hit_rate / base_rate; null anche con il caso a zero (rapporto infinito). */
  lift: number | null;
}

/** Un mese delle allerte senza evento: tutti null = non misurato (nessun
 *  comune-giorno misurato), mai zero. */
export interface LabFalseAlarmMonth {
  month: string;
  /** Comuni-giorno con un valore misurato; null = nessuno, il mese non è misurato. */
  measured_days: number | null;
  /** Comuni-giorno in allerta già giudicabili (finestra chiusa). */
  alerts: number | null;
  /** Di questi, quanti senza un evento verificato nello stesso comune. */
  false_alarms: number | null;
  /** In allerta, ma la finestra per l'evento non è ancora chiusa. */
  pending: number | null;
  /** false_alarms / alerts; null senza allerte giudicate. */
  share: number | null;
}

export interface LabToday {
  generated_at: string;
  observation_days: number;
  hazards: LabTodayHazard[];
  pipeline: {
    idea: number;
    trial: number;
    checks: number;
    observation: number;
    service: number;
  };
  runs: LabTodayRun[];
  /** Quando finiscono le prove, una dopo l'altra; at null = non stimabile. */
  trials_end?: { at: string | null; runs: number; unestimated: number };
  hit_window_hours: number;
  monthly: Partial<Record<HazardType, LabMonth[]>>;
  /** Per pericolo; since = primo giorno dell'allerta per comune (null: mai scritta). */
  false_alarms?: Partial<Record<HazardType, { since: string | null; months: LabFalseAlarmMonth[] }>>;
}

/** L'attore delle decisioni del cancello automatico, non di un modello. */
export const GATE_ACTOR = "lab-runner:gate";
