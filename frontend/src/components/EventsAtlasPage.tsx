// «Atlante degli eventi» (#845): il registro delle verifiche intero, non solo
// gli articoli degli eventi previsti. Per ogni evento: pericolo, data, luogo,
// fonti; se Limen l'aveva visto prima e con quanto anticipo; per un mancato,
// la causa deterministica della failure intelligence (#832). Accanto, i
// comuni-giorno con un'allerta e nessun evento noto: candidati, non falsi
// allarmi provati — nel 2026 le sole fonti sono la cronaca e i perimetri EFFIS.
//
// La mappa è un SVG sul contorno d'Italia e non MapLibre: un punto per evento,
// la forma dice l'esito (non solo il colore, che è quello del pericolo), e un
// evento localizzato al comune o a più comuni è un anello tratteggiato, non un
// punto esatto inventato.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { JSX, KeyboardEvent } from "react";

import { defaultApiClient } from "../lib/api-client";
import { AVVISO_DI_PIENA, copernicusModificato } from "../lib/attribuzioni";
import { NOMI_PERICOLO } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import { CONTORNO_ITALIA } from "../lib/italia-contorno";
import { RISK_LABEL_BY_LEVEL } from "../lib/risk-colors";
import type {
  AtlasAlert,
  AtlasDiagnosis,
  AtlasEvent,
  AtlasOutcome,
  EventsAtlasResponse,
  HazardType,
  RiskLevel,
} from "../types";
import { ConceptHint } from "./ConceptHint";
import { tempoFa } from "./SourceHealthPanel";
import { anticipo } from "./VerifichePage";

const ROUTE = "#/atlante";
const PERIODI = [30, 90, 365] as const;
const HAZARDS: readonly HazardType[] = ["landslide", "flood", "wildfire"];
const ESITI: readonly AtlasOutcome[] = ["ahead", "same_time", "missed", "not_verifiable"];

type Filtro = "all" | AtlasOutcome | "alerts";

