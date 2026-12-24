// L'Osservatorio scientifico (#834): il tabellone delle misure per pericolo, in
// sola lettura. Non misura niente: rimette in fila le verifiche dal vivo, l'ultimo
// benchmark e l'ultimo backtest di ogni pericolo, ognuno con fonte, unità,
// denominatore e periodo, e il registro degli esperimenti del laboratorio.
//
// Tre regole che la pagina non rompe: il tasso di base sta sempre accanto al
// hit rate; un intervallo che la fonte non dà si dice («intervallo non
// disponibile»), non si sottintende; un gate superato non è una promozione,
// che resta una decisione dell'operatore.

import { useEffect, useState } from "react";
import type { JSX, ReactNode } from "react";

import { defaultApiClient } from "../lib/api-client";
import { copernicusModificato } from "../lib/attribuzioni";
import { config } from "../lib/env";

import { NOMI_PERICOLO } from "../lib/hazard";
import { testi, useLingua, useTesti } from "../lib/i18n";
import type {
  BacktestOss,
  BenchmarkOss,
  HazardType,
  EsperimentoOss,
  IntervalloOss,
  LetturaOss,
  LiveOss,
  MotoreOss,
  Osservatorio,
  PericoloOss,
  PeriodoOss,
  QuotaOss,
  TassoBaseOss,
} from "../types";
import { RigaSoloInstallata } from "./SoloInstallata";

const ISSUE_URL = "https://github.com/agent-engineering-studio/limen/issues/";

/** Pure: «12.5 %» o il trattino se non misurato (mai «0 %»). */
export function pct(x: number | null | undefined): string {
  return x == null ? "—" : `${(x * 100).toFixed(1)} %`;
}

/** Pure: la quota con il suo denominatore, «75.0 % (3 su 4)». */
export function quota(q: QuotaOss | null | undefined, su: string): string {
  if (!q || q.value == null) return "—";
  if (q.numerator != null && q.denominator != null) {
    return `${pct(q.value)} (${q.numerator} ${su} ${q.denominator})`;
  }
  return pct(q.value);
}

/** Pure: «[61.2 % – 85.0 %]», o la frase che lo dice assente. */
export function intervallo(
  i: IntervalloOss | null | undefined,
  assente: string,
): string {
  return i ? `[${pct(i.low)} – ${pct(i.high)}]` : assente;
}

/** Pure: il rapporto hit rate / tasso di base, «×3.0». */
export function rapporto(x: number | null | undefined): string {
  return x == null ? "—" : `×${x.toFixed(1)}`;
}

/** Pure: un periodo come «2025-01-01 → 2025-06-30 (181 giorni)». */
export function periodo(
  p: PeriodoOss | null | undefined,
  giorni: string,
): string {
  if (!p || (!p.from && !p.to)) return "—";
  const g = p.days != null ? ` (${p.days} ${giorni})` : "";
  return `${(p.from ?? "…").slice(0, 10)} → ${(p.to ?? "…").slice(0, 10)}${g}`;
}

