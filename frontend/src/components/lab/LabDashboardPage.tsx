// `#/lab`: il laboratorio e l'AI in una pagina sola, come la mappa.
//
// Le interrogazioni ai modelli girano da sole, a orario, dentro il tetto
// mensile: qui si guarda che cosa hanno fatto. Le decisioni le prende l'AI e
// la pagina le racconta con l'esito verificato dopo; non c'è un bottone che
// scrive, e nessuna chiamata a un modello parte da qui. Ogni numero viene
// dall'API; quello che manca è «non misurato», mai zero. Del tetto mensile
// si vede solo la quota usata, in percento: i dollari non escono dal server.

import { useState } from "react";
import type { JSX, ReactNode } from "react";
import { Badge, Progress, SegmentedControl, Table } from "@mantine/core";

import { testi, useLocale, useTesti } from "../../lib/i18n";
import {
  LAB_REFRESH_MS,
  ganttBars,
  labApi,
  lessons,
  maturityColor,
  MATURITY_COLORS,
  nextAiJob,
  percent,
  UNMEASURED_COLOR,
  useLoad,
  type Loadable,
} from "../../lib/lab-dashboard";
import { GATE_ACTOR } from "../../lib/lab-types";
import type {
  LabAiDecision,
  LabAiJob,
  LabChampionHazard,
  LabGateId,
  LabPlannerSession,
  LabTerritory,
} from "../../lib/lab-types";
import type { HazardType } from "../../types";
import { FlowBars, Gantt, LearningCurve, Legend, StackedBars } from "./LabCharts";
import { LabMaturityMap } from "./LabMaturityMap";
import { LabScheduledChecks } from "./LabScheduledChecks";