const T = testi(
  {
    pagina: "Atlante degli eventi",
    occhiello: "Analisi · atlante",
    titolo: "Gli eventi verificati, colti e mancati",
    lede: "Ogni evento del registro delle verifiche, non solo quelli previsti: per ciascuno se Limen l'aveva visto prima, con quanto anticipo, e per i mancati perché, letto dai numeri salvati senza nessun modello linguistico.",
    fontiNota:
      "Le sole fonti di verità del 2026 sono la cronaca dei quotidiani e i perimetri delle aree bruciate EFFIS: un evento che nessuno ha raccontato non è qui, e un'allerta senza evento noto è un candidato falso allarme, non un falso allarme provato.",
    caricamento: "Lettura dell'atlante…",
    errore: "L'atlante non si legge: l'API non risponde.",
    riprova: "Riprova",
    generato: (quando: string) => `Calcolato ${quando}; si rinnova ogni ora.`,
    periodo: "Periodo",
    ultimiGiorni: (n: number) => `ultimi ${n} giorni`,
    pericolo: "Pericolo",
    tutti: "Tutti",
    filtro: "Esito",
    filtri: {
      all: "Tutti gli eventi",
      ahead: "Anticipati",
      same_time: "Contemporanei",
      missed: "Mancati",
      not_verifiable: "Non verificabili",
      alerts: "Allerte senza evento",
    } satisfies Record<Filtro, string>,
    esito: {
      ahead: "Anticipato",
      same_time: "Contemporaneo",
      missed: "Mancato",
      not_verifiable: "Non verificabile",
    } satisfies Record<AtlasOutcome, string>,
    candidato: "Candidato falso allarme",
    conteggiTitolo: "Quanti, su quanti",
    conteggiNota: (dal: string, allerteDal: string) =>
      `Eventi del registro dal ${dal}; allerte senza evento dal ${allerteDal}. Il totale è il denominatore: gli articoli della pagina Verifiche sono solo gli anticipati, e non dicono quanti ne sono sfuggiti.`,
    totale: "Eventi",
    allerte: "Allerte senza evento",
    mappa: "Mappa degli eventi e delle allerte senza evento",
    legenda: "Legenda",
    legendaAnello: "Anello tratteggiato: luogo noto solo al comune o a più comuni",
    senzaPunto: (n: number) => `${n} senza un punto registrato: solo nell'elenco.`,
    elenco: "Elenco",
    vuoto: "Nessun evento con questi filtri.",
    vuotoAllerte: "Nessuna allerta senza evento noto nel periodo. Vale solo per i giorni che Limen ha calcolato.",
    dossier: "Dossier",
    chiudi: "Chiudi il dossier",
    quando: "Quando",
    dove: "Dove",
    fonti: "Fonti",
    nessunaFonte: "—",
    licenza: (l: string) => `licenza ${l}`,
    cronaca: "cronaca",
    ente: "catalogo ufficiale",
    precisioneOra: {
      T1: "all'ora",
      T2: "alla mezza giornata",
      T3: "al giorno",
    } as Record<string, string>,
    precisioneLuogo: {
      P0: "punto esatto",
      P1: "località, entro ~1 km",
      P10: "il comune",
      P100: "più comuni",
    } as Record<string, string>,
    anticipo: "Anticipo sopra il fondo",
    anticipoIntervallo: (a: string, b: string) => `fra ${a} e ${b}: l'ora dell'evento è incerta`,
    nessunAnticipo: "—",
    classePrevista: "Classe prevista massima",
    fondo: "Fondo dei giorni prima",
    causa: "Causa",
    perche: "Perché",
    scarto: (g: string) => `mancava ${g} alla soglia`,
    innesco: (nome: string, v: string, serve: string | null) =>
      serve ? `${nome} ${v}, ne serviva ${serve}` : `${nome} ${v}`,
    predisposizione: (v: string) => `predisposizione ${v}`,
    serviva: (c: string) => `classe che serviva: ${c}`,
    segnali: "Avvertenze",
    livello: "Livello",
    punteggio: "Punteggio",
    comune: "Comune",
    giorno: "Giorno",
    attribuzioni: "Attribuzioni",
    effis: "Aree bruciate: © European Union, European Forest Fire Information System (EFFIS), Copernicus EMS.",
  },
  {
    pagina: "Events atlas",
    occhiello: "Analysis · atlas",
    titolo: "Verified events, caught and missed",
    lede: "Every event in the verification register, not only the forecast ones: for each, whether Limen had seen it beforehand, how early, and for the missed ones why, read from the stored numbers without any language model.",
    fontiNota:
      "The only sources of truth in 2026 are newspaper reports and the EFFIS burnt-area perimeters: an event nobody reported is not here, and an alert with no known event is a false-alarm candidate, not a proven false alarm.",
    caricamento: "Reading the atlas…",
    errore: "The atlas cannot be read: the API is not answering.",
    riprova: "Retry",
    generato: (quando: string) => `Computed ${quando}; refreshed every hour.`,
    periodo: "Period",
    ultimiGiorni: (n: number) => `last ${n} days`,
    pericolo: "Hazard",
    tutti: "All",
    filtro: "Outcome",
    filtri: {
      all: "All events",
      ahead: "Ahead",
      same_time: "At the same time",
      missed: "Missed",
      not_verifiable: "Not verifiable",
      alerts: "Alerts without event",
    },
    esito: {
      ahead: "Ahead",
      same_time: "At the same time",
      missed: "Missed",
      not_verifiable: "Not verifiable",
    },
    candidato: "False-alarm candidate",
    conteggiTitolo: "How many, out of how many",
    conteggiNota: (dal: string, allerteDal: string) =>
      `Register events since ${dal}; alerts without event since ${allerteDal}. The total is the denominator: the articles on the Checks page are only the ones seen ahead, and say nothing about how many were missed.`,
    totale: "Events",
    allerte: "Alerts without event",
    mappa: "Map of the events and of the alerts without event",
    legenda: "Legend",
    legendaAnello: "Dashed ring: place known only to the municipality or to several municipalities",
    senzaPunto: (n: number) => `${n} without a recorded point: in the list only.`,
    elenco: "List",
    vuoto: "No event with these filters.",
    vuotoAllerte: "No alert without a known event in the period. This only covers the days Limen computed.",
    dossier: "Dossier",
    chiudi: "Close the dossier",
    quando: "When",
    dove: "Where",
    fonti: "Sources",
    nessunaFonte: "—",
    licenza: (l: string) => `licence ${l}`,
    cronaca: "press",
    ente: "official catalogue",
    precisioneOra: {
      T1: "to the hour",
      T2: "to the half-day",
      T3: "to the day",
    },
    precisioneLuogo: {
      P0: "exact point",
      P1: "locality, within ~1 km",
      P10: "the municipality",
      P100: "several municipalities",
    },
    anticipo: "Lead time above background",
    anticipoIntervallo: (a: string, b: string) => `between ${a} and ${b}: the event time is uncertain`,
    nessunAnticipo: "—",
    classePrevista: "Highest forecast class",
    fondo: "Background of the days before",
    causa: "Cause",
    perche: "Why",
    scarto: (g: string) => `${g} short of the threshold`,
    innesco: (nome: string, v: string, serve: string | null) =>
      serve ? `${nome} ${v}, ${serve} was needed` : `${nome} ${v}`,
    predisposizione: (v: string) => `predisposition ${v}`,
    serviva: (c: string) => `class needed: ${c}`,
    segnali: "Caveats",
    livello: "Level",
    punteggio: "Score",
    comune: "Municipality",
    giorno: "Day",
    attribuzioni: "Attributions",
    effis: "Burnt areas: © European Union, European Forest Fire Information System (EFFIS), Copernicus EMS.",
  },
);