const T = testi(
  {
    reportDemo: "I report degli esperimenti non sono nella demo.",
    pagina: "Osservatorio scientifico",
    eyebrow: "Ricerca · in sola lettura",
    titolo: "Osservatorio scientifico",
    lede: "Quanto bene Limen ha visto gli eventi, pericolo per pericolo, con i numeri che esistono già: le verifiche dal vivo, l'ultimo benchmark e l'ultimo backtest. Ogni numero porta la sua fonte, il denominatore e il periodo; il tasso di base sta sempre accanto al hit rate, perché senza non si legge.",
    obiettivo:
      "Obiettivo dell'epica #345: 90 % degli eventi colti con al più il 10 % dei comuni-giorno in allerta. È un obiettivo, non una prestazione acquisita.",
    caricamento: "Caricamento dell'osservatorio…",
    errore: "Impossibile leggere l'osservatorio.",
    degradato: (cosa: string) =>
      `Lettura non riuscita: ${cosa}. Quella parte è vuota perché non letta, non perché manchino i dati.`,
    champion: "Champion e sfidanti",
    championLede: (motore: string, modo: string) =>
      `In produzione: motore «${motore}», modalità «${modo}». Il motore deterministico V1 resta il riferimento.`,
    promozione:
      "La promozione di uno sfidante è una decisione dell'operatore: un gate superato non promuove niente, e questa pagina non lo fa.",
    nessunDato: "Nessuna misura per questo pericolo.",
    live: "Verifiche dal vivo",
    liveFonte:
      "Fonte: registro delle verifiche (limen verifications-report); unità: evento.",
    benchmark: "Benchmark champion–challenger",
    benchmarkFonte: (id: number, nome: string) =>
      `Fonte: esperimento #${id} «${nome}» (limen benchmark); unità: comune-giorno.`,
    backtest: "Backtest",
    backtestFonte: (id: number, nome: string, aoi: string) =>
      `Fonte: esperimento #${id} «${nome}» su ${aoi}; unità: cella.`,
    periodo: "Periodo",
    periodoProva: "Giorni di prova",
    periodoCalibrazione: "Giorni di calibrazione",
    periodoAssente: "periodo nel manifest del benchmark",
    giorni: "giorni",
    su: "su",
    metrica: "Misura",
    valore: "Valore",
    intervalloCol: "Intervallo (bootstrap)",
    intervalloAssente: "intervallo non disponibile",
    hitRate: "Hit rate (≥ Moderato prima dell'evento)",
    hitRateBench: "Hit rate (compreso il giorno D)",
    hitRateAnticipo: "Hit rate con anticipo dimostrato",
    anticipate: "Anticipate sopra lo sfondo (≥ 6 h)",
    tassoBase: "Tasso di base",
    definizione: {
      background_moderate: "comune già ≥ Moderato da 10 a 4 giorni prima",
      alert_load:
        "quota in allerta: quanto coglierebbe un'allerta a caso con lo stesso carico",
      season_base_rate: "giorni di stagione già in allerta",
    } satisfies Record<TassoBaseOss["definition"], string>,
    rapporto: "Rapporto hit rate / tasso di base",
    far: "FAR (falsi allarmi sulle allerte)",
    farAssente: "non misurato da questa fonte",
    carico: "Carico (quota in allerta)",
    caricoAssente:
      "non calcolato qui: legge tutto lo storico (limen verifications-report)",
    precisione: "Precisione",
    prAuc: "PR-AUC",
    anticipoMediano: (n: number) => `Anticipo mediano (su ${n} anticipate)`,
    anticipoMedio: "Anticipo medio",
    anticipoGiorni: (g: string) =>
      `Colti con almeno ${g} ${g === "1" ? "giorno" : "giorni"} di anticipo`,
    soglia: "Soglia",
    eventi: "Eventi",
    nonVerificabili: (n: number) =>
      `più ${n} non verificabili, fuori dal denominatore`,
    aCarico: "A carico fisso",
    pubbliche: "Alle soglie pubbliche",
    sfidanti: "Sfidanti",
    motore: "Motore",
    differenza: "Differenza dal champion",
    gate: "Gate",
    gateNessuno: "nessun gate",
    nonRegredisce: "non peggiora il champion",
    regredisce: "peggiora il champion",
    decisione: "Decisione umana",
    nessunaDecisione: "non ancora decisa",
    registro: "Registro degli esperimenti",
    registroLede:
      "Le corse del laboratorio: stato, la metrica principale, la decisione GO/NO-GO con la sua nota (scritta solo da limen lab decide) e il report archiviato.",
    nessunEsperimento: "Nessun esperimento registrato.",
    colId: "N.",
    colNome: "Esperimento",
    colPericolo: "Pericolo",
    colStato: "Stato",
    colMetrica: "Metrica",
    colDecisione: "Decisione",
    colReport: "Report",
    scarica: "Markdown",
    tutti: "tutti",
    chiaveMetrica: {
      hit_rate: "hit rate",
      hit_rate_lead_at_fixed_load: "hit rate con anticipo, a carico fisso",
    } as Record<string, string>,
    nelReport: "nel report",
    vediLaboratorio:
      "Le corse in coda e in corso, e i loro tentativi, sono nel Laboratorio.",
    laboratorio: "Apri il Laboratorio",
  },
  {
    reportDemo: "Experiment reports are not part of the demo.",
    pagina: "Scientific observatory",
    eyebrow: "Research · read-only",
    titolo: "Scientific observatory",
    lede: "How well Limen saw the events, hazard by hazard, with the numbers that already exist: live checks, the latest benchmark and the latest backtest. Every number carries its source, denominator and period; the base rate always sits next to the hit rate, because without it the hit rate cannot be read.",
    obiettivo:
      "Target of epic #345: 90 % of events caught with at most 10 % of municipality-days on alert. It is a target, not an achieved performance.",
    caricamento: "Loading the observatory…",
    errore: "Could not read the observatory.",
    degradato: (cosa: string) =>
      `Read failed: ${cosa}. That part is empty because it was not read, not because data are missing.`,
    champion: "Champion and challengers",
    championLede: (motore: string, modo: string) =>
      `In production: engine "${motore}", mode "${modo}". The deterministic V1 engine stays the reference.`,
    promozione:
      "Promoting a challenger is an operator decision: a passed gate promotes nothing, and this page does not either.",
    nessunDato: "No measurement for this hazard.",
    live: "Live checks",
    liveFonte:
      "Source: the checks register (limen verifications-report); unit: event.",
    benchmark: "Champion–challenger benchmark",
    benchmarkFonte: (id: number, nome: string) =>
      `Source: experiment #${id} "${nome}" (limen benchmark); unit: municipality-day.`,
    backtest: "Backtest",
    backtestFonte: (id: number, nome: string, aoi: string) =>
      `Source: experiment #${id} "${nome}" over ${aoi}; unit: cell.`,
    periodo: "Period",
    periodoProva: "Test days",
    periodoCalibrazione: "Calibration days",
    periodoAssente: "period in the benchmark manifest",
    giorni: "days",
    su: "of",
    metrica: "Measure",
    valore: "Value",
    intervalloCol: "Interval (bootstrap)",
    intervalloAssente: "interval not available",
    hitRate: "Hit rate (≥ Moderate before the event)",
    hitRateBench: "Hit rate (including day D)",
    hitRateAnticipo: "Hit rate with demonstrated lead",
    anticipate: "Anticipated above the background (≥ 6 h)",
    tassoBase: "Base rate",
    definizione: {
      background_moderate:
        "municipality already ≥ Moderate 10 to 4 days before",
      alert_load:
        "share on alert: what a random alert with the same load would catch",
      season_base_rate: "season days already on alert",
    },
    rapporto: "Hit rate / base rate ratio",
    far: "FAR (false alarms among alerts)",
    farAssente: "not measured by this source",
    carico: "Load (share on alert)",
    caricoAssente:
      "not computed here: it reads the whole history (limen verifications-report)",
    precisione: "Precision",
    prAuc: "PR-AUC",
    anticipoMediano: (n: number) => `Median lead (over ${n} anticipated)`,
    anticipoMedio: "Mean lead",
    anticipoGiorni: (g: string) =>
      `Caught at least ${g} ${g === "1" ? "day" : "days"} ahead`,
    soglia: "Threshold",
    eventi: "Events",
    nonVerificabili: (n: number) =>
      `plus ${n} not verifiable, outside the denominator`,
    aCarico: "At fixed load",
    pubbliche: "At public thresholds",
    sfidanti: "Challengers",
    motore: "Engine",
    differenza: "Difference from the champion",
    gate: "Gate",
    gateNessuno: "no gate",
    nonRegredisce: "no worse than the champion",
    regredisce: "worse than the champion",
    decisione: "Human decision",
    nessunaDecisione: "not decided yet",
    registro: "Experiment register",
    registroLede:
      "The laboratory runs: status, the headline metric, the GO/NO-GO decision with its note (written only by limen lab decide) and the archived report.",
    nessunEsperimento: "No experiment recorded.",
    colId: "No.",
    colNome: "Experiment",
    colPericolo: "Hazard",
    colStato: "Status",
    colMetrica: "Metric",
    colDecisione: "Decision",
    colReport: "Report",
    scarica: "Markdown",
    tutti: "all",
    chiaveMetrica: {
      hit_rate: "hit rate",
      hit_rate_lead_at_fixed_load: "hit rate with lead, at fixed load",
    } as Record<string, string>,
    nelReport: "in the report",
    vediLaboratorio:
      "Queued and running runs, with their attempts, are in the Laboratory.",
    laboratorio: "Open the Laboratory",
  },
);