const T = testi(
  {
    occhiello: "Geo intelligence",
    titolo: "Ogni evento misurato rende Limen più esperto",
    lede: "Frane, alluvioni e incendi raccolti dalla cronaca e dagli enti vengono confrontati con quello che Limen aveva previsto. Gli errori diventano ipotesi, le ipotesi esperimenti, e solo ciò che supera il cancello entra in produzione.",
    attivo: "Laboratorio attivo",
    inPausa: "Laboratorio in pausa",
    statoIgnoto: "Stato del laboratorio non letto",
    prossimaAi: "Prossima AI",
    nessunaProssima: "nessun job AI in programma",
    eventiVerificati: "Eventi verificati",
    esperimentiMese: "Esperimenti nel mese",
    tettoAi: "Tetto AI usato",
    tettoPausa: "AI in pausa fino al",
    nonMisurato: "non misurato",
    caricamento: "Caricamento…",
    errore: "Lettura non riuscita: riprova fra poco.",
    cicloTitolo: "Il ciclo dell'apprendimento",
    cicloLede: "Dove si trova oggi ogni pezzo di conoscenza. Un clic su una fase evidenzia la sezione che ne parla.",
    fase: "Fase",
    flusso: "Dal fatto alla produzione",
    fasi: [
      ["Eventi", "Cronaca, enti, Copernicus EMS ed EFFIS, senza doppioni"],
      ["Confronto", "Cosa Limen aveva previsto, e con quanto anticipo"],
      ["Ipotesi", "Il planner AI propone misure sugli errori"],
      ["Esperimenti", "Backtest, benchmark e sfidante ML in ombra"],
      ["Decisione AI", "L'AI decide col cancello deterministico, e ricorda l'esito"],
      ["In produzione", "Regole e parametri attivi, con rollback"],
    ] as [string, string][],
    territorioTitolo: "Quanto Limen conosce ogni territorio",
    territorioLede: "Esperienza = eventi confrontati e quanto la previsione batte il caso.",
    pericolo: "Pericolo",
    pericoli: { landslide: "Frane", flood: "Alluvioni", wildfire: "Incendi" } as Record<HazardType, string>,
    regione: "Regione",
    eventi: "Eventi",
    presi: (h: number) => `Presi entro ${h} h`,
    caso: "Caso",
    maturita: "Maturità",
    maturitaDi: (n: number) => `Maturità ${n} su 4`,
    nonAncora: "non ancora misurato",
    casoNota: "Un tasso di successo senza il caso non si legge: «Caso» è la quota di eventi il cui comune era già in allerta nei giorni di fondo.",
    sogliaNota: (l: string) => `Maturità: il livello più alto con eventi e rapporto sul caso sufficienti (${l}).`,
    mappa: "Mappa della maturità per regione",
    curva: "Curva di apprendimento",
    curvaPresi: "Presi entro la finestra",
    curvaCaso: "Caso",
    curvaVuota: "Ancora nessun evento confrontato per questo pericolo.",
    campioneTitolo: "Campione e sfidante",
    campioneLede: "Il motore V1 resta in produzione finché un modello ML non lo batte sul cancello.",
    campione: "Campione",
    sfidante: "Sfidante in ombra",
    v1: "V1 deterministico",
    nessunoSfidante: "nessuno sfidante in ombra",
    gate: {
      spatial_cv: "Validazione incrociata a blocchi spaziali",
      backtest_hit_rate: "Backtest: eventi presi",
      backtest_far: "Falsi allarmi a pari carico",
      backtest_lead_hours: "Anticipo medio",
    } as Record<LabGateId, string>,
    superato: "superato",
    nonSuperato: "non superato",
    promozioneNota: "La promozione resta un comando: il laboratorio misura, non promuove.",
    aiTitolo: "AI programmata",
    aiLede: "Le interrogazioni ai modelli girano da sole, a orario, dentro il tetto mensile. L'AI propone e racconta: i punteggi restano del motore.",
    lavoro: "Lavoro",
    cheFa: "Che cosa fa",
    quando: "Quando",
    ultima: "Ultima volta",
    esito: "Esito",
    ogniGiorno: (hhmm: string) => `ogni giorno ${hhmm} UTC`,
    ogniMin: (m: number) => `ogni ${m} min`,
    mai: "mai",
    inRitardo: "in ritardo",
    prossima: "prossima",
    modello: "modello",
    esiti: { ok: "ok", error: "errore", running: "in corso", skipped: "saltato" } as Record<string, string>,
    lavori: {
      "limen-briefing-enrichment": "Racconto regionale",
      "limen-fedelta-racconti": "Revisione di fedeltà",
      "limen-raccolta-eventi": "Raccolta eventi",
      "limen-qualita-dati": "Qualità dei dati",
      "limen-lab-planner": "Planner",
      "limen-lab-decider": "Decisore AI",
    } as Record<string, string>,
    attivita: "Token al giorno, per ruolo (ultimi 30 giorni)",
    attivitaVuota: "Nessuna chiamata ai modelli negli ultimi 30 giorni.",
    ruoli: {
      RiskAnalyst: "Analisi del rischio",
      Briefing: "Racconti e qualità",
      Planner: "Planner",
      Decider: "Decisore",
      Summarizer: "Sintesi",
      "limen-fedelta-racconti": "Revisione di fedeltà",
      "limen-raccolta-eventi": "Raccolta eventi",
      "llm-check": "Prove dei modelli",
    } as Record<string, string>,
    sessioni: "Sessioni del planner",
    sessioniVuote: "Il planner non ha ancora fatto sessioni.",
    registrate: "registrate",
    rifiutate: "rifiutate",
    doppioni: "doppioni",
    oltreTetto: "oltre il tetto",
    esitiSessione: {
      ok: "ok",
      call_error: "errore del modello",
      fallback: "fuori contratto",
      skipped: "saltata",
    } as Record<string, string>,
    decisioniTitolo: "Le decisioni dell'AI",
    decisioniLede: "L'AI decide con il cancello deterministico e ricorda com'è andata: ogni decisione si controlla dopo, e un errore diventa una lezione.",
    decisioniVuote: "L'AI non ha ancora preso decisioni.",
    lezioni: "Lezioni",
    confermate: "confermate",
    annullate: "annullate",
    inAttesa: "in attesa",
    decisioni: {
      accept: "Proposta accettata",
      reject: "Proposta respinta",
      go: "GO",
      no_go: "NO-GO",
      inconclusive: "Inconcludente",
      activate: "Parametri attivati",
      rollback: "Parametri ritirati",
    } as Record<LabAiDecision["decision"], string>,
    soggetti: {
      planner_proposal: "Proposta del planner",
      experiment: "Esperimento",
      parameter_version: "Versione dei parametri",
    } as Record<LabAiDecision["subject_kind"], string>,
    cancello: "cancello",
    cancelloAutomatico: "cancello automatico",
    fiducia: "fiducia",
    esitiDecisione: {
      pending: "in attesa",
      confirmed: "confermata",
      reverted: "annullata",
    } as Record<LabAiDecision["outcome"], string>,
    controlliTitolo: "Controlli programmati",
    controlliLede: "Le verifiche che prima aspettavano una persona: il laboratorio le corre da solo, a cadenza, e il decisore AI ne legge l'esito.",
    esperimentiTitolo: "Esperimenti",
    esperimentiVuoti: "Nessuna corsa in corso o in coda.",
    tutteLeCorse: "Tutte le corse, i report e la storia",
    avanzamentoIgnoto: "avanzamento non noto",
    striscia: "Le corse degli ultimi 30 giorni",
    strisciaVuota: "Nessuna corsa negli ultimi 30 giorni.",
    trentaGiorni: "30 giorni fa",
    oggi: "oggi",
    statiCorsa: {
      in_corso: "in corso",
      in_coda: "in coda",
      finito: "finita",
      fallito: "fallita",
      annullato: "annullata",
    } as Record<string, string>,
  },
  {
    occhiello: "Geo intelligence",
    titolo: "Every measured event makes Limen more expert",
    lede: "Landslides, floods and wildfires collected from the news and from agencies are compared with what Limen had forecast. Errors become hypotheses, hypotheses become experiments, and only what passes the gate reaches production.",
    attivo: "Laboratory running",
    inPausa: "Laboratory paused",
    statoIgnoto: "Laboratory state not read",
    prossimaAi: "Next AI",
    nessunaProssima: "no AI job scheduled",
    eventiVerificati: "Verified events",
    esperimentiMese: "Experiments this month",
    tettoAi: "AI cap used",
    tettoPausa: "AI paused until",
    nonMisurato: "not measured",
    caricamento: "Loading…",
    errore: "Could not read this: try again shortly.",
    cicloTitolo: "The learning cycle",
    cicloLede: "Where each piece of knowledge is today. Click a stage to highlight the section about it.",
    fase: "Stage",
    flusso: "From fact to production",
    fasi: [
      ["Events", "News, agencies, Copernicus EMS and EFFIS, deduplicated"],
      ["Comparison", "What Limen had forecast, and how early"],
      ["Hypotheses", "The AI planner proposes measurements on the errors"],
      ["Experiments", "Backtests, benchmarks and the shadow ML challenger"],
      ["AI decision", "The AI decides with the deterministic gate, and remembers the outcome"],
      ["In production", "Active rules and parameters, with rollback"],
    ] as [string, string][],
    territorioTitolo: "How well Limen knows each territory",
    territorioLede: "Experience = events compared and how much the forecast beats chance.",
    pericolo: "Hazard",
    pericoli: { landslide: "Landslides", flood: "Floods", wildfire: "Wildfires" } as Record<HazardType, string>,
    regione: "Region",
    eventi: "Events",
    presi: (h: number) => `Caught within ${h} h`,
    caso: "Chance",
    maturita: "Maturity",
    maturitaDi: (n: number) => `Maturity ${n} of 4`,
    nonAncora: "not measured yet",
    casoNota: "A hit rate without chance cannot be read: «Chance» is the share of events whose municipality was already on alert on the background days.",
    sogliaNota: (l: string) => `Maturity: the highest level with enough events and ratio over chance (${l}).`,
    mappa: "Map of maturity by region",
    curva: "Learning curve",
    curvaPresi: "Caught within the window",
    curvaCaso: "Chance",
    curvaVuota: "No event compared yet for this hazard.",
    campioneTitolo: "Champion and challenger",
    campioneLede: "The V1 engine stays in production until an ML model beats it on the gate.",
    campione: "Champion",
    sfidante: "Shadow challenger",
    v1: "Deterministic V1",
    nessunoSfidante: "no shadow challenger",
    gate: {
      spatial_cv: "Spatial-block cross-validation",
      backtest_hit_rate: "Backtest: events caught",
      backtest_far: "False alarms at equal load",
      backtest_lead_hours: "Mean lead time",
    } as Record<LabGateId, string>,
    superato: "passed",
    nonSuperato: "not passed",
    promozioneNota: "Promotion stays a command: the laboratory measures, it does not promote.",
    aiTitolo: "Scheduled AI",
    aiLede: "Model queries run by themselves, on schedule, within the monthly cap. The AI proposes and narrates: scores stay with the engine.",
    lavoro: "Job",
    cheFa: "What it does",
    quando: "When",
    ultima: "Last run",
    esito: "Outcome",
    ogniGiorno: (hhmm: string) => `daily ${hhmm} UTC`,
    ogniMin: (m: number) => `every ${m} min`,
    mai: "never",
    inRitardo: "overdue",
    prossima: "next",
    modello: "model",
    esiti: { ok: "ok", error: "error", running: "running", skipped: "skipped" } as Record<string, string>,
    lavori: {
      "limen-briefing-enrichment": "Regional narrative",
      "limen-fedelta-racconti": "Faithfulness review",
      "limen-raccolta-eventi": "Event collection",
      "limen-qualita-dati": "Data quality",
      "limen-lab-planner": "Planner",
      "limen-lab-decider": "AI decider",
    } as Record<string, string>,
    attivita: "Tokens per day, by role (last 30 days)",
    attivitaVuota: "No model call in the last 30 days.",
    ruoli: {
      RiskAnalyst: "Risk analysis",
      Briefing: "Narratives and quality",
      Planner: "Planner",
      Decider: "Decider",
      Summarizer: "Summaries",
      "limen-fedelta-racconti": "Faithfulness review",
      "limen-raccolta-eventi": "Event collection",
      "llm-check": "Model probes",
    } as Record<string, string>,
    sessioni: "Planner sessions",
    sessioniVuote: "The planner has not run a session yet.",
    registrate: "registered",
    rifiutate: "rejected",
    doppioni: "duplicates",
    oltreTetto: "over the cap",
    esitiSessione: {
      ok: "ok",
      call_error: "model error",
      fallback: "off contract",
      skipped: "skipped",
    } as Record<string, string>,
    decisioniTitolo: "The AI's decisions",
    decisioniLede: "The AI decides with the deterministic gate and remembers how it went: every decision is checked later, and a mistake becomes a lesson.",
    decisioniVuote: "The AI has not taken any decision yet.",
    lezioni: "Lessons",
    confermate: "confirmed",
    annullate: "reverted",
    inAttesa: "pending",
    decisioni: {
      accept: "Proposal accepted",
      reject: "Proposal rejected",
      go: "GO",
      no_go: "NO-GO",
      inconclusive: "Inconclusive",
      activate: "Parameters activated",
      rollback: "Parameters rolled back",
    } as Record<LabAiDecision["decision"], string>,
    soggetti: {
      planner_proposal: "Planner proposal",
      experiment: "Experiment",
      parameter_version: "Parameter version",
    } as Record<LabAiDecision["subject_kind"], string>,
    cancello: "gate",
    cancelloAutomatico: "automatic gate",
    fiducia: "confidence",
    esitiDecisione: {
      pending: "pending",
      confirmed: "confirmed",
      reverted: "reverted",
    } as Record<LabAiDecision["outcome"], string>,
    controlliTitolo: "Scheduled checks",
    controlliLede: "The checks that used to wait for a person: the laboratory runs them by itself, on a cadence, and the AI decider reads their outcome.",
    esperimentiTitolo: "Experiments",
    esperimentiVuoti: "No run in progress or queued.",
    tutteLeCorse: "All runs, reports and history",
    avanzamentoIgnoto: "progress unknown",
    striscia: "Runs in the last 30 days",
    strisciaVuota: "No run in the last 30 days.",
    trentaGiorni: "30 days ago",
    oggi: "today",
    statiCorsa: {
      in_corso: "running",
      in_coda: "queued",
      finito: "finished",
      fallito: "failed",
      annullato: "cancelled",
    } as Record<string, string>,
  },
);