/** Le cause di `limen.core.failure_intelligence.Cause`. */
const CAUSE = testi<Record<string, string>>(
  {
    history_missing: "storico assente (retention o prima dell'installazione)",
    not_assessed: "pericolo non valutato nei giorni prima",
    no_forecast_run: "nessuna corsa previsionale puntava all'evento",
    unmeasured: "input dinamico assente: non misurato, non «calmo»",
    no_evidence: "nessun breakdown da leggere",
    late_signal: "segnale arrivato tardi (solo sweep o meno di 6 h)",
    background_ceiling: "fondo già al massimo raggiungibile dal terreno",
    static_unmapped: "suscettibilità di ripiego (cella non mappata)",
    low_predisposition: "predisposizione statica troppo bassa",
    trigger_gate: "cancello d'innesco chiuso",
    trigger_below_threshold: "innesco sotto soglia",
    trigger_driven: "spinto dall'innesco",
    predisposition_driven: "spinto dalla predisposizione statica",
    other_component: "spinto da un altro componente (sisma, incendio, idrologia)",
    unknown: "causa ignota (formula non ricostruita)",
    corrected_not_remeasured: "data o comune corretti dopo la verifica: misura non rifatta",
  },
  {
    history_missing: "history missing (retention, or before installation)",
    not_assessed: "hazard not assessed in the days before",
    no_forecast_run: "no forecast run was aimed at the event",
    unmeasured: "dynamic input missing: not measured, not «calm»",
    no_evidence: "no breakdown to read",
    late_signal: "signal came late (sweep only, or under 6 h)",
    background_ceiling: "background already at the highest the terrain allows",
    static_unmapped: "fallback susceptibility (unmapped cell)",
    low_predisposition: "static predisposition too low",
    trigger_gate: "trigger gate closed",
    trigger_below_threshold: "trigger below threshold",
    trigger_driven: "driven by the trigger",
    predisposition_driven: "driven by the static predisposition",
    other_component: "driven by another component (seismic, fire, hydrology)",
    unknown: "unknown cause (formula not rebuilt)",
    corrected_not_remeasured: "date or municipality corrected after the check: not re-measured",
  },
);

const FLAG = testi<Record<string, string>>(
  {
    near_threshold: "vicino alla soglia",
    neighbour_above: "una cella vicina, fuori dai comuni, era sopra: errore di localizzazione?",
    imprecise_place: "luogo impreciso (più comuni)",
    imprecise_time: "ora imprecisa (al giorno)",
    reconstruction_mismatch: "punteggio non ricostruito dalla formula attuale",
    missing_signals: "segnali del giorno mancanti",
    unmapped: "cella non mappata",
    caine_fallback: "soglia di Caine invece della cumulata relativa",
    factors_unreadable: "fattori non leggibili",
    stale_factors: "fattori di qualche ora prima dell'allerta",
  },
  {
    near_threshold: "near the threshold",
    neighbour_above: "a nearby cell, outside the municipalities, was above: a location error?",
    imprecise_place: "imprecise place (several municipalities)",
    imprecise_time: "imprecise time (to the day)",
    reconstruction_mismatch: "score not rebuilt by the current formula",
    missing_signals: "some of the day's signals missing",
    unmapped: "unmapped cell",
    caine_fallback: "Caine threshold instead of the relative cumulative rain",
    factors_unreadable: "factors unreadable",
    stale_factors: "factors from a few hours before the alert",
  },
);

