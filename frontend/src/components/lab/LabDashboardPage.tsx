// `#/lab`: il laboratorio e l'AI in una pagina sola, come la mappa.
//
// Le interrogazioni ai modelli girano da sole, a orario, dentro il tetto
// mensile: qui si guarda che cosa hanno fatto. Le decisioni le prende l'AI e
// la pagina le racconta con l'esito verificato dopo; non c'è un bottone che
// scrive, e nessuna chiamata a un modello parte da qui. Ogni numero viene
// dall'API; quello che manca è «non misurato», mai zero. Dei modelli si
// contano i token, mai i dollari.
//
// Una dashboard, non un registro: in alto i numeri, poi il ciclo come
// diagramma, e ogni elenco lungo (decisioni, corse, controlli) mostra le prime
// righe e si apre a richiesta.

import { useState } from "react";
import type { JSX, ReactNode } from "react";
import { Progress, SegmentedControl, Table } from "@mantine/core";

import { testi, useLocale, useTesti } from "../../lib/i18n";
import {
  compactTokens,
  decisionsSince,
  decisionTone,
  LAB_REFRESH_MS,
  labApi,
  lessons,
  maturityColor,
  MATURITY_COLORS,
  nextAiJob,
  percent,
  RUN_STATES,
  runCounts,
  UNMEASURED_COLOR,
  useLoad,
  type Loadable,
} from "../../lib/lab-dashboard";
import { GATE_ACTOR } from "../../lib/lab-types";
import type {
  LabAiDecision,
  LabAiJob,
  LabChampion,
  LabGateId,
  LabPlannerSession,
  LabTerritory,
} from "../../lib/lab-types";
import type { HazardType } from "../../types";
import { CycleDiagram, Legend, LearningCurve, RunsPerDay, StackedBars, StateBar } from "./LabCharts";
import { LabMaturityMap } from "./LabMaturityMap";
import { LabObjectives } from "./LabObjectives";
import { LabForecastChecks } from "./LabForecastChecks";
import { LabScheduledChecks, STATO_TONO } from "./LabScheduledChecks";
import { config } from "../../lib/env";
import { RigaSoloInstallata } from "../SoloInstallata";