type Testi = (typeof T)["it"];
const HAZARDS: HazardType[] = ["landslide", "flood", "wildfire"];
/** La fase del ciclo → la sezione che ne parla. */
const SEZIONE_DI_FASE = ["lab-territorio", "lab-territorio", "lab-ai", "lab-esperimenti", "lab-decisioni", "lab-campione"];

/** Caricamento, errore o vuoto di una sezione; altrimenti il contenuto. */
function Stato<D>({
  l,
  t,
  vuoto,
  empty,
  children,
}: {
  l: Loadable<D>;
  t: Testi;
  vuoto?: (d: D) => boolean;
  empty?: string;
  children: (d: D) => ReactNode;
}): JSX.Element {
  if (l.data === null) {
    if (l.error) return <p className="lab-state is-error" role="alert">{t.errore}</p>;
    return <p className="lab-state" aria-live="polite">{t.caricamento}</p>;
  }
  if (vuoto?.(l.data)) return <p className="lab-state">{empty}</p>;
  return <>{children(l.data)}</>;
}

function Sezione({
  id,
  titolo,
  lede,
  attiva,
  azione,
  children,
}: {
  id: string;
  titolo: string;
  lede?: string;
  attiva: boolean;
  azione?: ReactNode;
  children: ReactNode;
}): JSX.Element {
  return (
    <section id={id} aria-labelledby={`${id}-t`} className={`lab-panel${attiva ? " is-highlighted" : ""}`}>
      <div className="lab-panel-head">
        <div>
          <h2 id={`${id}-t`}>{titolo}</h2>
          {lede ? <p className="lab-muted">{lede}</p> : null}
        </div>
        {azione}
      </div>
      {children}
    </section>
  );
}

