// La vista «Oggi» di `#/lab` (#993): funzioni pure che traducono le decisioni
// del laboratorio in stati a parole, passaggi e confronti. Nessun testo libero
// del decisore passa di qui: le frasi le costruisce la vista dai numeri.

import type { LabAiDecision, LabBeforeAfter } from "./lab-types";

/** Lo stato a parole di una decisione. */
export type PlainStatus = "approved" | "rejected" | "waiting" | "unclear" | "started" | "reverted";

/** L'icona di ogni stato: viaggia sempre con l'etichetta, mai il solo colore. */
export const STATUS_ICON: Record<PlainStatus, string> = {
  approved: "✓",
  rejected: "✕",
  waiting: "…",
  unclear: "?",
  started: "▶",
  reverted: "↺",
};

export function plainStatus(d: Pick<LabAiDecision, "subject_kind" | "decision" | "outcome">): PlainStatus {
  if (d.decision === "rollback" || d.outcome === "reverted") return "reverted";
  if (d.decision === "hold") return "waiting";
  if (d.decision === "inconclusive") return "unclear";
  if (d.decision === "reject" || d.decision === "no_go") return "rejected";
  if (d.decision === "accept" && d.subject_kind === "planner_proposal") return "started";
  return "approved";
}

/** I cinque passaggi di una modifica: idea, prova sul passato, controlli,
 *  osservazione, in servizio. */
export const STEP_COUNT = 5;

/** Dove si trova una decisione nei cinque passaggi, e se si è fermata lì
 *  (`no`: respinta; `wait`: in attesa o non valutabile). */
export function decisionStage(
  d: Pick<LabAiDecision, "subject_kind" | "decision" | "outcome">,
): { stage: number; stop: "no" | "wait" | null } {
  const s = plainStatus(d);
  if (d.subject_kind === "planner_proposal") {
    if (s === "started") return { stage: 1, stop: null };
    return { stage: 0, stop: s === "rejected" ? "no" : "wait" };
  }
  if (d.subject_kind === "experiment") {
    if (s === "approved") return { stage: 2, stop: null };
    return { stage: 1, stop: s === "rejected" ? "no" : "wait" };
  }
  if (s === "reverted") return { stage: d.outcome === "reverted" ? 3 : 4, stop: "no" };
  if (s === "approved") return { stage: d.outcome === "confirmed" ? 4 : 3, stop: null };
  return { stage: 2, stop: s === "rejected" ? "no" : "wait" };
}

/** Su 10, arrotondato: «7 su 10». */
export function outOfTen(rate: number): number {
  return Math.round(rate * 10);
}

/** Il confronto di due misure: `null` se una delle due manca. */
export function compare(
  before: number | null,
  after: number | null,
  higherIsBetter: boolean,
): "better" | "worse" | "same" | null {
  if (before == null || after == null) return null;
  if (Math.abs(after - before) < 1e-9) return "same";
  return after > before === higherIsBetter ? "better" : "worse";
}

/** Se ci sono numeri «prima e dopo» da mostrare. */
export function hasComparison(b: LabBeforeAfter | undefined): boolean {
  if (!b) return false;
  return [b.lead_recall, b.reference_lead_recall, b.load, b.reference_load].some((v) => v != null);
}

/** Il nome leggibile di una regione dal suo identificativo («it-emilia-romagna»). */
export function regionName(id: string | null | undefined): string | null {
  if (!id) return null;
  const s = id.replace(/^it-/, "").replace(/-/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : null;
}

/** Il mese (`YYYY-MM`) di un istante, in UTC come la serie dell'API. */
export function monthOf(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d.toISOString().slice(0, 7);
}