type Testi = (typeof T)["it"];

function Riga({
  nome,
  valore,
  intervallo: iv,
}: {
  nome: string;
  valore: string;
  intervallo?: string;
}): JSX.Element {
  return (
    <tr>
      <th scope="row">{nome}</th>
      <td>{valore}</td>
      {iv !== undefined && <td>{iv}</td>}
    </tr>
  );
}

function TassoBase({ b, t }: { b: TassoBaseOss; t: Testi }): JSX.Element {
  return (
    <Riga
      nome={`${t.tassoBase} (${t.definizione[b.definition]})`}
      valore={quota(b, t.su)}
      intervallo={t.intervalloAssente}
    />
  );
}

function Tabella({
  titolo,
  children,
}: {
  titolo: string;
  children: ReactNode;
}): JSX.Element {
  const t = useTesti(T);
  return (
    <div className="lab-scorri">
      <table className="shadow-table">
        <caption className="sr-only">{titolo}</caption>
        <thead>
          <tr>
            <th scope="col">{t.metrica}</th>
            <th scope="col">{t.valore}</th>
            <th scope="col">{t.intervalloCol}</th>
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function Live({ l }: { l: LiveOss }): JSX.Element {
  const t = useTesti(T);
  return (
    <section aria-label={t.live}>
      <h4>{t.live}</h4>
      <p className="shadow-muted">
        {t.liveFonte} {t.periodo}: {periodo(l.period, t.giorni)} · {t.eventi}:{" "}
        {l.events} ({t.nonVerificabili(l.unverifiable)})
      </p>
      <Tabella titolo={t.live}>
        <Riga
          nome={t.hitRate}
          valore={quota(l.hit_rate, t.su)}
          intervallo={t.intervalloAssente}
        />
        <TassoBase b={l.base_rate} t={t} />
        <Riga
          nome={t.rapporto}
          valore={rapporto(l.lift)}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.anticipate}
          valore={quota(l.anticipated, t.su)}
          intervallo={t.intervalloAssente}
        />
        <Riga nome={t.far} valore={t.farAssente} intervallo="—" />
        <Riga nome={t.carico} valore={t.caricoAssente} intervallo="—" />
        <Riga
          nome={t.anticipoMediano(l.lead_time.n)}
          valore={
            l.lead_time.value == null
              ? "—"
              : `${Math.round(l.lead_time.value)} h`
          }
          intervallo={t.intervalloAssente}
        />
      </Tabella>
    </section>
  );
}

function Lettura({
  titolo,
  r,
  ivHit,
  ivLead,
}: {
  titolo: string;
  r: LetturaOss;
  ivHit: IntervalloOss | null;
  ivLead?: IntervalloOss | null;
}): JSX.Element {
  const t = useTesti(T);
  const giorni = Object.entries(r.lead_time.days);
  return (
    <>
      <h5>{titolo}</h5>
      <Tabella titolo={titolo}>
        <Riga
          nome={t.hitRateBench}
          valore={quota(r.hit_rate, t.su)}
          intervallo={intervallo(ivHit, t.intervalloAssente)}
        />
        {ivLead !== undefined && (
          <Riga
            nome={t.hitRateAnticipo}
            valore={quota(r.hit_rate_lead, t.su)}
            intervallo={intervallo(ivLead, t.intervalloAssente)}
          />
        )}
        <TassoBase b={r.base_rate} t={t} />
        <Riga
          nome={t.rapporto}
          valore={rapporto(r.lift)}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.carico}
          valore={quota(r.alert_load, t.su)}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.far}
          valore={r.far.value == null ? t.farAssente : pct(r.far.value)}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.precisione}
          valore={pct(r.precision)}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.prAuc}
          valore={r.pr_auc == null ? "—" : r.pr_auc.toFixed(3)}
          intervallo={t.intervalloAssente}
        />
        {giorni.map(([g, n]) => (
          <Riga
            key={g}
            nome={t.anticipoGiorni(g)}
            valore={
              n == null || r.lead_time.denominator == null
                ? "—"
                : `${n} ${t.su} ${r.lead_time.denominator}`
            }
            intervallo={t.intervalloAssente}
          />
        ))}
        <Riga
          nome={t.soglia}
          valore={r.threshold == null ? "—" : r.threshold.toFixed(4)}
          intervallo="—"
        />
      </Tabella>
    </>
  );
}