function useFormato(): { data: (iso: string | null) => string; ora: (iso: string) => string } {
  const loc = useLocale();
  return {
    data: (iso) =>
      iso ? new Date(iso).toLocaleString(loc, { dateStyle: "short", timeStyle: "short" }) : "—",
    ora: (iso) => new Date(iso).toLocaleTimeString(loc, { hour: "2-digit", minute: "2-digit" }),
  };
}

function quando(j: LabAiJob, t: Testi): string {
  if (j.kind === "interval") return t.ogniMin(j.interval_minutes ?? 0);
  const hh = String(j.hour_utc ?? 0).padStart(2, "0");
  const mm = String(j.minute ?? 0).padStart(2, "0");
  return t.ogniGiorno(`${hh}:${mm}`);
}

function EsitoBadge({ stato, testo }: { stato: string; testo: string }): JSX.Element {
  const tono = ["ok", "confirmed", "passed"].includes(stato)
    ? "is-ok"
    : ["error", "call_error", "reverted", "fallback", "failed"].includes(stato)
      ? "is-ko"
      : "is-wait";
  return <span className={`lab-badge ${tono}`}>{testo}</span>;
}

function percentoEventi(v: number | null, t: Testi): string {
  return percent(v, t.nonMisurato);
}

function Territorio({
  l,
  t,
}: {
  l: Loadable<LabTerritory>;
  t: Testi;
}): JSX.Element {
  return (
    <Stato l={l} t={t}>
      {(d) => {
        const misurate = d.regions.filter((r) => r.maturity !== null);
        const ordinate = [...misurate].sort((a, b) => b.events - a.events);
        const soglie = d.levels
          .map((lv) => `${lv.level}: ≥ ${lv.min_events} · ×${lv.min_lift}`)
          .join("; ");
        return (
          <>
            <div className="lab-split">
              <div className="lab-map-box">
                <LabMaturityMap regions={d.regions} label={t.mappa} />
                <Legend
                  items={[
                    ...MATURITY_COLORS.map((c, i) => ({ label: t.maturitaDi(i), color: c })),
                    { label: t.nonAncora, color: UNMEASURED_COLOR },
                  ]}
                />
              </div>
              <div className="lab-table-box">
                {ordinate.length === 0 ? (
                  <p className="lab-state">{t.curvaVuota}</p>
                ) : (
                  <Table className="lab-table">
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>{t.regione}</Table.Th>
                        <Table.Th>{t.eventi}</Table.Th>
                        <Table.Th>{t.presi(d.hit_window_hours)}</Table.Th>
                        <Table.Th>{t.caso}</Table.Th>
                        <Table.Th>{t.maturita}</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {ordinate.map((r) => (
                        <Table.Tr key={r.aoi_id}>
                          <Table.Td>{r.name}</Table.Td>
                          <Table.Td>{r.events}</Table.Td>
                          <Table.Td>{percentoEventi(r.hit_rate, t)}</Table.Td>
                          <Table.Td className="lab-muted">{percentoEventi(r.base_rate, t)}</Table.Td>
                          <Table.Td>
                            <span className="lab-maturity" aria-label={t.maturitaDi(r.maturity ?? 0)}>
                              {[1, 2, 3, 4].map((i) => (
                                <span
                                  key={i}
                                  style={{
                                    background:
                                      i <= (r.maturity ?? 0) ? maturityColor(r.maturity) : undefined,
                                  }}
                                />
                              ))}
                            </span>
                          </Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                )}
                <p className="lab-note">{t.casoNota}</p>
                <p className="lab-note">{t.sogliaNota(soglie)}</p>
                {d.regions.length > misurate.length ? (
                  <p className="lab-note">
                    {t.nonAncora}:{" "}
                    {d.regions
                      .filter((r) => r.maturity === null)
                      .map((r) => r.name)
                      .join(", ")}
                  </p>
                ) : null}
              </div>
            </div>
            <h3 className="lab-h3">{t.curva}</h3>
            {d.curve.length === 0 ? (
              <p className="lab-state">{t.curvaVuota}</p>
            ) : (
              <LearningCurve
                points={d.curve}
                hitLabel={t.curvaPresi}
                baseLabel={t.curvaCaso}
                title={`${t.curva} · ${t.pericoli[d.hazard]}`}
              />
            )}
          </>
        );
      }}
    </Stato>
  );
}

function valoreGate(id: LabGateId, v: number | null): string {
  if (v == null) return "";
  return id === "backtest_lead_hours" ? `${Math.round(v)} h` : `${Math.round(v * 100)} %`;
}

function Campione({ h, t }: { h: LabChampionHazard | undefined; t: Testi }): JSX.Element {
  return (
    <>
      <div className="lab-duo">
        <div className="lab-inset">
          <div className="lab-label">{t.campione}</div>
          <div className="lab-strong">{t.v1}</div>
        </div>
        <div className="lab-inset">
          <div className="lab-label">{t.sfidante}</div>
          <div className="lab-strong">
            {h?.challenger_version ? `ML v${h.challenger_version}` : t.nessunoSfidante}
          </div>
        </div>
      </div>
      <ul className="lab-gate">
        {(h?.gate ?? []).map((g) => (
          <li key={g.id}>
            <span
              className={`lab-dot ${g.passed === true ? "is-ok" : g.passed === false ? "is-ko" : "is-wait"}`}
              aria-hidden="true"
            />
            <span className="lab-grow">{t.gate[g.id]}</span>
            <span className="lab-muted">
              {g.passed === null
                ? t.nonMisurato
                : `${g.passed ? t.superato : t.nonSuperato}${g.value != null ? ` · ${valoreGate(g.id, g.value)}` : ""}`}
            </span>
          </li>
        ))}
      </ul>
      <p className="lab-note">{t.promozioneNota}</p>
    </>
  );
}

function Sessioni({ s, t }: { s: LabPlannerSession[]; t: Testi }): JSX.Element {
  const f = useFormato();
  return (
    <ul className="lab-list">
      {s.map((x) => (
        <li key={x.id} className={x.outcome === "call_error" ? "is-failed" : undefined}>
          <div className="lab-row">
            <EsitoBadge stato={x.outcome} testo={t.esitiSessione[x.outcome] ?? x.outcome} />
            <span>{t.pericoli[x.hazard as HazardType] ?? x.hazard}</span>
            <span className="lab-muted">{f.data(x.recorded_at)}</span>
            {x.model ? <span className="lab-muted">{`${t.modello} ${x.model}`}</span> : null}
          </div>
          <div className="lab-muted">
            {`${x.registered} ${t.registrate} · ${x.rejected} ${t.rifiutate} · ${x.duplicates} ${t.doppioni} · ${x.over_cap} ${t.oltreTetto}`}
          </div>
          {x.errors.length ? <div className="lab-error-text">{x.errors.join(" · ")}</div> : null}
        </li>
      ))}
    </ul>
  );
}

function Decisioni({ d, t }: { d: LabAiDecision[]; t: Testi }): JSX.Element {
  const f = useFormato();
  const n = lessons(d);
  return (
    <>
      <div className="lab-lessons" aria-label={t.lezioni}>
        <span className="lab-label">{t.lezioni}</span>
        <span><strong>{n.confirmed}</strong> {t.confermate}</span>
        <span><strong>{n.reverted}</strong> {t.annullate}</span>
        <span><strong>{n.pending}</strong> {t.inAttesa}</span>
      </div>
      <ol className="lab-timeline">
        {d.map((x) => (
          <li key={x.id}>
            <div className="lab-row">
              <span className="lab-decision">{t.decisioni[x.decision]}</span>
              <span className="lab-muted">{`${t.soggetti[x.subject_kind]} · ${x.subject_label}`}</span>
            </div>
            <p className="lab-rationale">{x.rationale_it}</p>
            <div className="lab-row lab-muted">
              <span>{f.data(x.decided_at)}</span>
              <span>
                {`${t.cancello}: ${x.gate_passed === null ? t.nonMisurato : x.gate_passed ? t.superato : t.nonSuperato}`}
              </span>
              {x.actor === GATE_ACTOR ? (
                <span>{t.cancelloAutomatico}</span>
              ) : x.model ? (
                <span>{`${t.modello} ${x.model}`}</span>
              ) : null}
              {x.hazard_type ? <span>{t.pericoli[x.hazard_type]}</span> : null}
              {x.region ? <span>{x.region}</span> : null}
              {x.confidence != null ? (
                <span>{`${t.fiducia} ${percent(x.confidence, t.nonMisurato)}`}</span>
              ) : null}
              <EsitoBadge stato={x.outcome} testo={t.esitiDecisione[x.outcome]} />
            </div>
            {x.outcome_note ? <p className="lab-note">{x.outcome_note}</p> : null}
          </li>
        ))}
      </ol>
    </>
  );
}

export function LabDashboardPage(): JSX.Element {
  const t = useTesti(T);
  const f = useFormato();
  const [hazard, setHazard] = useState<HazardType>("landslide");
  const [fase, setFase] = useState<number | null>(null);

  const stato = useLoad("stato", (s) => labApi.getStatoLab(s), LAB_REFRESH_MS);
  const jobs = useLoad("jobs", (s) => labApi.getLabAiJobs(s), LAB_REFRESH_MS);
  const usage = useLoad("usage", (s) => labApi.getLabAiUsage(s));
  const activity = useLoad("activity", (s) => labApi.getLabAiActivity(30, s));
  const overview = useLoad("overview", (s) => labApi.getLabOverview(s));
  const territory = useLoad(`territory-${hazard}`, (s) => labApi.getLabTerritory(hazard, s));
  const champion = useLoad("champion", (s) => labApi.getLabChampion(s));
  const timeline = useLoad("timeline", (s) => labApi.getLabTimeline(30, s), LAB_REFRESH_MS);
  const sessions = useLoad("sessions", (s) => labApi.getLabPlannerSessions(8, s));
  const decisions = useLoad("decisions", (s) => labApi.getLabAiDecisions(50, s));
  const checks = useLoad("checks", (s) => labApi.getLabScheduledChecks(s), LAB_REFRESH_MS);

  const prossimo = jobs.data ? nextAiJob(jobs.data.jobs) : null;
  const paused = stato.data?.control?.paused;
  const o = overview.data;
  const conti: (number | null)[] = [
    o?.verified_events ?? null,
    o?.compared_events ?? null,
    o?.proposals ?? null,
    o?.experiments_total ?? null,
    decisions.data ? decisions.data.length : null,
    o?.active_parameters ?? null,
  ];
  const scegliFase = (i: number): void => {
    setFase(i === fase ? null : i);
    const el = document.getElementById(SEZIONE_DI_FASE[i] ?? "");
    el?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  };
  const evidenziata = (id: string): boolean => fase !== null && SEZIONE_DI_FASE[fase] === id;
  const corse = (stato.data?.runs ?? []).filter((r) => r.state === "in_corso" || r.state === "in_coda");

  return (
    <div className="lab-page">
      <div className="lab-statusbar">
        <span className="lab-pill">
          <span
            className={`lab-dot ${paused === undefined ? "is-wait" : paused ? "is-ko" : "is-ok"}`}
            aria-hidden="true"
          />
          {paused === undefined ? t.statoIgnoto : paused ? t.inPausa : t.attivo}
        </span>
        <span className="lab-pill">
          {prossimo?.next_run_at
            ? `${t.prossimaAi}: ${t.lavori[prossimo.job_id] ?? prossimo.job_id} · ${f.ora(prossimo.next_run_at)}`
            : `${t.prossimaAi}: ${t.nessunaProssima}`}
        </span>
      </div>

      <div className="lab-main">
      <section className="lab-hero">
        <div className="lab-hero-text">
          <p className="lab-kicker">{t.occhiello}</p>
          <h1>{t.titolo}</h1>
          <p className="lab-lede">{t.lede}</p>
        </div>
        <div className="lab-tiles">
          <div className="lab-tile">
            <div className="lab-label">{t.eventiVerificati}</div>
            <div className="lab-big">{o ? o.verified_events : overview.error ? "—" : "…"}</div>
          </div>
          <div className="lab-tile">
            <div className="lab-label">{t.esperimentiMese}</div>
            <div className="lab-big">{o ? o.experiments_month : overview.error ? "—" : "…"}</div>
          </div>
          <div className="lab-tile">
            <div className="lab-label">{t.tettoAi}</div>
            <div className="lab-big">
              {usage.data
                ? usage.data.cap_used_percent == null
                  ? t.nonMisurato
                  : `${usage.data.cap_used_percent} %`
                : usage.error
                  ? "—"
                  : "…"}
            </div>
            {usage.data?.cap_used_percent != null ? (
              <Progress
                value={Math.min(100, usage.data.cap_used_percent)}
                size="sm"
                aria-label={t.tettoAi}
                classNames={{ section: "lab-gauge" }}
              />
            ) : null}
            {usage.data?.paused && usage.data.resumes_on ? (
              <div className="lab-note">{`${t.tettoPausa} ${usage.data.resumes_on}`}</div>
            ) : null}
          </div>
        </div>
      </section>

      <section aria-labelledby="lab-ciclo-t" className="lab-panel">
        <h2 id="lab-ciclo-t">{t.cicloTitolo}</h2>
        <p className="lab-muted">{t.cicloLede}</p>
        <div className="lab-stages">
          {t.fasi.map(([nome, cosa], i) => (
            <button
              key={nome}
              type="button"
              className={`lab-stage${fase === i ? " is-active" : ""}`}
              aria-pressed={fase === i}
              onClick={() => scegliFase(i)}
            >
              <span className="lab-label">{`${t.fase} ${i + 1}`}</span>
              <span className="lab-stage-name">{nome}</span>
              <span className="lab-stage-what">{cosa}</span>
              <span className="lab-stage-count">{conti[i] ?? "—"}</span>
            </button>
          ))}
        </div>
        <h3 className="lab-h3">{t.flusso}</h3>
        <FlowBars
          stages={t.fasi.map(([nome], i) => ({ label: nome, count: conti[i] ?? null, active: fase === i }))}
          unmeasured="—"
        />
      </section>

      <div className="lab-row-2">
        <Sezione
          id="lab-territorio"
          titolo={t.territorioTitolo}
          lede={t.territorioLede}
          attiva={evidenziata("lab-territorio")}
          azione={
            <SegmentedControl
              aria-label={t.pericolo}
              value={hazard}
              onChange={(v) => setHazard(v as HazardType)}
              data={HAZARDS.map((h) => ({ value: h, label: t.pericoli[h] }))}
            />
          }
        >
          <Territorio l={territory} t={t} />
        </Sezione>
        <Sezione
          id="lab-campione"
          titolo={t.campioneTitolo}
          lede={t.campioneLede}
          attiva={evidenziata("lab-campione")}
        >
          <Stato l={champion} t={t}>
            {(c) => <Campione h={c.hazards.find((x) => x.hazard === hazard)} t={t} />}
          </Stato>
        </Sezione>
      </div>

      <div className="lab-row-2">
        <Sezione id="lab-ai" titolo={t.aiTitolo} lede={t.aiLede} attiva={evidenziata("lab-ai")}>
          <Stato l={jobs} t={t}>
            {(d) => (
              <div className="lab-table-box">
                <Table className="lab-table">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>{t.lavoro}</Table.Th>
                      <Table.Th>{t.cheFa}</Table.Th>
                      <Table.Th>{t.quando}</Table.Th>
                      <Table.Th>{t.ultima}</Table.Th>
                      <Table.Th>{t.esito}</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {d.jobs.map((j) => (
                      <Table.Tr key={j.job_id}>
                        <Table.Td className="lab-strong">{t.lavori[j.job_id] ?? j.job_id}</Table.Td>
                        <Table.Td className="lab-soft">{j.description}</Table.Td>
                        <Table.Td>
                          {quando(j, t)}
                          {j.next_run_at ? (
                            <div className="lab-muted">
                              {`${j.overdue ? t.inRitardo : t.prossima} ${f.data(j.next_run_at)}`}
                            </div>
                          ) : null}
                        </Table.Td>
                        <Table.Td className="lab-muted">
                          {j.last_run ? f.data(j.last_run.started_at) : t.mai}
                          {j.last_run?.model ? <div>{`${t.modello} ${j.last_run.model}`}</div> : null}
                        </Table.Td>
                        <Table.Td>
                          {j.last_run ? (
                            <>
                              <EsitoBadge
                                stato={j.last_run.status}
                                testo={t.esiti[j.last_run.status] ?? j.last_run.status}
                              />
                              {j.last_run.error ? (
                                <div className="lab-error-text">{j.last_run.error}</div>
                              ) : null}
                            </>
                          ) : (
                            <span className="lab-muted">—</span>
                          )}
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </div>
            )}
          </Stato>
          <h3 className="lab-h3">{t.attivita}</h3>
          <Stato l={activity} t={t} vuoto={(a) => a.rows.length === 0} empty={t.attivitaVuota}>
            {(a) => (
              <StackedBars
                activity={a}
                roleLabel={(r) => t.ruoli[r] ?? r}
                title={t.attivita}
              />
            )}
          </Stato>
          <h3 className="lab-h3">{t.sessioni}</h3>
          <Stato l={sessions} t={t} vuoto={(s) => s.sessions.length === 0} empty={t.sessioniVuote}>
            {(s) => <Sessioni s={s.sessions} t={t} />}
          </Stato>
        </Sezione>

        <Sezione
          id="lab-decisioni"
          titolo={t.decisioniTitolo}
          lede={t.decisioniLede}
          attiva={evidenziata("lab-decisioni")}
        >
          <Stato l={decisions} t={t} vuoto={(d) => d.length === 0} empty={t.decisioniVuote}>
            {(d) => <Decisioni d={d} t={t} />}
          </Stato>
        </Sezione>
      </div>

      <Sezione id="lab-controlli" titolo={t.controlliTitolo} lede={t.controlliLede} attiva={false}>
        <Stato l={checks} t={t}>
          {(d) => <LabScheduledChecks checks={d.checks} />}
        </Stato>
      </Sezione>

      <Sezione
        id="lab-esperimenti"
        titolo={t.esperimentiTitolo}
        attiva={evidenziata("lab-esperimenti")}
        azione={<a href="#/laboratorio/esperimenti">{t.tutteLeCorse}</a>}
      >
        <Stato l={stato} t={t}>
          {() =>
            corse.length === 0 ? (
              <p className="lab-state">{t.esperimentiVuoti}</p>
            ) : (
              <div className="lab-runs">
                {corse.map((r) => (
                  <div key={r.id} className="lab-inset lab-run">
                    <div className="lab-row lab-muted">
                      <span>{r.issue ? `#${r.issue}` : r.command}</span>
                      <Badge variant="light" color={r.state === "in_corso" ? "blue" : "gray"}>
                        {t.statiCorsa[r.state] ?? r.state}
                      </Badge>
                    </div>
                    <div>{r.name}</div>
                    {r.progress == null ? (
                      <div className="lab-muted">{t.avanzamentoIgnoto}</div>
                    ) : (
                      <Progress
                        value={Math.round(r.progress * 100)}
                        size="sm"
                        aria-label={`${r.name}: ${Math.round(r.progress * 100)} %`}
                        classNames={{ section: "lab-gauge" }}
                      />
                    )}
                  </div>
                ))}
              </div>
            )
          }
        </Stato>
        <h3 className="lab-h3">{t.striscia}</h3>
        <Stato l={timeline} t={t} vuoto={(d) => d.runs.length === 0} empty={t.strisciaVuota}>
          {(d) => (
            <Gantt
              bars={ganttBars(d.runs, new Date(), d.days)}
              stateLabel={(s) => t.statiCorsa[s] ?? s}
              title={t.striscia}
              startLabel={t.trentaGiorni}
              endLabel={t.oggi}
            />
          )}
        </Stato>
      </Sezione>
      </div>
    </div>
  );
}

export default LabDashboardPage;