/** L'evento chiesto dall'hash: `#/atlante/<id>`, o nessuno. */
export function eventoDaHash(hash: string): string | null {
  const rotta = hash.split("?")[0] ?? "";
  if (!rotta.startsWith(`${ROUTE}/`)) return null;
  return decodeURIComponent(rotta.slice(ROUTE.length + 1)) || null;
}

// --- proiezione --------------------------------------------------------------

const LON0 = 6.4;
const LAT0 = 47.2;
const SCALA = 60;
const COS = Math.cos((42 * Math.PI) / 180);
const LARGO = Math.round((18.7 - LON0) * COS * SCALA);
const ALTO = Math.round((LAT0 - 35.3) * SCALA);

function proietta(lon: number, lat: number): [number, number] {
  return [(lon - LON0) * COS * SCALA, (LAT0 - lat) * SCALA];
}

const CONTORNO_D = CONTORNO_ITALIA.map(
  (anello) =>
    anello
      .map(([lon, lat], i) => {
        const [x, y] = proietta(lon, lat);
        return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join("") + "Z",
).join("");

/** La forma dell'esito: il colore è del pericolo, la forma dice com'è andata. */
function Forma({ esito, r = 6 }: { esito: AtlasOutcome | "alert"; r?: number }): JSX.Element {
  switch (esito) {
    case "ahead":
      return <circle r={r} className="atl-pieno" />;
    case "same_time":
      return <rect x={-r} y={-r} width={2 * r} height={2 * r} transform="rotate(45)" className="atl-pieno" />;
    case "missed":
      return <path d={`M0,${-r * 1.2}L${r * 1.1},${r * 0.8}L${-r * 1.1},${r * 0.8}Z`} className="atl-pieno" />;
    case "not_verifiable":
      return <rect x={-r} y={-r} width={2 * r} height={2 * r} className="atl-vuoto" />;
    case "alert":
      return (
        <g className="atl-vuoto">
          <circle r={r} />
          <path d={`M${-r * 0.6},0H${r * 0.6}M0,${-r * 0.6}V${r * 0.6}`} />
        </g>
      );
  }
}

function attivaConTasto(e: KeyboardEvent, f: () => void): void {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    f();
  }
}

function num(v: number | null): string {
  return v === null ? "—" : v.toFixed(2);
}

function useClasse(): (c: string | null) => string {
  const { lingua } = useLingua();
  return (c) => (c ? (RISK_LABEL_BY_LEVEL[lingua][c as RiskLevel] ?? c) : "—");
}

export default function EventsAtlasPage(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = useLocale();
  const [giorni, setGiorni] = useState<number>(365);
  const [atlante, setAtlante] = useState<EventsAtlasResponse | null>(null);
  const [errore, setErrore] = useState(false);
  const [tentativo, setTentativo] = useState(0);
  const [pericolo, setPericolo] = useState<HazardType | "all">("all");
  const [filtro, setFiltro] = useState<Filtro>("all");
  const [scelto, setScelto] = useState<string | null>(() => eventoDaHash(window.location.hash));
  const riprova = useCallback(() => setTentativo((n) => n + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    setErrore(false);
    defaultApiClient
      .getEventsAtlas(giorni, ctrl.signal)
      .then(setAtlante)
      .catch(() => {
        if (!ctrl.signal.aborted) setErrore(true);
      });
    return () => ctrl.abort();
  }, [giorni, tentativo]);

  const scegli = useCallback((id: string | null) => {
    setScelto(id);
    // Il deep link senza un salto della pagina: replaceState non scatena hashchange.
    window.history.replaceState(null, "", id ? `${ROUTE}/${encodeURIComponent(id)}` : ROUTE);
  }, []);

  const eventi = useMemo(
    () =>
      (atlante?.events ?? []).filter(
        (e) =>
          (pericolo === "all" || e.hazard === pericolo) &&
          (filtro === "all" || e.outcome === filtro),
      ),
    [atlante, pericolo, filtro],
  );
  const allerte = useMemo(
    () =>
      (atlante?.alerts_without_event ?? []).filter(
        (a) => pericolo === "all" || a.hazard === pericolo,
      ),
    [atlante, pericolo],
  );
  const data = (iso: string): string =>
    new Date(iso).toLocaleString(loc, { dateStyle: "medium", timeStyle: "short" });
  const giorno = (iso: string): string => new Date(iso).toLocaleDateString(loc, { dateStyle: "medium" });

  const eventoScelto = atlante?.events.find((e) => e.id === scelto) ?? null;
  const allertaScelta = atlante?.alerts_without_event.find((a) => a.id === scelto) ?? null;
  const conAllerte = filtro === "alerts";

  return (
    <div className="explainer sci atlante" aria-label={t.pagina}>
      <header>
        <p className="exp-eyebrow">{t.occhiello}</p>
        <h2>
          {t.titolo} <ConceptHint id="eventsAtlas" />
        </h2>
        <p className="exp-lede">{t.lede}</p>
        <p className="installazione-nota">{t.fontiNota}</p>
      </header>

      <div className="atl-controlli">
        <label>
          {t.periodo}{" "}
          <select value={giorni} onChange={(e) => setGiorni(Number(e.target.value))}>
            {PERIODI.map((n) => (
              <option key={n} value={n}>
                {t.ultimiGiorni(n)}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t.pericolo}{" "}
          <select value={pericolo} onChange={(e) => setPericolo(e.target.value as HazardType | "all")}>
            <option value="all">{t.tutti}</option>
            {HAZARDS.map((h) => (
              <option key={h} value={h}>
                {NOMI_PERICOLO[lingua][h]}
              </option>
            ))}
          </select>
        </label>
        <div role="group" aria-label={t.filtro} className="atl-filtri">
          {(["all", ...ESITI, "alerts"] as const).map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={filtro === f}
              className={filtro === f ? "on" : ""}
              onClick={() => setFiltro(f)}
            >
              {t.filtri[f]}
            </button>
          ))}
        </div>
      </div>

      {errore && (
        <p role="alert" className="installazione-errore">
          {t.errore}{" "}
          <button type="button" onClick={riprova}>
            {t.riprova}
          </button>
        </p>
      )}
      {!atlante ? (
        !errore && <p role="status">{t.caricamento}</p>
      ) : (
        <>
          <p className="installazione-nota">
            {t.generato(`${data(atlante.generated_at)} (${tempoFa(atlante.generated_at, loc)})`)}
          </p>
          <Conteggi atlante={atlante} pericolo={pericolo} giorno={giorno} />
          <div className="atl-corpo">
            <Mappa
              eventi={conAllerte ? [] : eventi}
              allerte={conAllerte ? allerte : []}
              scelto={scelto}
              scegli={scegli}
            />
            <section className="atl-elenco" aria-labelledby="atl-elenco-titolo">
              <h3 id="atl-elenco-titolo">{t.elenco}</h3>
              {conAllerte ? (
                <ElencoAllerte allerte={allerte} scelto={scelto} scegli={scegli} giorno={giorno} />
              ) : (
                <ElencoEventi eventi={eventi} scelto={scelto} scegli={scegli} data={data} />
              )}
            </section>
          </div>
          {eventoScelto && <DossierEvento e={eventoScelto} chiudi={() => scegli(null)} data={data} />}
          {allertaScelta && <DossierAllerta a={allertaScelta} chiudi={() => scegli(null)} data={data} />}
          <Attribuzioni />
        </>
      )}
    </div>
  );
}

function Conteggi({
  atlante,
  pericolo,
  giorno,
}: {
  atlante: EventsAtlasResponse;
  pericolo: HazardType | "all";
  giorno: (iso: string) => string;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const righe = atlante.counts.filter((c) => pericolo === "all" || c.hazard === pericolo);
  return (
    <section className="salute" aria-labelledby="atl-conteggi">
      <h3 id="atl-conteggi">{t.conteggiTitolo}</h3>
      <p className="installazione-nota">
        {t.conteggiNota(giorno(atlante.events_from), giorno(atlante.alerts_from))}
      </p>
      <div className="salute-tabella" role="region" tabIndex={0} aria-labelledby="atl-conteggi">
        <table>
          <thead>
            <tr>
              <th scope="col">{t.pericolo}</th>
              <th scope="col">{t.totale}</th>
              {ESITI.map((o) => (
                <th scope="col" key={o}>
                  {t.esito[o]}
                </th>
              ))}
              <th scope="col">{t.allerte}</th>
            </tr>
          </thead>
          <tbody>
            {righe.map((c) => (
              <tr key={c.hazard} data-pericolo={c.hazard}>
                <th scope="row">{NOMI_PERICOLO[lingua][c.hazard]}</th>
                <td>{c.events}</td>
                {ESITI.map((o) => (
                  <td key={o}>
                    {c[o]}
                    {c.events > 0 && ` / ${c.events}`}
                  </td>
                ))}
                <td>{c.alerts_without_event}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Mappa({
  eventi,
  allerte,
  scelto,
  scegli,
}: {
  eventi: AtlasEvent[];
  allerte: AtlasAlert[];
  scelto: string | null;
  scegli: (id: string) => void;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const senzaPunto =
    eventi.filter((e) => e.lon === null || e.lat === null).length +
    allerte.filter((a) => a.lon === null || a.lat === null).length;
  return (
    <section className="atl-mappa" aria-labelledby="atl-mappa-titolo">
      <h3 id="atl-mappa-titolo">{t.mappa}</h3>
      <svg viewBox={`0 0 ${LARGO} ${ALTO}`} role="group" aria-label={t.mappa}>
        <path d={CONTORNO_D} className="atl-italia" aria-hidden />
        {eventi.map((e) => {
          if (e.lon === null || e.lat === null) return null;
          const [x, y] = proietta(e.lon, e.lat);
          const area = e.place_precision === "P10" || e.place_precision === "P100";
          const etichetta = `${NOMI_PERICOLO[lingua][e.hazard]}, ${e.place}: ${t.esito[e.outcome]}`;
          return (
            <g
              key={e.id}
              transform={`translate(${x.toFixed(1)},${y.toFixed(1)})`}
              className={`atl-segno hz-${e.hazard} ${scelto === e.id ? "on" : ""}`}
              role="button"
              tabIndex={0}
              aria-label={etichetta}
              aria-pressed={scelto === e.id}
              onClick={() => scegli(e.id)}
              onKeyDown={(k) => attivaConTasto(k, () => scegli(e.id))}
            >
              <title>{etichetta}</title>
              {area && <circle r={e.place_precision === "P100" ? 18 : 12} className="atl-area" />}
              <Forma esito={e.outcome} />
            </g>
          );
        })}
        {allerte.map((a) => {
          if (a.lon === null || a.lat === null) return null;
          const [x, y] = proietta(a.lon, a.lat);
          const etichetta = `${NOMI_PERICOLO[lingua][a.hazard]}, ${a.municipality ?? a.istat}: ${t.candidato}`;
          return (
            <g
              key={a.id}
              transform={`translate(${x.toFixed(1)},${y.toFixed(1)})`}
              className={`atl-segno hz-${a.hazard} ${scelto === a.id ? "on" : ""}`}
              role="button"
              tabIndex={0}
              aria-label={etichetta}
              aria-pressed={scelto === a.id}
              onClick={() => scegli(a.id)}
              onKeyDown={(k) => attivaConTasto(k, () => scegli(a.id))}
            >
              <title>{etichetta}</title>
              <Forma esito="alert" />
            </g>
          );
        })}
      </svg>
      {senzaPunto > 0 && <p className="installazione-nota">{t.senzaPunto(senzaPunto)}</p>}
      <div className="atl-legenda" aria-label={t.legenda}>
        <ul>
          {ESITI.map((o) => (
            <li key={o}>
              <svg width="18" height="18" viewBox="-9 -9 18 18" aria-hidden>
                <Forma esito={o} />
              </svg>
              {t.esito[o]}
            </li>
          ))}
          <li>
            <svg width="18" height="18" viewBox="-9 -9 18 18" aria-hidden>
              <Forma esito="alert" />
            </svg>
            {t.candidato}
          </li>
          {HAZARDS.map((h) => (
            <li key={h} className={`hz-${h}`}>
              <svg width="18" height="18" viewBox="-9 -9 18 18" aria-hidden className="atl-segno">
                <circle r={6} className="atl-pieno" />
              </svg>
              {NOMI_PERICOLO[lingua][h]}
            </li>
          ))}
        </ul>
        <p className="installazione-nota">{t.legendaAnello}</p>
      </div>
    </section>
  );
}

function ElencoEventi({
  eventi,
  scelto,
  scegli,
  data,
}: {
  eventi: AtlasEvent[];
  scelto: string | null;
  scegli: (id: string) => void;
  data: (iso: string) => string;
}): JSX.Element {
  const t = useTesti(T);
  const cause = useTesti(CAUSE);
  const { lingua } = useLingua();
  if (eventi.length === 0) return <p className="exp-note">{t.vuoto}</p>;
  return (
    <ul className="atl-righe">
      {eventi.map((e) => (
        <li key={e.id}>
          <button
            type="button"
            className={`atl-riga hz-${e.hazard} ${scelto === e.id ? "on" : ""}`}
            aria-pressed={scelto === e.id}
            onClick={() => scegli(e.id)}
          >
            <svg width="16" height="16" viewBox="-9 -9 18 18" aria-hidden className="atl-segno">
              <Forma esito={e.outcome} />
            </svg>
            <span className="atl-riga-testo">
              <strong>{e.place}</strong> · {NOMI_PERICOLO[lingua][e.hazard]} ·{" "}
              <time dateTime={e.event_at}>{data(e.event_at)}</time>
              <span className="atl-esito"> · {t.esito[e.outcome]}</span>
              {e.lead && <span> · {testoAnticipo(e, lingua)}</span>}
              {e.outcome === "missed" && (
                <span className="installazione-nota"> · {cause[e.diagnosis.cause] ?? e.diagnosis.cause}</span>
              )}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function ElencoAllerte({
  allerte,
  scelto,
  scegli,
  giorno,
}: {
  allerte: AtlasAlert[];
  scelto: string | null;
  scegli: (id: string) => void;
  giorno: (iso: string) => string;
}): JSX.Element {
  const t = useTesti(T);
  const cause = useTesti(CAUSE);
  const { lingua } = useLingua();
  const classe = useClasse();
  if (allerte.length === 0) return <p className="exp-note">{t.vuotoAllerte}</p>;
  return (
    <ul className="atl-righe">
      {allerte.map((a) => (
        <li key={a.id}>
          <button
            type="button"
            className={`atl-riga hz-${a.hazard} ${scelto === a.id ? "on" : ""}`}
            aria-pressed={scelto === a.id}
            onClick={() => scegli(a.id)}
          >
            <svg width="16" height="16" viewBox="-9 -9 18 18" aria-hidden className="atl-segno">
              <Forma esito="alert" />
            </svg>
            <span className="atl-riga-testo">
              <strong>{a.municipality ?? a.istat}</strong> · {NOMI_PERICOLO[lingua][a.hazard]} ·{" "}
              <time dateTime={a.day}>{giorno(a.day)}</time> · {classe(a.level)}
              <span className="atl-esito"> · {t.candidato}</span>
              <span className="installazione-nota"> · {cause[a.diagnosis.cause] ?? a.diagnosis.cause}</span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function testoAnticipo(e: AtlasEvent, lingua: "it" | "en"): string {
  const l = e.lead;
  if (!l) return T[lingua].nessunAnticipo;
  if (l.min_hours === l.max_hours) return anticipo(l.hours, lingua);
  return T[lingua].anticipoIntervallo(anticipo(l.min_hours, lingua), anticipo(l.max_hours, lingua));
}

function Perche({ d }: { d: AtlasDiagnosis }): JSX.Element {
  const t = useTesti(T);
  const cause = useTesti(CAUSE);
  const flag = useTesti(FLAG);
  const classe = useClasse();
  const parti: string[] = [];
  if (d.target && d.kind === "missed") parti.push(t.serviva(classe(d.target)));
  if (d.gap !== null && d.gap > 0) parti.push(t.scarto(num(d.gap)));
  if (d.trigger_name && d.trigger !== null) {
    parti.push(t.innesco(d.trigger_name, num(d.trigger), d.trigger_needed === null ? null : num(d.trigger_needed)));
  }
  if (d.predisposition !== null) parti.push(t.predisposizione(num(d.predisposition)));
  return (
    <>
      <dt>{t.causa}</dt>
      <dd data-causa={d.cause}>
        <strong>{cause[d.cause] ?? d.cause}</strong>
        {parti.length > 0 && <div className="installazione-nota">{parti.join("; ")}</div>}
      </dd>
      {d.flags.length > 0 && (
        <>
          <dt>{t.segnali}</dt>
          <dd>
            <ul>
              {d.flags.map((f) => (
                <li key={f}>{flag[f] ?? f}</li>
              ))}
            </ul>
          </dd>
        </>
      )}
    </>
  );
}

function DossierEvento({
  e,
  chiudi,
  data,
}: {
  e: AtlasEvent;
  chiudi: () => void;
  data: (iso: string) => string;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const classe = useClasse();
  const ora = e.time_precision ? t.precisioneOra[e.time_precision] : null;
  const luogo = e.place_precision ? t.precisioneLuogo[e.place_precision] : null;
  return (
    <section className={`salute atl-dossier hz-${e.hazard}`} aria-labelledby="atl-dossier-titolo">
      <div className="atl-dossier-testa">
        <h3 id="atl-dossier-titolo">
          {t.dossier}: {e.place} · {NOMI_PERICOLO[lingua][e.hazard]}
        </h3>
        <button type="button" onClick={chiudi} aria-label={t.chiudi}>
          ✕
        </button>
      </div>
      <dl>
        <dt>{t.filtro}</dt>
        <dd>
          <strong>{t.esito[e.outcome]}</strong>
        </dd>
        <dt>{t.quando}</dt>
        <dd>
          <time dateTime={e.event_at}>{data(e.event_at)}</time>
          {ora && ` (${ora})`}
        </dd>
        <dt>{t.dove}</dt>
        <dd>
          {e.place}
          {e.region && `, ${e.region}`}
          {luogo && ` (${luogo})`}
        </dd>
        <dt>{t.anticipo}</dt>
        <dd>{testoAnticipo(e, lingua)}</dd>
        <dt>{t.classePrevista}</dt>
        <dd>{classe(e.forecast_max)}</dd>
        <dt>{t.fondo}</dt>
        <dd>{classe(e.background)}</dd>
        <Perche d={e.diagnosis} />
        <dt>{t.fonti}</dt>
        <dd>
          {e.sources.length === 0 ? (
            t.nessunaFonte
          ) : (
            <ul>
              {e.sources.map((s, i) => (
                <li key={`${s.label}-${i}`}>
                  {s.url ? (
                    <a href={s.url} target="_blank" rel="noopener noreferrer">
                      {s.label}
                    </a>
                  ) : (
                    s.label
                  )}
                  {s.title && `: ${s.title}`} ({s.kind === "press" ? t.cronaca : s.kind === "authority" ? t.ente : "—"}
                  {s.licence && `, ${t.licenza(s.licence)}`})
                </li>
              ))}
            </ul>
          )}
        </dd>
      </dl>
    </section>
  );
}

function DossierAllerta({
  a,
  chiudi,
  data,
}: {
  a: AtlasAlert;
  chiudi: () => void;
  data: (iso: string) => string;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const classe = useClasse();
  return (
    <section className={`salute atl-dossier hz-${a.hazard}`} aria-labelledby="atl-dossier-titolo">
      <div className="atl-dossier-testa">
        <h3 id="atl-dossier-titolo">
          {t.dossier}: {a.municipality ?? a.istat} · {NOMI_PERICOLO[lingua][a.hazard]}
        </h3>
        <button type="button" onClick={chiudi} aria-label={t.chiudi}>
          ✕
        </button>
      </div>
      <p className="installazione-nota">{t.fontiNota}</p>
      <dl>
        <dt>{t.filtro}</dt>
        <dd>
          <strong>{t.candidato}</strong>
        </dd>
        <dt>{t.quando}</dt>
        <dd>
          <time dateTime={a.dispatched_at}>{data(a.dispatched_at)}</time>
        </dd>
        <dt>{t.livello}</dt>
        <dd>
          {classe(a.level)} · {t.punteggio} {num(a.score)}
        </dd>
        <Perche d={a.diagnosis} />
      </dl>
    </section>
  );
}

function Attribuzioni(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const anno = new Date().getFullYear();
  return (
    <section className="salute" aria-labelledby="atl-attribuzioni">
      <h3 id="atl-attribuzioni">{t.attribuzioni}</h3>
      <p className="installazione-nota">
        {copernicusModificato(anno, lingua)}. {AVVISO_DI_PIENA[lingua]}
      </p>
      <p className="installazione-nota">{t.effis}</p>
    </section>
  );
}