function Sfidanti({ sfidanti }: { sfidanti: MotoreOss[] }): JSX.Element | null {
  const t = useTesti(T);
  if (sfidanti.length === 0) return null;
  return (
    <>
      <h5>{t.sfidanti}</h5>
      <div className="lab-scorri">
        <table className="shadow-table">
          <caption className="sr-only">{t.sfidanti}</caption>
          <thead>
            <tr>
              <th scope="col">{t.motore}</th>
              <th scope="col">{t.hitRateAnticipo}</th>
              <th scope="col">{t.differenza}</th>
              <th scope="col">{t.gate}</th>
            </tr>
          </thead>
          <tbody>
            {sfidanti.map((m) => (
              <tr key={m.engine}>
                <th scope="row">{m.engine}</th>
                <td>
                  {quota(m.at_fixed_load?.hit_rate_lead, t.su)}{" "}
                  {intervallo(m.interval_hit_rate_lead, t.intervalloAssente)}
                </td>
                <td>
                  {m.difference?.estimate == null
                    ? "—"
                    : pct(m.difference.estimate)}{" "}
                  {intervallo(m.difference, t.intervalloAssente)}
                </td>
                <td>
                  {m.gate?.outcome ?? t.gateNessuno}
                  {m.gate && m.gate.reasons.length > 0 && (
                    <> ({m.gate.reasons.join(", ")})</>
                  )}
                  {m.non_regression != null && (
                    <> · {m.non_regression ? t.nonRegredisce : t.regredisce}</>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Decisione({
  d,
  nota,
}: {
  d: string | null;
  nota: string | null;
}): JSX.Element {
  const t = useTesti(T);
  return (
    <p>
      {t.decisione}: <strong>{d ?? t.nessunaDecisione}</strong>
      {nota && <> — {nota}</>}
    </p>
  );
}

function Benchmark({ b }: { b: BenchmarkOss }): JSX.Element {
  const t = useTesti(T);
  const champion = b.engines.find((m) => m.role === "champion");
  return (
    <section aria-label={t.benchmark}>
      <h4>{t.benchmark}</h4>
      <p className="shadow-muted">
        {t.benchmarkFonte(b.experiment_id, b.name)} {t.periodoProva}:{" "}
        {b.test_period ? periodo(b.test_period, t.giorni) : t.periodoAssente}
        {b.calibration_period && (
          <>
            {" "}
            · {t.periodoCalibrazione}: {periodo(b.calibration_period, t.giorni)}
          </>
        )}
      </p>
      {champion?.at_fixed_load && (
        <Lettura
          titolo={`${champion.engine} · ${t.aCarico}`}
          r={champion.at_fixed_load}
          ivHit={champion.interval_hit_rate}
          ivLead={champion.interval_hit_rate_lead}
        />
      )}
      {champion?.at_public_thresholds && (
        <Lettura
          titolo={`${champion.engine} · ${t.pubbliche}`}
          r={champion.at_public_thresholds}
          ivHit={champion.interval_public_hit_rate}
        />
      )}
      <Sfidanti sfidanti={b.engines.filter((m) => m.role === "challenger")} />
      <Decisione d={b.decision} nota={b.decision_note} />
    </section>
  );
}

function Backtest({ b }: { b: BacktestOss }): JSX.Element {
  const t = useTesti(T);
  return (
    <section aria-label={t.backtest}>
      <h4>{t.backtest}</h4>
      <p className="shadow-muted">
        {t.backtestFonte(b.experiment_id, b.name, b.aoi ?? "—")} {t.periodo}:{" "}
        {periodo(b.period, t.giorni)} · {t.eventi}: {b.events ?? "—"}
      </p>
      <Tabella titolo={t.backtest}>
        <Riga
          nome={t.hitRateBench}
          valore={quota(b.hit_rate, t.su)}
          intervallo={t.intervalloAssente}
        />
        <TassoBase b={b.base_rate} t={t} />
        <Riga
          nome={t.rapporto}
          valore={rapporto(b.lift)}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.far}
          valore={b.far.value == null ? t.farAssente : pct(b.far.value)}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.carico}
          valore={b.alert_load ? quota(b.alert_load, t.su) : "—"}
          intervallo={t.intervalloAssente}
        />
        <Riga
          nome={t.anticipoMedio}
          valore={
            b.lead_time.value == null
              ? "—"
              : `${Math.round(b.lead_time.value)} h`
          }
          intervallo={t.intervalloAssente}
        />
      </Tabella>
      <Decisione d={b.decision} nota={b.decision_note} />
    </section>
  );
}

function Pericolo({ p }: { p: PericoloOss }): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const nome = NOMI_PERICOLO[lingua][p.hazard as HazardType] ?? p.hazard;
  const vuoto = !p.live && !p.benchmark && !p.backtest;
  return (
    <section aria-labelledby={`oss-${p.hazard}`} className="oss-pericolo">
      <h3 id={`oss-${p.hazard}`}>{nome}</h3>
      {vuoto && <p className="shadow-muted">{t.nessunDato}</p>}
      {p.live && <Live l={p.live} />}
      {p.benchmark && <Benchmark b={p.benchmark} />}
      {p.backtest && <Backtest b={p.backtest} />}
      {p.hazard === "flood" && !vuoto && (
        <p className="shadow-muted">
          {copernicusModificato(undefined, lingua)}
        </p>
      )}
    </section>
  );
}

/** Pure: l'URL assoluto del report di un esperimento, sull'API. */
export function urlReport(
  e: EsperimentoOss,
  base: string = config.apiUrl,
): string | null {
  return e.report_url ? `${base.replace(/\/+$/, "")}${e.report_url}` : null;
}

function Registro({
  esperimenti,
}: {
  esperimenti: EsperimentoOss[];
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  return (
    <section aria-labelledby="oss-registro">
      <h3 id="oss-registro">{t.registro}</h3>
      <p className="shadow-muted">
        {t.registroLede} {t.vediLaboratorio}{" "}
        <a href="#/laboratorio">{t.laboratorio}</a>
      </p>
      {config.demo ? <RigaSoloInstallata testo={t.reportDemo} /> : null}
      {esperimenti.length === 0 ? (
        <p className="shadow-muted">{t.nessunEsperimento}</p>
      ) : (
        <div className="lab-scorri">
          <table className="shadow-table">
            <caption className="sr-only">{t.registro}</caption>
            <thead>
              <tr>
                <th scope="col">{t.colId}</th>
                <th scope="col">{t.colNome}</th>
                <th scope="col">{t.colPericolo}</th>
                <th scope="col">{t.colStato}</th>
                <th scope="col">{t.colMetrica}</th>
                <th scope="col">{t.colDecisione}</th>
                <th scope="col">{t.colReport}</th>
              </tr>
            </thead>
            <tbody>
              {esperimenti.map((e) => {
                const url = urlReport(e);
                return (
                  <tr key={e.id}>
                    <td>{e.id}</td>
                    <th scope="row">
                      {e.name}
                      <div className="shadow-muted">
                        <code>limen {e.command}</code>
                        {e.issue != null && (
                          <>
                            {" · "}
                            <a
                              href={`${ISSUE_URL}${e.issue}`}
                              rel="noreferrer"
                              target="_blank"
                            >
                              #{e.issue}
                            </a>
                          </>
                        )}
                        {e.commit && (
                          <>
                            {" · "}
                            <code>{e.commit.slice(0, 7)}</code>
                          </>
                        )}
                      </div>
                    </th>
                    <td>
                      {e.hazard
                        ? (NOMI_PERICOLO[lingua][e.hazard as HazardType] ??
                          e.hazard)
                        : t.tutti}
                    </td>
                    <td>{e.status}</td>
                    <td>
                      {e.metric
                        ? `${t.chiaveMetrica[e.metric.key] ?? e.metric.key}: ${pct(e.metric.value)}`
                        : e.status === "finito"
                          ? t.nelReport
                          : "—"}
                    </td>
                    <td>
                      <strong>{e.decision ?? t.nessunaDecisione}</strong>
                      {e.decision_note && (
                        <div className="shadow-muted">{e.decision_note}</div>
                      )}
                    </td>
                    <td>
                      {url ? (
                        <a href={url} target="_blank" rel="noreferrer">
                          {t.scarica}
                          <span className="sr-only"> #{e.id}</span>
                        </a>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function OsservatorioPage(): JSX.Element {
  const t = useTesti(T);
  const [dati, setDati] = useState<Osservatorio | null>(null);
  const [errore, setErrore] = useState(false);

  useEffect(() => {
    const ctl = new AbortController();
    defaultApiClient
      .getOsservatorio(ctl.signal)
      .then(setDati)
      .catch((err: unknown) => {
        if ((err as Error).name !== "AbortError") setErrore(true);
      });
    return () => ctl.abort();
  }, []);

  return (
    <div className="explainer sci" aria-label={t.pagina}>
      <header>
        <p className="exp-eyebrow">{t.eyebrow}</p>
        <h2>{t.titolo}</h2>
        <p className="exp-lede">{t.lede}</p>
        <p className="shadow-muted">{t.obiettivo}</p>
      </header>
      {errore && <p role="alert">{t.errore}</p>}
      {dati == null && !errore && (
        <p className="shadow-muted" role="status">
          {t.caricamento}
        </p>
      )}
      {dati && (
        <>
          {dati.degraded.length > 0 && (
            <p role="alert">{t.degradato(dati.degraded.join(", "))}</p>
          )}
          <section aria-labelledby="oss-champion">
            <h3 id="oss-champion">{t.champion}</h3>
            <p>{t.championLede(dati.champion.engine, dati.champion.mode)}</p>
            <p className="shadow-muted">{t.promozione}</p>
          </section>
          {dati.hazards.map((p) => (
            <Pericolo key={p.hazard} p={p} />
          ))}
          <Registro esperimenti={dati.experiments} />
        </>
      )}
    </div>
  );
}