const T = testi(
  {
    demo: "Non incluso nella demo",
    demoConsumi: "I consumi dell'AI non sono nella demo.",
    tornaOggi: "← Torna a «Oggi»",
    occhiello: "Geo intelligence · laboratorio",
    titolo: "Ogni evento misurato rende Limen più esperto",
    lede: "Frane, alluvioni e incendi raccolti dalla cronaca e dagli enti vengono confrontati con quello che Limen aveva previsto. Gli errori diventano esperimenti, e l'AI decide a orario, da sola, che cosa entra in produzione.",
    attivo: "Laboratorio attivo",
    inPausa: "Laboratorio in pausa",
    statoIgnoto: "Stato del laboratorio non letto",
    prossimaAi: "Prossima AI",
    nessunaProssima: "nessun job AI in programma",
    numeri: "I numeri del laboratorio",
    eventiVerificati: "Eventi verificati",
    eventiConfrontati: "Eventi confrontati",
    verificatiSub: "cronaca, enti, Copernicus EMS ed EFFIS",
    quotaVerificati: (p: string) => `${p} dei verificati`,
    esperimentiMese: "Esperimenti nel mese",
    esperimentiSub: (corso: number, coda: number) => `${corso} in corso · ${coda} in coda`,
    lavoriAi: "Lavori AI programmati",
    prossimoSub: (nome: string, ora: string) => `prossimo: ${nome} · ${ora}`,
    decisioni7: "Decisioni AI, 7 giorni",
    decisioniSub: (go: number, nogo: number) => `${go} GO · ${nogo} NO-GO`,
    tokenMese: "Token nel mese",
    tettoSub: (p: number) => `${p} % del tetto mensile`,
    tettoPausa: "AI in pausa fino al",
    nonMisurato: "non misurato",
    caricamento: "Caricamento…",
    errore: "Lettura non riuscita: riprova fra poco.",
    cicloTitolo: "Il ciclo dell'apprendimento",
    cicloLede: "Dove si trova oggi ogni pezzo di conoscenza. Un clic su una fase porta alla sezione che ne parla.",
    cicloRitorno: "le regole in produzione si rimisurano sui nuovi eventi",
    fase: (i: number) => `Fase ${i + 1}`,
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
    nonAncoraRegioni: (n: number) => `${n} regioni non ancora misurate`,
    comeSiLegge: "Come si legge",
    casoNota: "Un tasso di successo senza il caso non si legge: «Caso» è la quota di eventi il cui comune era già in allerta nei giorni di fondo.",
    sogliaNota: (l: string) => `Maturità: il livello più alto con eventi e rapporto sul caso sufficienti (${l}).`,
    mappa: "Mappa della maturità per regione",
    curva: "Curva di apprendimento",
    curvaPresi: "Presi entro la finestra",
    curvaCaso: "Caso",
    curvaVuota: "Ancora nessun evento confrontato per questo pericolo.",
    mostraTutte: (n: number) => `Mostra tutte (${n})`,
    mostraMeno: "Mostra meno",
    campioneTitolo: "Campione e sfidante",
    campioneLede: "Il motore V1 resta in produzione finché un modello ML non lo batte sul cancello.",
    campione: "Campione",
    sfidante: "Sfidante in ombra",
    v1: "V1 deterministico",
    nessunoSfidante: "nessuno",
    cancelloPromozione: "Cancello di promozione",
    gate: {
      spatial_cv: "Validazione a blocchi spaziali",
      backtest_hit_rate: "Backtest: eventi presi",
      backtest_far: "Falsi allarmi a pari carico",
      backtest_lead_hours: "Anticipo medio",
    } as Record<LabGateId, string>,
    superato: "superato",
    nonSuperato: "non superato",
    trattinoNota: "— = non misurato: nessuno sfidante ha ancora una misura su quel cancello.",
    promozioneNota: "La promozione resta un comando: il laboratorio misura, non promuove.",
    aiTitolo: "AI programmata",
    aiLede: "Le interrogazioni ai modelli girano da sole, a orario, dentro il tetto mensile. L'AI propone e racconta: i punteggi restano del motore.",
    lavoro: "Lavoro",
    quando: "Quando",
    ultima: "Ultima volta",
    esito: "Esito",
    ogniGiorno: (hhmm: string) => `ogni giorno ${hhmm} UTC`,
    ogniSettimana: (giorno: string, hhmm: string) => `ogni ${giorno} ${hhmm} UTC`,
    giorni: ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"],
    verdetti: { GO: "GO", "NO-GO": "NO-GO", inconclusive: "inconcludente" } as Record<string, string>,
    cancelli: "cancelli",
    ogniMin: (m: number) => `ogni ${m} min`,
    mai: "mai",
    inRitardo: "in ritardo",
    prossima: "prossima",
    modello: "modello",
    dettaglio: "dettaglio",
    esiti: { ok: "ok", error: "errore", running: "in corso", skipped: "saltato" } as Record<string, string>,
    lavori: {
      "limen-briefing-enrichment": "Racconto regionale",
      "limen-fedelta-racconti": "Revisione di fedeltà",
      "limen-raccolta-eventi": "Raccolta eventi",
      "limen-qualita-dati": "Qualità dei dati",
      "limen-lab-planner": "Planner",
      "limen-lab-decider": "Decisore AI",
      "limen-live-eval": "Verifica degli agenti",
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
    conti: (reg: number, rif: number, dop: number, oltre: number) =>
      `${reg} registrate · ${rif} rifiutate · ${dop} doppioni · ${oltre} oltre il tetto`,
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
    leggiTutto: "Leggi tutto",
    riduci: "Riduci",
    decisioni: {
      accept: "Accettata",
      reject: "Respinta",
      go: "GO",
      no_go: "NO-GO",
      inconclusive: "Inconcludente",
      activate: "Attivati",
      rollback: "Ritirati",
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
    obiettiviTitolo: "Obiettivi",
    obiettiviLede: "I traguardi delle epiche verso cui lavora il laboratorio: il planner li riceve con la distanza che manca, il decisore AI vede quanto una corsa la accorcia. Il numero ufficiale viene dalla produzione o dal periodo di prova, mai dai dati su cui si tara.",
    previsioniTitolo: "Controlli sulle previsioni",
    previsioniLede:
      "Le domande ancora aperte sulle previsioni: quali dati aspettano, a che punto sono e che cosa le chiude. Partono da sole quando i dati bastano, e non cambiano nessuna soglia.",
    controlliTitolo: "Controlli programmati",
    controlliLede: "Le verifiche che prima aspettavano una persona: il laboratorio le corre da solo, a cadenza, e il decisore AI ne legge l'esito.",
    esperimentiTitolo: "Esperimenti",
    esperimentiLede: "Le corse del laboratorio negli ultimi 30 giorni, e quelle che vengono adesso.",
    esperimentiVuoti: "Nessuna corsa in corso o in coda.",
    prossimeCorse: "In corso e in coda",
    tutteLeCorse: "Tutte le corse, i report e la storia →",
    avanzamentoIgnoto: "avanzamento non noto",
    striscia: "Corse per giorno, ultimi 30 giorni",
    strisciaVuota: "Nessuna corsa negli ultimi 30 giorni.",
    perStato: "Corse per stato, ultimi 30 giorni",
    statiCorsa: {
      in_corso: "in corso",
      in_coda: "in coda",
      finito: "finito",
      fallito: "fallito",
      annullato: "annullato",
    } as Record<string, string>,
  },
  {
    demo: "Not part of the demo",
    demoConsumi: "AI usage is not part of the demo.",
    tornaOggi: "← Back to «Today»",
    occhiello: "Geo intelligence · laboratory",
    titolo: "Every measured event makes Limen more expert",
    lede: "Landslides, floods and wildfires collected from the news and from agencies are compared with what Limen had forecast. Errors become experiments, and the AI decides on a schedule, by itself, what reaches production.",
    attivo: "Laboratory running",
    inPausa: "Laboratory paused",
    statoIgnoto: "Laboratory state not read",
    prossimaAi: "Next AI",
    nessunaProssima: "no AI job scheduled",
    numeri: "The laboratory's numbers",
    eventiVerificati: "Verified events",
    eventiConfrontati: "Events compared",
    verificatiSub: "news, agencies, Copernicus EMS and EFFIS",
    quotaVerificati: (p: string) => `${p} of the verified`,
    esperimentiMese: "Experiments this month",
    esperimentiSub: (corso: number, coda: number) => `${corso} running · ${coda} queued`,
    lavoriAi: "Scheduled AI jobs",
    prossimoSub: (nome: string, ora: string) => `next: ${nome} · ${ora}`,
    decisioni7: "AI decisions, 7 days",
    decisioniSub: (go: number, nogo: number) => `${go} GO · ${nogo} NO-GO`,
    tokenMese: "Tokens this month",
    tettoSub: (p: number) => `${p} % of the monthly cap`,
    tettoPausa: "AI paused until",
    nonMisurato: "not measured",
    caricamento: "Loading…",
    errore: "Could not read this: try again shortly.",
    cicloTitolo: "The learning cycle",
    cicloLede: "Where each piece of knowledge is today. Click a stage to jump to the section about it.",
    cicloRitorno: "rules in production are measured again on new events",
    fase: (i: number) => `Stage ${i + 1}`,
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
    nonAncoraRegioni: (n: number) => `${n} regions not measured yet`,
    comeSiLegge: "How to read it",
    casoNota: "A hit rate without chance cannot be read: «Chance» is the share of events whose municipality was already on alert on the background days.",
    sogliaNota: (l: string) => `Maturity: the highest level with enough events and ratio over chance (${l}).`,
    mappa: "Map of maturity by region",
    curva: "Learning curve",
    curvaPresi: "Caught within the window",
    curvaCaso: "Chance",
    curvaVuota: "No event compared yet for this hazard.",
    mostraTutte: (n: number) => `Show all (${n})`,
    mostraMeno: "Show less",
    campioneTitolo: "Champion and challenger",
    campioneLede: "The V1 engine stays in production until an ML model beats it on the gate.",
    campione: "Champion",
    sfidante: "Shadow challenger",
    v1: "Deterministic V1",
    nessunoSfidante: "none",
    cancelloPromozione: "Promotion gate",
    gate: {
      spatial_cv: "Spatial-block validation",
      backtest_hit_rate: "Backtest: events caught",
      backtest_far: "False alarms at equal load",
      backtest_lead_hours: "Mean lead time",
    } as Record<LabGateId, string>,
    superato: "passed",
    nonSuperato: "not passed",
    trattinoNota: "— = not measured: no challenger has a measurement on that gate yet.",
    promozioneNota: "Promotion stays a command: the laboratory measures, it does not promote.",
    aiTitolo: "Scheduled AI",
    aiLede: "Model queries run by themselves, on schedule, within the monthly cap. The AI proposes and narrates: scores stay with the engine.",
    lavoro: "Job",
    quando: "When",
    ultima: "Last run",
    esito: "Outcome",
    ogniGiorno: (hhmm: string) => `daily ${hhmm} UTC`,
    ogniSettimana: (giorno: string, hhmm: string) => `every ${giorno} ${hhmm} UTC`,
    giorni: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    verdetti: { GO: "GO", "NO-GO": "NO-GO", inconclusive: "inconclusive" } as Record<string, string>,
    cancelli: "gates",
    ogniMin: (m: number) => `every ${m} min`,
    mai: "never",
    inRitardo: "overdue",
    prossima: "next",
    modello: "model",
    dettaglio: "details",
    esiti: { ok: "ok", error: "error", running: "running", skipped: "skipped" } as Record<string, string>,
    lavori: {
      "limen-briefing-enrichment": "Regional narrative",
      "limen-fedelta-racconti": "Faithfulness review",
      "limen-raccolta-eventi": "Event collection",
      "limen-qualita-dati": "Data quality",
      "limen-lab-planner": "Planner",
      "limen-lab-decider": "AI decider",
      "limen-live-eval": "Agent check",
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
    conti: (reg: number, rif: number, dop: number, oltre: number) =>
      `${reg} registered · ${rif} rejected · ${dop} duplicates · ${oltre} over the cap`,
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
    leggiTutto: "Read all",
    riduci: "Collapse",
    decisioni: {
      accept: "Accepted",
      reject: "Rejected",
      go: "GO",
      no_go: "NO-GO",
      inconclusive: "Inconclusive",
      activate: "Activated",
      rollback: "Rolled back",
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
    obiettiviTitolo: "Objectives",
    obiettiviLede: "The epics' targets the laboratory works toward: the planner receives them with the remaining gap, the AI decider sees how much a run closes it. The official number comes from production or the test period, never from the data the rules are tuned on.",
    previsioniTitolo: "Forecast checks",
    previsioniLede:
      "The questions still open on the forecasts: what data they wait for, how far they are and what closes them. They start by themselves when the data is enough, and change no threshold.",
    controlliTitolo: "Scheduled checks",
    controlliLede: "The checks that used to wait for a person: the laboratory runs them by itself, on a cadence, and the AI decider reads their outcome.",
    esperimentiTitolo: "Experiments",
    esperimentiLede: "The laboratory's runs in the last 30 days, and the ones coming next.",
    esperimentiVuoti: "No run in progress or queued.",
    prossimeCorse: "Running and queued",
    tutteLeCorse: "All runs, reports and history →",
    avanzamentoIgnoto: "progress unknown",
    striscia: "Runs per day, last 30 days",
    strisciaVuota: "No run in the last 30 days.",
    perStato: "Runs by state, last 30 days",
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
/** Quante righe si vedono prima di «mostra tutte». */
const REGIONI_VISIBILI = 6;
const DECISIONI_VISIBILI = 8;
const CORSE_VISIBILI = 5;
const SESSIONI_VISIBILI = 3;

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
  className,
  children,
}: {
  id: string;
  titolo: string;
  lede?: string;
  attiva: boolean;
  azione?: ReactNode;
  className?: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-t`}
      className={`lab-panel${attiva ? " is-highlighted" : ""}${className ? ` ${className}` : ""}`}
    >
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

/** Un bottone che apre e chiude un elenco lungo. */
function Espandi({
  aperto,
  totale,
  visibili,
  onToggle,
  t,
}: {
  aperto: boolean;
  totale: number;
  visibili: number;
  onToggle: () => void;
  t: Testi;
}): JSX.Element | null {
  if (totale <= visibili) return null;
  return (
    <button type="button" className="lab-link" aria-expanded={aperto} onClick={onToggle}>
      {aperto ? t.mostraMeno : t.mostraTutte(totale)}
    </button>
  );
}

function useFormato(): {
  data: (iso: string | null) => string;
  ora: (iso: string) => string;
  breve: (iso: string) => string;
} {
  const loc = useLocale();
  const ora = (iso: string): string =>
    new Date(iso).toLocaleTimeString(loc, { hour: "2-digit", minute: "2-digit" });
  return {
    data: (iso) =>
      iso ? new Date(iso).toLocaleString(loc, { dateStyle: "short", timeStyle: "short" }) : "—",
    ora,
    // Oggi basta l'ora; un altro giorno porta giorno e mese, senza l'anno.
    breve: (iso) =>
      new Date(iso).toDateString() === new Date().toDateString()
        ? ora(iso)
        : new Date(iso).toLocaleString(loc, {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          }),
  };
}

function quando(j: LabAiJob, t: Testi): string {
  if (j.kind === "interval") return t.ogniMin(j.interval_minutes ?? 0);
  const hh = String(j.hour_utc ?? 0).padStart(2, "0");
  const mm = String(j.minute ?? 0).padStart(2, "0");
  if (j.kind === "weekly" && j.weekday != null) {
    return t.ogniSettimana(t.giorni[j.weekday] ?? String(j.weekday), `${hh}:${mm}`);
  }
  return t.ogniGiorno(`${hh}:${mm}`);
}

function EsitoBadge({ stato, testo }: { stato: string; testo: string }): JSX.Element {
  const tono = ["ok", "confirmed", "passed", "GO"].includes(stato)
    ? "is-ok"
    : ["error", "call_error", "reverted", "fallback", "failed", "NO-GO"].includes(stato)
      ? "is-ko"
      : ["running"].includes(stato)
        ? "is-run"
        : "is-wait";
  return <span className={`lab-badge ${tono}`}>{testo}</span>;
}

function Kpi({
  label,
  value,
  sub,
  children,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  children?: ReactNode;
}): JSX.Element {
  return (
    <div className="lab-tile">
      <div className="lab-label">{label}</div>
      <div className="lab-big">{value}</div>
      {sub ? <div className="lab-tile-sub">{sub}</div> : null}
      {children}
    </div>
  );
}

function Territorio({ l, t }: { l: Loadable<LabTerritory>; t: Testi }): JSX.Element {
  const [tutte, setTutte] = useState(false);
  return (
    <Stato l={l} t={t}>
      {(d) => {
        const misurate = d.regions.filter((r) => r.maturity !== null);
        const ordinate = [...misurate].sort((a, b) => b.events - a.events);
        const visibili = tutte ? ordinate : ordinate.slice(0, REGIONI_VISIBILI);
        const nonMisurate = d.regions.filter((r) => r.maturity === null);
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
                    ...MATURITY_COLORS.map((c, i) => ({ label: String(i), color: c })),
                    { label: t.nonAncora, color: UNMEASURED_COLOR },
                  ]}
                />
              </div>
              <div className="lab-table-box">
                {ordinate.length === 0 ? (
                  <p className="lab-state">{t.curvaVuota}</p>
                ) : (
                  <Table className="lab-table lab-table-compact" verticalSpacing={6}>
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>{t.regione}</Table.Th>
                        <Table.Th className="lab-num">{t.eventi}</Table.Th>
                        <Table.Th className="lab-num">{t.presi(d.hit_window_hours)}</Table.Th>
                        <Table.Th className="lab-num">{t.caso}</Table.Th>
                        <Table.Th>{t.maturita}</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {visibili.map((r) => (
                        <Table.Tr key={r.aoi_id}>
                          <Table.Td>{r.name}</Table.Td>
                          <Table.Td className="lab-num">{r.events}</Table.Td>
                          <Table.Td className="lab-num">{percent(r.hit_rate, t.nonMisurato)}</Table.Td>
                          <Table.Td className="lab-num lab-muted">{percent(r.base_rate, t.nonMisurato)}</Table.Td>
                          <Table.Td>
                            <span className="lab-maturity" role="img" aria-label={t.maturitaDi(r.maturity ?? 0)}>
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
                <div className="lab-row">
                  <Espandi
                    aperto={tutte}
                    totale={ordinate.length}
                    visibili={REGIONI_VISIBILI}
                    onToggle={() => setTutte(!tutte)}
                    t={t}
                  />
                  {nonMisurate.length ? (
                    <span className="lab-note">{t.nonAncoraRegioni(nonMisurate.length)}</span>
                  ) : null}
                </div>
                <details className="lab-more">
                  <summary>{t.comeSiLegge}</summary>
                  <p className="lab-note">{t.casoNota}</p>
                  <p className="lab-note">{t.sogliaNota(soglie)}</p>
                  {nonMisurate.length ? (
                    <p className="lab-note">
                      {`${t.nonAncora}: ${nonMisurate.map((r) => r.name).join(", ")}`}
                    </p>
                  ) : null}
                </details>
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
              </div>
            </div>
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

/** Campione e sfidante per i tre pericoli in una matrice: una colonna per
 *  pericolo, una riga per cancello. La colonna del pericolo scelto è accesa. */
function Campione({ c, hazard, t }: { c: LabChampion; hazard: HazardType; t: Testi }): JSX.Element {
  const per = HAZARDS.map((h) => c.hazards.find((x) => x.hazard === h));
  const ids = (per.find((x) => x)?.gate ?? []).map((g) => g.id);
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
            {per.some((x) => x?.challenger_version)
              ? per
                  .filter((x) => x?.challenger_version)
                  .map((x) => `ML v${x!.challenger_version}`)
                  .filter((v, i, a) => a.indexOf(v) === i)
                  .join(" · ")
              : t.nessunoSfidante}
          </div>
        </div>
      </div>
      <div className="lab-table-box">
        <table className="lab-matrix">
          <caption className="lab-label">{t.cancelloPromozione}</caption>
          <thead>
            <tr>
              <th scope="col" />
              {HAZARDS.map((h) => (
                <th key={h} scope="col" className={h === hazard ? "is-current" : undefined}>
                  {t.pericoli[h]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">{t.sfidante}</th>
              {per.map((x, i) => (
                <td key={HAZARDS[i]} className={HAZARDS[i] === hazard ? "is-current" : undefined}>
                  {x?.challenger_version ? `ML v${x.challenger_version}` : "—"}
                </td>
              ))}
            </tr>
            {ids.map((id) => (
              <tr key={id}>
                <th scope="row">{t.gate[id]}</th>
                {per.map((x, i) => {
                  const g = x?.gate.find((y) => y.id === id);
                  const stato =
                    g?.passed == null ? t.nonMisurato : g.passed ? t.superato : t.nonSuperato;
                  return (
                    <td
                      key={HAZARDS[i]}
                      className={HAZARDS[i] === hazard ? "is-current" : undefined}
                      aria-label={`${t.pericoli[HAZARDS[i]!]}, ${t.gate[id]}: ${stato}${g?.value != null ? ` ${valoreGate(id, g.value)}` : ""}`}
                    >
                      {g?.passed == null ? (
                        <span aria-hidden="true" className="lab-muted">—</span>
                      ) : (
                        <>
                          <span className={`lab-dot ${g.passed ? "is-ok" : "is-ko"}`} aria-hidden="true" />
                          <span aria-hidden="true">{g.value != null ? valoreGate(id, g.value) : stato}</span>
                        </>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="lab-note">{t.trattinoNota}</p>
      <p className="lab-note">{t.promozioneNota}</p>
    </>
  );
}

function Sessioni({ s, t }: { s: LabPlannerSession[]; t: Testi }): JSX.Element {
  const f = useFormato();
  return (
    <ul className="lab-list">
      {s.slice(0, SESSIONI_VISIBILI).map((x) => (
        <li key={x.id}>
          <div className="lab-row">
            <EsitoBadge stato={x.outcome} testo={t.esitiSessione[x.outcome] ?? x.outcome} />
            <span>{t.pericoli[x.hazard as HazardType] ?? x.hazard}</span>
            <span className="lab-muted">{f.data(x.recorded_at)}</span>
            {x.model ? <span className="lab-muted">{`${t.modello} ${x.model}`}</span> : null}
            <span className="lab-muted">{t.conti(x.registered, x.rejected, x.duplicates, x.over_cap)}</span>
          </div>
          {x.errors.length ? (
            <details className="lab-more">
              <summary>{t.dettaglio}</summary>
              <div className="lab-error-text">{x.errors.join(" · ")}</div>
            </details>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function Decisione({ x, t }: { x: LabAiDecision; t: Testi }): JSX.Element {
  const f = useFormato();
  const [aperta, setAperta] = useState(false);
  const lunga = x.rationale_it.length > 90;
  return (
    <li className={`lab-dec ${decisionTone(x.decision)}`}>
      <div className="lab-dec-head">
        <span className={`lab-badge ${decisionTone(x.decision)}`}>{t.decisioni[x.decision]}</span>
        <span className="lab-dec-subject" title={x.subject_label}>
          {x.subject_label}
        </span>
        <time className="lab-muted" dateTime={x.decided_at}>
          {f.data(x.decided_at)}
        </time>
      </div>
      <p className={`lab-rationale${aperta ? "" : " is-clamped"}`}>{x.rationale_it}</p>
      <div className="lab-row lab-dec-meta">
        <span>{t.soggetti[x.subject_kind]}</span>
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
        {x.confidence != null ? <span>{`${t.fiducia} ${percent(x.confidence, t.nonMisurato)}`}</span> : null}
        <EsitoBadge stato={x.outcome} testo={t.esitiDecisione[x.outcome]} />
        {lunga ? (
          <button type="button" className="lab-link" aria-expanded={aperta} onClick={() => setAperta(!aperta)}>
            {aperta ? t.riduci : t.leggiTutto}
          </button>
        ) : null}
      </div>
      {x.outcome_note ? <p className="lab-note">{x.outcome_note}</p> : null}
    </li>
  );
}

function Decisioni({ d, t }: { d: LabAiDecision[]; t: Testi }): JSX.Element {
  const [tutte, setTutte] = useState(false);
  const n = lessons(d);
  return (
    <>
      <div className="lab-lessons" aria-label={t.lezioni}>
        <span className="lab-label">{t.lezioni}</span>
        <span className="lab-lesson is-ok"><strong>{n.confirmed}</strong> {t.confermate}</span>
        <span className="lab-lesson is-ko"><strong>{n.reverted}</strong> {t.annullate}</span>
        <span className="lab-lesson"><strong>{n.pending}</strong> {t.inAttesa}</span>
      </div>
      <ol className="lab-timeline">
        {(tutte ? d : d.slice(0, DECISIONI_VISIBILI)).map((x) => (
          <Decisione key={x.id} x={x} t={t} />
        ))}
      </ol>
      <Espandi
        aperto={tutte}
        totale={d.length}
        visibili={DECISIONI_VISIBILI}
        onToggle={() => setTutte(!tutte)}
        t={t}
      />
    </>
  );
}

function LavoriAi({ jobs, t }: { jobs: LabAiJob[]; t: Testi }): JSX.Element {
  const f = useFormato();
  return (
    <div className="lab-table-box">
      <Table className="lab-table lab-table-compact lab-table-stack" verticalSpacing={6}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>{t.lavoro}</Table.Th>
            <Table.Th>{t.quando}</Table.Th>
            <Table.Th>{t.ultima}</Table.Th>
            <Table.Th>{t.esito}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {jobs.map((j) => (
            <Table.Tr key={j.job_id}>
              <Table.Td className="lab-cell-main">
                <div className="lab-strong">{t.lavori[j.job_id] ?? j.job_id}</div>
                <div className="lab-ellipsis lab-muted" title={j.description}>
                  {j.description}
                </div>
              </Table.Td>
              <Table.Td className="lab-nowrap">
                {quando(j, t)}
                {j.next_run_at ? (
                  <div className={j.overdue ? "lab-warn" : "lab-muted"}>
                    {`${j.overdue ? t.inRitardo : t.prossima} ${f.breve(j.next_run_at)}`}
                  </div>
                ) : null}
              </Table.Td>
              <Table.Td className="lab-muted lab-nowrap">
                {j.last_run ? f.breve(j.last_run.started_at) : t.mai}
                {j.last_run?.model ? (
                  <div className="lab-ellipsis lab-model" title={j.last_run.model}>
                    {j.last_run.model}
                  </div>
                ) : null}
              </Table.Td>
              <Table.Td>
                {j.last_run ? (
                  <>
                    <EsitoBadge stato={j.last_run.status} testo={t.esiti[j.last_run.status] ?? j.last_run.status} />
                    {j.last_run.verdict ? (
                      <>
                        {" "}
                        <EsitoBadge stato={j.last_run.verdict} testo={t.verdetti[j.last_run.verdict] ?? j.last_run.verdict} />
                      </>
                    ) : null}
                    {j.last_run.gates && j.last_run.gates.length > 0 ? (
                      <details className="lab-more">
                        <summary>{t.cancelli}</summary>
                        <ul className="lab-gates">
                          {j.last_run.gates.map((g) => (
                            <li key={g.gate}>
                              <strong>{g.gate}</strong>{" "}
                              {g.verdict ? (t.verdetti[g.verdict] ?? g.verdict) : "—"}
                              {g.reasons.length > 0 ? (
                                <div className="lab-muted">{g.reasons.join(" · ")}</div>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      </details>
                    ) : null}
                    {j.last_run.error ? (
                      <details className="lab-more">
                        <summary>{t.dettaglio}</summary>
                        <div className="lab-error-text">{j.last_run.error}</div>
                      </details>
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
  );
}

export function LabDashboardPage(): JSX.Element {
  const t = useTesti(T);
  const f = useFormato();
  const loc = useLocale();
  const [hazard, setHazard] = useState<HazardType>("landslide");
  const [fase, setFase] = useState<number | null>(null);
  const [tutteLeCorse, setTutteLeCorse] = useState(false);

  const stato = useLoad("stato", (s) => labApi.getStatoLab(s), LAB_REFRESH_MS);
  const jobs = useLoad("jobs", (s) => labApi.getLabAiJobs(s), LAB_REFRESH_MS);
  // In demo i consumi non ci sono: le due letture non partono.
  const usage = useLoad("usage", (s) =>
    config.demo ? new Promise<never>(() => {}) : labApi.getLabAiUsage(s),
  );
  const activity = useLoad("activity", (s) =>
    config.demo ? new Promise<never>(() => {}) : labApi.getLabAiActivity(30, s),
  );
  const overview = useLoad("overview", (s) => labApi.getLabOverview(s));
  const territory = useLoad(`territory-${hazard}`, (s) => labApi.getLabTerritory(hazard, s));
  const champion = useLoad("champion", (s) => labApi.getLabChampion(s));
  const timeline = useLoad("timeline", (s) => labApi.getLabTimeline(30, s), LAB_REFRESH_MS);
  const sessions = useLoad("sessions", (s) => labApi.getLabPlannerSessions(8, s));
  const decisions = useLoad("decisions", (s) => labApi.getLabAiDecisions(50, s));
  const forecastChecks = useLoad(
    "forecast-checks",
    (s) => labApi.getLabForecastChecks(s),
    LAB_REFRESH_MS,
  );
  const checks = useLoad("checks", (s) => labApi.getLabScheduledChecks(s), LAB_REFRESH_MS);
  const objectives = useLoad("objectives", (s) => labApi.getLabObjectives(s), LAB_REFRESH_MS);

  const adesso = new Date();
  const prossimo = jobs.data ? nextAiJob(jobs.data.jobs) : null;
  const paused = stato.data?.control?.paused;
  const o = overview.data;
  const attesa = (l: Loadable<unknown>): string => (l.error ? "—" : "…");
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
  const inCorso = corse.filter((r) => r.state === "in_corso").length;
  const settimana = decisions.data ? decisionsSince(decisions.data, adesso, 7) : null;
  const token = usage.data ? usage.data.input_tokens + usage.data.output_tokens : null;
  const statoCorsa = (s: string): string => t.statiCorsa[s] ?? s;

  return (
    <div className="lab-page">
      <div className="lab-statusbar">
        <a href="#/lab" className="lab-pill">{t.tornaOggi}</a>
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
        <header className="lab-hero">
          <p className="lab-kicker">{t.occhiello}</p>
          <h1>{t.titolo}</h1>
          <p className="lab-lede">{t.lede}</p>
        </header>

        <section className="lab-tiles" aria-label={t.numeri}>
          <Kpi
            label={t.eventiVerificati}
            value={o ? o.verified_events : attesa(overview)}
            sub={t.verificatiSub}
          />
          <Kpi
            label={t.eventiConfrontati}
            value={o ? o.compared_events : attesa(overview)}
            sub={
              o && o.verified_events > 0
                ? t.quotaVerificati(percent(o.compared_events / o.verified_events, t.nonMisurato))
                : null
            }
          />
          <Kpi
            label={t.esperimentiMese}
            value={o ? o.experiments_month : attesa(overview)}
            sub={stato.data ? t.esperimentiSub(inCorso, corse.length - inCorso) : null}
          />
          <Kpi
            label={t.lavoriAi}
            value={jobs.data ? jobs.data.jobs.length : attesa(jobs)}
            sub={
              prossimo?.next_run_at
                ? t.prossimoSub(t.lavori[prossimo.job_id] ?? prossimo.job_id, f.ora(prossimo.next_run_at))
                : jobs.data
                  ? t.nessunaProssima
                  : null
            }
          />
          <Kpi
            label={t.decisioni7}
            value={settimana ? settimana.length : attesa(decisions)}
            sub={
              settimana
                ? t.decisioniSub(
                    settimana.filter((d) => d.decision === "go").length,
                    settimana.filter((d) => d.decision === "no_go").length,
                  )
                : null
            }
          />
          <Kpi
            label={t.tokenMese}
            value={config.demo ? "—" : token != null ? compactTokens(token, loc) : attesa(usage)}
            sub={
              config.demo
                ? t.demo
                : usage.data?.paused && usage.data.resumes_on
                ? `${t.tettoPausa} ${usage.data.resumes_on}`
                : usage.data?.cap_used_percent != null
                  ? t.tettoSub(usage.data.cap_used_percent)
                  : usage.data
                    ? t.nonMisurato
                    : null
            }
          >
            {usage.data?.cap_used_percent != null ? (
              <Progress
                value={Math.min(100, usage.data.cap_used_percent)}
                size="sm"
                aria-label={t.tettoSub(usage.data.cap_used_percent)}
                classNames={{ section: "lab-gauge" }}
              />
            ) : null}
          </Kpi>
        </section>

        <Sezione id="lab-obiettivi" titolo={t.obiettiviTitolo} lede={t.obiettiviLede} attiva={false}>
          <Stato l={objectives} t={t}>
            {(d) => <LabObjectives objectives={d.objectives} />}
          </Stato>
        </Sezione>

        <section aria-labelledby="lab-ciclo-t" className="lab-panel">
          <div className="lab-panel-head">
            <div>
              <h2 id="lab-ciclo-t">{t.cicloTitolo}</h2>
              <p className="lab-muted">{t.cicloLede}</p>
            </div>
          </div>
          <CycleDiagram
            stages={t.fasi.map(([nome, cosa], i) => ({
              name: nome,
              what: cosa,
              count: conti[i] ?? null,
              decision: i === 4,
            }))}
            active={fase}
            onPick={scegliFase}
            title={t.cicloTitolo}
            loopLabel={t.cicloRitorno}
            stageLabel={t.fase}
          />
          <ol className="lab-cycle-legend">
            {t.fasi.map(([nome, cosa], i) => (
              <li key={nome} className={fase === i ? "is-active" : undefined}>
                <strong>{nome}</strong> {cosa}
              </li>
            ))}
          </ol>
        </section>

        <div className="lab-grid-2">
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
              {(c) => <Campione c={c} hazard={hazard} t={t} />}
            </Stato>
          </Sezione>
        </div>

        <div className="lab-grid-2 is-even">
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

          <Sezione id="lab-ai" titolo={t.aiTitolo} lede={t.aiLede} attiva={evidenziata("lab-ai")}>
            <Stato l={jobs} t={t}>
              {(d) => <LavoriAi jobs={d.jobs} t={t} />}
            </Stato>
            <h3 className="lab-h3">{t.attivita}</h3>
            {config.demo ? (
              <RigaSoloInstallata testo={t.demoConsumi} />
            ) : (
              <Stato l={activity} t={t} vuoto={(a) => a.rows.length === 0} empty={t.attivitaVuota}>
                {(a) => <StackedBars activity={a} roleLabel={(r) => t.ruoli[r] ?? r} title={t.attivita} />}
              </Stato>
            )}
            <h3 className="lab-h3">{t.sessioni}</h3>
            <Stato l={sessions} t={t} vuoto={(s) => s.sessions.length === 0} empty={t.sessioniVuote}>
              {(s) => <Sessioni s={s.sessions} t={t} />}
            </Stato>
          </Sezione>
        </div>

        <Sezione
          id="lab-previsioni"
          titolo={t.previsioniTitolo}
          lede={t.previsioniLede}
          attiva={false}
        >
          <Stato l={forecastChecks} t={t}>
            {(d) => <LabForecastChecks checks={d.checks} />}
          </Stato>
        </Sezione>

        <Sezione id="lab-controlli" titolo={t.controlliTitolo} lede={t.controlliLede} attiva={false}>
          <Stato l={checks} t={t}>
            {(d) => <LabScheduledChecks checks={d.checks} now={adesso} />}
          </Stato>
        </Sezione>

        <Sezione
          id="lab-esperimenti"
          titolo={t.esperimentiTitolo}
          lede={t.esperimentiLede}
          attiva={evidenziata("lab-esperimenti")}
          azione={
            <a className="lab-link" href="#/laboratorio/esperimenti">
              {t.tutteLeCorse}
            </a>
          }
        >
          <div className="lab-grid-2 is-inner">
            <div className="lab-stack">
              <Stato l={timeline} t={t} vuoto={(d) => d.runs.length === 0} empty={t.strisciaVuota}>
                {(d) => (
                  <>
                    <h3 className="lab-h3">{t.perStato}</h3>
                    <StateBar counts={runCounts(d.runs)} order={RUN_STATES} label={statoCorsa} title={t.perStato} />
                    <h3 className="lab-h3">{t.striscia}</h3>
                    <RunsPerDay
                      runs={d.runs}
                      days={d.days}
                      now={adesso}
                      order={RUN_STATES}
                      stateLabel={statoCorsa}
                      title={t.striscia}
                    />
                  </>
                )}
              </Stato>
            </div>
            <div className="lab-stack">
              <h3 className="lab-h3">{t.prossimeCorse}</h3>
              <Stato l={stato} t={t}>
                {() =>
                  corse.length === 0 ? (
                    <p className="lab-state">{t.esperimentiVuoti}</p>
                  ) : (
                    <>
                      <ul className="lab-runs">
                        {(tutteLeCorse ? corse : corse.slice(0, CORSE_VISIBILI)).map((r) => (
                          <li key={r.id} className="lab-run">
                            <div className="lab-run-head">
                              <span className={`lab-badge ${STATO_TONO[r.state] ?? "is-wait"}`}>
                                {statoCorsa(r.state)}
                              </span>
                              <span className="lab-run-name" title={r.name}>
                                {r.name}
                              </span>
                              <span className="lab-muted">{r.issue ? `#${r.issue}` : r.command}</span>
                            </div>
                            {r.state === "in_corso" ? (
                              r.progress == null ? (
                                <div className="lab-note">{t.avanzamentoIgnoto}</div>
                              ) : (
                                <Progress
                                  value={Math.round(r.progress * 100)}
                                  size="sm"
                                  aria-label={`${r.name}: ${Math.round(r.progress * 100)} %`}
                                  classNames={{ section: "lab-gauge" }}
                                />
                              )
                            ) : null}
                          </li>
                        ))}
                      </ul>
                      <Espandi
                        aperto={tutteLeCorse}
                        totale={corse.length}
                        visibili={CORSE_VISIBILI}
                        onToggle={() => setTutteLeCorse(!tutteLeCorse)}
                        t={t}
                      />
                    </>
                  )
                }
              </Stato>
            </div>
          </div>
        </Sezione>
      </div>
    </div>
  );
}

export default LabDashboardPage;
