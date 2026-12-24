// Il workspace territoriale (#847): più comuni affiancati, per un tecnico
// comunale o un ricercatore, e il dossier stampabile di ciascuno.
//
// Niente account (epica #69): i comuni fissati stanno nel localStorage e nel
// link (`#/workspace?comuni=…`), che è come si condividono. Tutto in sola
// lettura dagli endpoint che esistono già — il comune, le corse previsionali
// archiviate (#843), l'atlante degli eventi (#845), la legenda per la versione
// del modello — e gli export si costruiscono nel browser.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { config } from "../lib/env";
import { NOMI_PERICOLO } from "../lib/hazard";
import { locale, testi, useLingua, useTesti } from "../lib/i18n";
import { RISK_COLOR_BY_LEVEL, RISK_LABEL_BY_LEVEL } from "../lib/risk-colors";
import {
  EVENTS_DAYS,
  HAZARDS,
  MAX_PINS,
  WORKSPACE_ROUTE,
  alertsFor,
  boundaryPath,
  buildCsv,
  buildGeoJson,
  buildProvenance,
  dossierHash,
  dossierPdfUrl,
  download,
  eventsFor,
  exportFileName,
  hazardSummaries,
  loadPins,
  pinComune,
  savePins,
  shareHash,
  viewFromHash,
  type Boundary,
  type ExportEntry,
  type HazardSummary,
  type Provenance,
} from "../lib/workspace";
import type {
  AtlasOutcome,
  ComuneDetailResponse,
  ComuneGeometry,
  ComuneRisk,
  ComuneSituationLinks,
  ComuniBoundaries,
  EventsAtlasResponse,
  ForecastRunsResponse,
  HazardType,
  RiskLevel,
} from "../types";
import { ApiClientError } from "../lib/api-client";
import CoperturaDati from "./CoperturaDati";
import { tempoFa } from "./SourceHealthPanel";
import { RigaSoloInstallata } from "./SoloInstallata";

const T = testi(
  {
    pdfDemo: "I PDF non sono nella demo.",
    odDemo: "Il collegamento a OpenDecision non è nella demo.",
    pagina: "Workspace territoriale",
    occhiello: "Analisi · workspace",
    titolo: "I tuoi comuni, affiancati",
    lede: "Fissa i comuni che segui: per ognuno la classe di adesso per pericolo, il picco previsto nelle 72 ore, gli eventi verificati recenti e cosa non è misurato. Esporta l'insieme in CSV o GeoJSON, con la provenienza, o apri il dossier stampabile di un comune.",
    privacy:
      "Il workspace resta nel tuo browser e nel link che condividi: nessun account, nessun dato inviato a Limen oltre ai codici ISTAT che chiedi.",
    cerca: "Aggiungi un comune",
    cercaAiuto: "Nome o codice ISTAT a sei cifre",
    cercaBottone: "Cerca",
    cercando: "Ricerca…",
    nessunRisultato: "Nessun comune trovato.",
    erroreRicerca: "La ricerca non risponde.",
    fissa: (n: string) => `Fissa ${n}`,
    giaFissato: "già fissato",
    pieno: (n: number) => `Hai già ${n} comuni: è il massimo per un workspace.`,
    vuoto: "Nessun comune fissato. Cercane uno qui sopra, o aprilo dalla lista dei comuni sulla mappa.",
    condiviso: "Stai guardando un workspace condiviso con un link.",
    tieni: "Tienilo come mio workspace",
    link: "Link da condividere",
    copia: "Copia il link",
    copiato: "Link copiato.",
    rimuovi: (n: string) => `Togli ${n}`,
    dossier: "Dossier",
    apriDossier: (n: string) => `Apri il dossier di ${n}`,
    caricamento: "Lettura…",
    errore: "Il comune non si legge: l'API non risponde.",
    nonTrovato: (c: string) => `Nessun comune con codice ${c}.`,
    riprova: "Riprova",
    pericolo: "Pericolo",
    adesso: "Adesso",
    picco: "Picco previsto 72 h",
    nonMisurato: "non misurato",
    sottoModerato: "sotto Moderato",
    alle: (q: string) => `il ${q}`,
    aggiornato: (q: string) => `Celle calcolate ${q}`,
    senzaCelle: "Nessuna cella calcolata.",
    qualita: "Qualità del dato",
    tuttoMisurato: "Tutti i pericoli misurati.",
    nonMisurati: (l: string) =>
      `Non misurato: ${l}. Il segnale dinamico non è arrivato: non vuol dire nessun pericolo.`,
    eventi: (g: number) => `Eventi verificati, ultimi ${g} giorni`,
    nessunEvento: "Nessun evento verificato nel registro.",
    atlanteGiu: "L'atlante degli eventi non risponde: gli eventi non sono mostrati.",
    allerte: "Allerte senza evento noto (candidati falsi allarmi)",
    esporta: "Esporta",
    esportaCsv: "Scarica CSV",
    esportaGeojson: "Scarica GeoJSON",
    esclusi: (n: number) => `${n} comuni non letti restano fuori dall'export.`,
    provenienzaParziale:
      "La versione del modello non si legge: l'export la scrive «unknown».",
    esito: {
      ahead: "anticipato",
      same_time: "contemporaneo",
      missed: "mancato",
      not_verifiable: "non verificabile",
    } satisfies Record<AtlasOutcome, string>,
    attribuzioni: "Fonti, licenze e attribuzioni",
    tutteLeFonti: "Tutte le fonti in #/fonti",
    modello: "Versioni del modello",
    sconosciuta: "non letta",
    avvertenza: "Avvertenza",
    // dossier
    torna: "Torna al workspace",
    stampa: "Stampa o salva in PDF",
    scaricaPdf: "Scarica PDF",
    scaricaPdfInsieme: "Scarica il dossier PDF dei comuni",
    pdfNota: "Il PDF lo genera il server, con classi, scadenze e copertura dei dati; la stampa del browser resta per questa pagina.",
    dossierDi: (n: string) => `Dossier · ${n}`,
    generato: (q: string) => `Generato ${q}`,
    situazione: "Situazione",
    corse: "Ultima corsa previsionale archiviata",
    corsaDel: (q: string) => `corsa delle ${q}`,
    statoCorsa: {
      rows: "riuscita",
      empty: "riuscita, nulla da Moderato in su in Italia",
      failed: "fallita",
      missing: "nessuna traccia",
    } as Record<string, string>,
    nessunaCorsa: "Nessuna corsa archiviata.",
    corseGiu: "Le corse previsionali non si leggono.",
    scadenza: (h: number) => `+${h} h`,
    nonArchiviata: "sotto Moderato o non archiviata",
    area: "Area",
    regione: "Regione monitorata",
    coordinate: "Centroide",
    limiti: "Limiti",
    limitiTesto:
      "Le classi descrivono il pericolo, non l'esposizione né i danni. Il picco previsto viene solo dalle celle da Moderato in su; un pericolo non misurato non è un pericolo assente.",
    allaMappa: "Vedi sulla mappa",
    confineDi: (n: string) => `Confine di ${n}`,
    confineNota: (m: number) => `Confine ISTAT semplificato a ${m} m.`,
    collegamenti: "Collegamenti",
    apriLab: "Apri nel laboratorio",
    apriOpenDecision: "Apri in OpenDecision",
  },
  {
    pdfDemo: "PDF files are not part of the demo.",
    odDemo: "The OpenDecision link is not part of the demo.",
    pagina: "Territorial workspace",
    occhiello: "Analysis · workspace",
    titolo: "Your municipalities, side by side",
    lede: "Pin the municipalities you follow: for each, the current class per hazard, the 72 h forecast peak, recent verified events and what is not measured. Export the set as CSV or GeoJSON, with provenance, or open a municipality's printable dossier.",
    privacy:
      "The workspace stays in your browser and in the link you share: no account, nothing sent to Limen beyond the ISTAT codes you ask for.",
    cerca: "Add a municipality",
    cercaAiuto: "Name or six-digit ISTAT code",
    cercaBottone: "Search",
    cercando: "Searching…",
    nessunRisultato: "No municipality found.",
    erroreRicerca: "Search is not answering.",
    fissa: (n: string) => `Pin ${n}`,
    giaFissato: "already pinned",
    pieno: (n: number) => `You already have ${n} municipalities: that is the maximum for a workspace.`,
    vuoto: "No municipality pinned. Search one above, or open it from the municipality list on the map.",
    condiviso: "You are looking at a workspace shared through a link.",
    tieni: "Keep it as my workspace",
    link: "Link to share",
    copia: "Copy the link",
    copiato: "Link copied.",
    rimuovi: (n: string) => `Unpin ${n}`,
    dossier: "Dossier",
    apriDossier: (n: string) => `Open the dossier of ${n}`,
    caricamento: "Loading…",
    errore: "The municipality cannot be read: the API is not answering.",
    nonTrovato: (c: string) => `No municipality with code ${c}.`,
    riprova: "Retry",
    pericolo: "Hazard",
    adesso: "Now",
    picco: "72 h forecast peak",
    nonMisurato: "not measured",
    sottoModerato: "below Moderate",
    alle: (q: string) => `on ${q}`,
    aggiornato: (q: string) => `Cells computed ${q}`,
    senzaCelle: "No cell computed.",
    qualita: "Data quality",
    tuttoMisurato: "Every hazard measured.",
    nonMisurati: (l: string) =>
      `Not measured: ${l}. The dynamic signal did not arrive: this does not mean no hazard.`,
    eventi: (g: number) => `Verified events, last ${g} days`,
    nessunEvento: "No verified event in the register.",
    atlanteGiu: "The events atlas is not answering: events are not shown.",
    allerte: "Alerts with no known event (false-alarm candidates)",
    esporta: "Export",
    esportaCsv: "Download CSV",
    esportaGeojson: "Download GeoJSON",
    esclusi: (n: number) => `${n} municipalities not loaded are left out of the export.`,
    provenienzaParziale: "The model version cannot be read: the export writes it as «unknown».",
    esito: {
      ahead: "ahead",
      same_time: "same time",
      missed: "missed",
      not_verifiable: "not verifiable",
    },
    attribuzioni: "Sources, licences and attributions",
    tutteLeFonti: "Every source in #/fonti",
    modello: "Model versions",
    sconosciuta: "not read",
    avvertenza: "Disclaimer",
    torna: "Back to the workspace",
    stampa: "Print or save as PDF",
    scaricaPdf: "Download PDF",
    scaricaPdfInsieme: "Download the municipalities' PDF dossier",
    pdfNota: "The server generates the PDF, with classes, forecast steps and data coverage; the browser print stays for this page.",
    dossierDi: (n: string) => `Dossier · ${n}`,
    generato: (q: string) => `Generated ${q}`,
    situazione: "Situation",
    corse: "Latest stored forecast run",
    corsaDel: (q: string) => `run of ${q}`,
    statoCorsa: {
      rows: "succeeded",
      empty: "succeeded, nothing from Moderate up in Italy",
      failed: "failed",
      missing: "no trace",
    },
    nessunaCorsa: "No stored run.",
    corseGiu: "Forecast runs cannot be read.",
    scadenza: (h: number) => `+${h} h`,
    nonArchiviata: "below Moderate or not stored",
    area: "Area",
    regione: "Monitored region",
    coordinate: "Centroid",
    limiti: "Limits",
    limitiTesto:
      "The classes describe the hazard, not exposure or damage. The forecast peak comes only from cells from Moderate up; a hazard not measured is not an absent hazard.",
    allaMappa: "See on the map",
    confineDi: (n: string) => `Boundary of ${n}`,
    confineNota: (m: number) => `ISTAT boundary simplified to ${m} m.`,
    collegamenti: "Links",
    apriLab: "Open in the lab",
    apriOpenDecision: "Open in OpenDecision",
  },
);

type Testi = (typeof T)["it"];

type Lettura<V> =
  | { stato: "loading" }
  | { stato: "ok"; dato: V }
  | { stato: "missing" }
  | { stato: "error" };

/** La classe come etichetta scritta, con il colore accanto e mai da solo. */
function Classe({ level }: { level: RiskLevel }): JSX.Element {
  const { lingua } = useLingua();
  return (
    <span className="ws-classe" data-level={level}>
      <span className="ws-campione" style={{ background: RISK_COLOR_BY_LEVEL[level] }} aria-hidden />
      {RISK_LABEL_BY_LEVEL[lingua][level]}
    </span>
  );
}

function NonMisurato({ t }: { t: Testi }): JSX.Element {
  return <span className="ws-classe ws-ignoto">{t.nonMisurato}</span>;
}

function quando(iso: string, loc: string): string {
  return new Date(iso).toLocaleString(loc, { dateStyle: "medium", timeStyle: "short" });
}

function useHashView() {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const f = () => setHash(window.location.hash);
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  return useMemo(() => viewFromHash(hash), [hash]);
}

/** Versioni del modello e motore: la provenienza degli export. Un errore
 *  lascia `unknown`, non blocca l'export. */
function useProvenance(): { provenance: Provenance; partial: boolean } {
  const { lingua } = useLingua();
  const [versions, setVersions] = useState<Partial<Record<HazardType, string>>>({});
  const [engine, setEngine] = useState<{ engine: string | null; meteo: string | null }>({
    engine: null,
    meteo: null,
  });
  const [partial, setPartial] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    void Promise.allSettled(
      HAZARDS.map((h) => defaultApiClient.getLegend(ctrl.signal, h)),
    ).then((res) => {
      if (ctrl.signal.aborted) return;
      const v: Partial<Record<HazardType, string>> = {};
      res.forEach((r, i) => {
        const h = HAZARDS[i];
        if (h && r.status === "fulfilled") v[h] = r.value.model_version;
      });
      setVersions(v);
      setPartial(res.some((r) => r.status === "rejected"));
    });
    defaultApiClient
      .getProvenienza(ctrl.signal)
      .then((p) => setEngine({ engine: p.motore, meteo: p.meteo_modello }))
      .catch(() => {});
    return () => ctrl.abort();
  }, []);
  // La data di generazione è quella del clic: si ricalcola in `esporta`.
  const provenance = useMemo(
    () =>
      buildProvenance({
        lingua,
        now: new Date(),
        modelVersions: versions,
        engine: engine.engine,
        weatherModel: engine.meteo,
      }),
    [lingua, versions, engine],
  );
  return { provenance, partial };
}

function useAtlas(): Lettura<EventsAtlasResponse> {
  const [atlas, setAtlas] = useState<Lettura<EventsAtlasResponse>>({ stato: "loading" });
  useEffect(() => {
    const ctrl = new AbortController();
    defaultApiClient
      .getEventsAtlas(EVENTS_DAYS, ctrl.signal)
      .then((dato) => setAtlas({ stato: "ok", dato }))
      .catch(() => {
        if (!ctrl.signal.aborted) setAtlas({ stato: "error" });
      });
    return () => ctrl.abort();
  }, []);
  return atlas;
}

function useComune(istat: string, tentativo: number): Lettura<ComuneDetailResponse> {
  const [l, setL] = useState<Lettura<ComuneDetailResponse>>({ stato: "loading" });
  useEffect(() => {
    const ctrl = new AbortController();
    setL({ stato: "loading" });
    defaultApiClient
      .getComune(istat, ctrl.signal)
      .then((dato) => setL({ stato: "ok", dato }))
      .catch((e: unknown) => {
        if (ctrl.signal.aborted) return;
        setL(e instanceof ApiClientError && e.status === 404 ? { stato: "missing" } : { stato: "error" });
      });
    return () => ctrl.abort();
  }, [istat, tentativo]);
  return l;
}

/** I confini dei comuni dati, in una richiesta: se non rispondono le schede
 *  restano senza sagoma e l'export ripiega sul centroide. */
function useBoundaries(codes: readonly string[]): Lettura<ComuniBoundaries> {
  const chiave = codes.join(",");
  const [l, setL] = useState<Lettura<ComuniBoundaries>>({ stato: "loading" });
  useEffect(() => {
    if (!chiave) return;
    const ctrl = new AbortController();
    setL({ stato: "loading" });
    defaultApiClient
      .getComuniBoundaries(chiave.split(","), ctrl.signal)
      .then((dato) => setL({ stato: "ok", dato }))
      .catch(() => {
        if (!ctrl.signal.aborted) setL({ stato: "error" });
      });
    return () => ctrl.abort();
  }, [chiave]);
  return l;
}

function confineDi(l: Lettura<ComuniBoundaries>, istat: string): ComuneGeometry | null {
  if (l.stato !== "ok") return null;
  return l.dato.features.find((f) => f.properties.istat_code === istat) ?? null;
}

function boundaryOf(
  l: Lettura<ComuniBoundaries>,
  istat: string,
): { geometry: Boundary; tolerance_m: number } | undefined {
  const f = confineDi(l, istat);
  return f && l.stato === "ok" ? { geometry: f.geometry, tolerance_m: l.dato.tolerance_m } : undefined;
}

/** Il collegamento a OpenDecision esiste solo se l'istanza lo configura. */
function useOpenDecisionUrl(istat: string): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    setUrl(null);
    if (config.demo) return;
    defaultApiClient
      .getComuneSituation(istat, ctrl.signal)
      .then((s: ComuneSituationLinks) => setUrl(s.opendecision_url ?? null))
      .catch(() => {});
    return () => ctrl.abort();
  }, [istat]);
  return url;
}

/** La sagoma del comune: il confine vero, non il centroide. */
function Confine({
  geometry,
  nome,
  size,
  t,
}: {
  geometry: Boundary;
  nome: string;
  size: number;
  t: Testi;
}): JSX.Element {
  const { d, width, height } = boundaryPath(geometry, size);
  return (
    <svg
      className="ws-confine"
      role="img"
      aria-label={t.confineDi(nome)}
      viewBox={`-2 -2 ${width + 4} ${height + 4}`}
      width={width + 4}
      height={height + 4}
    >
      <path d={d} fillRule="evenodd" />
    </svg>
  );
}

function esporta(
  formato: "csv" | "geojson",
  entries: readonly ExportEntry[],
  base: Provenance,
): void {
  const now = new Date();
  const p = { ...base, generated_at: now.toISOString() };
  if (formato === "csv") {
    download(exportFileName("csv", now), "text/csv;charset=utf-8", buildCsv(entries, p));
  } else {
    download(
      exportFileName("geojson", now),
      "application/geo+json",
      JSON.stringify(buildGeoJson(entries, p), null, 2),
    );
  }
}

// --- elenco --------------------------------------------------------------

function Ricerca({
  pins,
  onPin,
  t,
}: {
  pins: readonly string[];
  onPin: (istat: string) => void;
  t: Testi;
}): JSX.Element {
  const [q, setQ] = useState("");
  const [esito, setEsito] = useState<Lettura<ComuneRisk[]> | null>(null);
  const pieno = pins.length >= MAX_PINS;
  const cerca = (e: FormEvent) => {
    e.preventDefault();
    const termine = q.trim();
    if (!termine) return;
    setEsito({ stato: "loading" });
    defaultApiClient
      .getTopComuni(undefined, 8, undefined, termine)
      .then((r) => setEsito({ stato: "ok", dato: r.comuni }))
      .catch(() => setEsito({ stato: "error" }));
  };
  return (
    <section className="ws-ricerca" aria-labelledby="ws-cerca-titolo">
      <h3 id="ws-cerca-titolo">{t.cerca}</h3>
      {pieno ? (
        <p className="installazione-nota">{t.pieno(MAX_PINS)}</p>
      ) : (
        <form onSubmit={cerca} role="search">
          <label>
            <span className="sr-only">{t.cerca}</span>
            <input
              type="search"
              value={q}
              placeholder={t.cercaAiuto}
              aria-label={t.cercaAiuto}
              maxLength={64}
              onChange={(e) => setQ(e.currentTarget.value)}
            />
          </label>{" "}
          <button type="submit">{t.cercaBottone}</button>
        </form>
      )}
      <div aria-live="polite">
        {esito?.stato === "loading" && <p role="status">{t.cercando}</p>}
        {esito?.stato === "error" && <p className="installazione-errore">{t.erroreRicerca}</p>}
        {esito?.stato === "ok" &&
          (esito.dato.length === 0 ? (
            <p>{t.nessunRisultato}</p>
          ) : (
            <ul className="ws-risultati">
              {esito.dato.map((c) => (
                <li key={c.istat_code}>
                  <button
                    type="button"
                    disabled={pieno || pins.includes(c.istat_code)}
                    onClick={() => onPin(c.istat_code)}
                  >
                    {t.fissa(`${c.name} (${c.istat_code})`)}
                  </button>
                  {pins.includes(c.istat_code) && <span> — {t.giaFissato}</span>}
                </li>
              ))}
            </ul>
          ))}
      </div>
    </section>
  );
}

function TabellaPericoli({ righe, t }: { righe: HazardSummary[]; t: Testi }): JSX.Element {
  const { lingua } = useLingua();
  const loc = locale(lingua);
  return (
    <table className="ws-tabella">
      <thead>
        <tr>
          <th scope="col">{t.pericolo}</th>
          <th scope="col">{t.adesso}</th>
          <th scope="col">{t.picco}</th>
        </tr>
      </thead>
      <tbody>
        {righe.map((h) => (
          <tr key={h.hazard} data-hazard={h.hazard}>
            <th scope="row">{NOMI_PERICOLO[lingua][h.hazard]}</th>
            <td>
              {h.class === null ? (
                <NonMisurato t={t} />
              ) : (
                <>
                  <Classe level={h.class} /> <span className="ws-num">{h.score?.toFixed(2)}</span>
                </>
              )}
            </td>
            <td>
              {h.forecastClass === null ? (
                <span className="ws-muto">{t.sottoModerato}</span>
              ) : (
                <>
                  <Classe level={h.forecastClass} />{" "}
                  {h.forecastTargetAt && (
                    <span className="ws-muto">{t.alle(quando(h.forecastTargetAt, loc))}</span>
                  )}
                </>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Qualita({ righe, t }: { righe: HazardSummary[]; t: Testi }): JSX.Element {
  const { lingua } = useLingua();
  const mancanti = righe.filter((h) => !h.measured).map((h) => NOMI_PERICOLO[lingua][h.hazard]);
  return (
    <p className={mancanti.length ? "ws-qualita ws-avviso" : "ws-qualita"}>
      <strong>{t.qualita}:</strong>{" "}
      {mancanti.length ? t.nonMisurati(mancanti.join(", ")) : t.tuttoMisurato}
    </p>
  );
}

function ultimoCalcolo(d: ComuneDetailResponse): string | null {
  let max: string | null = null;
  for (const c of d.cells) if (max === null || c.computed_at > max) max = c.computed_at;
  return max;
}

function Eventi({
  istat,
  atlas,
  t,
  conAllerte = false,
}: {
  istat: string;
  atlas: Lettura<EventsAtlasResponse>;
  t: Testi;
  conAllerte?: boolean;
}): JSX.Element {
  const { lingua } = useLingua();
  const loc = locale(lingua);
  if (atlas.stato === "loading") return <p role="status">{t.caricamento}</p>;
  if (atlas.stato !== "ok") return <p className="ws-avviso">{t.atlanteGiu}</p>;
  const eventi = eventsFor(istat, atlas.dato.events);
  const allerte = conAllerte ? alertsFor(istat, atlas.dato.alerts_without_event) : [];
  return (
    <>
      {eventi.length === 0 ? (
        <p className="ws-muto">{t.nessunEvento}</p>
      ) : (
        <ul className="ws-eventi">
          {eventi.map((e) => (
            <li key={e.id}>
              <a href={`#/atlante/${encodeURIComponent(e.id)}`}>
                {new Date(e.event_at).toLocaleDateString(loc, { dateStyle: "medium" })} ·{" "}
                {NOMI_PERICOLO[lingua][e.hazard]} · {e.place}
              </a>{" "}
              — {t.esito[e.outcome]}
            </li>
          ))}
        </ul>
      )}
      {allerte.length > 0 && (
        <>
          <h4>{t.allerte}</h4>
          <ul className="ws-eventi">
            {allerte.map((a) => (
              <li key={a.id}>
                {new Date(a.day).toLocaleDateString(loc, { dateStyle: "medium" })} ·{" "}
                {NOMI_PERICOLO[lingua][a.hazard]} · {a.level}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function SchedaComune({
  istat,
  atlas,
  confine,
  onRemove,
  onLoaded,
  t,
}: {
  istat: string;
  atlas: Lettura<EventsAtlasResponse>;
  confine: ComuneGeometry | null;
  onRemove: () => void;
  onLoaded: (istat: string, c: ComuneRisk | null) => void;
  t: Testi;
}): JSX.Element {
  const { lingua } = useLingua();
  const loc = locale(lingua);
  const [tentativo, setTentativo] = useState(0);
  const l = useComune(istat, tentativo);
  const comune = l.stato === "ok" ? l.dato.comune : null;
  useEffect(() => onLoaded(istat, comune), [istat, comune, onLoaded]);
  const nome = comune?.name ?? istat;
  const calcolo = l.stato === "ok" ? ultimoCalcolo(l.dato) : null;
  return (
    <article className="ws-scheda" aria-labelledby={`ws-${istat}`}>
      <header className="ws-scheda-testa">
        <h3 id={`ws-${istat}`}>
          {nome} <span className="ws-muto">ISTAT {istat}</span>
        </h3>
        <div className="ws-azioni">
          {comune && (
            <a href={dossierHash(istat)} aria-label={t.apriDossier(nome)}>
              {t.dossier}
            </a>
          )}
          <button type="button" onClick={onRemove} aria-label={t.rimuovi(nome)}>
            ✕
          </button>
        </div>
      </header>
      {l.stato === "loading" && <p role="status">{t.caricamento}</p>}
      {l.stato === "missing" && <p className="ws-avviso">{t.nonTrovato(istat)}</p>}
      {l.stato === "error" && (
        <p role="alert" className="installazione-errore">
          {t.errore}{" "}
          <button type="button" onClick={() => setTentativo((n) => n + 1)}>
            {t.riprova}
          </button>
        </p>
      )}
      {l.stato === "ok" && (
        <>
          {confine && <Confine geometry={confine.geometry} nome={nome} size={96} t={t} />}
          <p className="ws-muto">
            {calcolo ? t.aggiornato(`${quando(calcolo, loc)} (${tempoFa(calcolo, loc)})`) : t.senzaCelle}
          </p>
          <TabellaPericoli righe={hazardSummaries(l.dato.comune)} t={t} />
          <Qualita righe={hazardSummaries(l.dato.comune)} t={t} />
          <h4>{t.eventi(EVENTS_DAYS)}</h4>
          <Eventi istat={istat} atlas={atlas} t={t} />
          <CoperturaDati istat={istat} />
        </>
      )}
    </article>
  );
}

function Provenienza({ p, t }: { p: Provenance; t: Testi }): JSX.Element {
  const { lingua } = useLingua();
  return (
    <section className="ws-provenienza" aria-labelledby="ws-provenienza">
      <h3 id="ws-provenienza">{t.attribuzioni}</h3>
      <p>
        <strong>{t.modello}:</strong>{" "}
        {HAZARDS.map((h) => `${NOMI_PERICOLO[lingua][h]} ${p.model_versions[h] ?? t.sconosciuta}`).join(
          " · ",
        )}
      </p>
      {p.attributions.map((a) => (
        <p key={a} className="installazione-nota">
          {a}
        </p>
      ))}
      <ul className="ws-fonti">
        {p.sources.map((s) => (
          <li key={`${s.holder}-${s.dataset}`}>
            {s.holder}, {s.dataset} — {s.licence}
            {s.attribution ? ` — «${s.attribution}»` : ""}
          </li>
        ))}
      </ul>
      <p>
        <a href="#/fonti">{t.tutteLeFonti}</a>
      </p>
      <p className="ws-disclaimer" role="note">
        <strong>{t.avvertenza}:</strong> {p.disclaimer}
      </p>
    </section>
  );
}

function Elenco({ shared, t }: { shared: string[] | null; t: Testi }): JSX.Element {
  const [pins, setPins] = useState<string[]>(() => shared ?? loadPins());
  const [daLink, setDaLink] = useState(() => shared !== null && shared.join(",") !== loadPins().join(","));
  const [loaded, setLoaded] = useState<Record<string, ComuneRisk | null>>({});
  const [copiato, setCopiato] = useState(false);
  const atlas = useAtlas();
  const confini = useBoundaries(pins);
  const { provenance, partial } = useProvenance();

  useEffect(() => {
    if (shared !== null) setPins(shared);
  }, [shared]);

  const aggiorna = useCallback((nuovi: string[]) => {
    setPins(nuovi);
    savePins(nuovi);
    setDaLink(false);
    // Il link resta quello da condividere, senza un salto della pagina.
    window.history.replaceState(null, "", shareHash(nuovi));
  }, []);

  const onLoaded = useCallback((istat: string, c: ComuneRisk | null) => {
    setLoaded((prev) => (prev[istat] === c ? prev : { ...prev, [istat]: c }));
  }, []);

  const entries: ExportEntry[] = pins.flatMap((istat) => {
    const c = loaded[istat];
    if (!c) return [];
    const events = atlas.stato === "ok" ? eventsFor(istat, atlas.dato.events) : [];
    return [{ comune: c, events, boundary: boundaryOf(confini, istat) }];
  });
  const esclusi = pins.length - entries.length;
  const link = `${window.location.origin}${window.location.pathname}${shareHash(pins)}`;

  return (
    <>
      <p className="installazione-nota">{t.privacy}</p>
      {daLink && (
        <p className="ws-avviso" role="status">
          {t.condiviso}{" "}
          <button type="button" onClick={() => aggiorna(pins)}>
            {t.tieni}
          </button>
        </p>
      )}
      <Ricerca pins={pins} onPin={(istat) => aggiorna([...pins, istat])} t={t} />
      {pins.length === 0 ? (
        <p>{t.vuoto}</p>
      ) : (
        <>
          <section className="ws-condividi" aria-labelledby="ws-esporta">
            <h3 id="ws-esporta">{t.esporta}</h3>
            <label>
              {t.link}{" "}
              <input type="text" readOnly value={link} onFocus={(e) => e.currentTarget.select()} />
            </label>{" "}
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard?.writeText(link).then(() => setCopiato(true));
              }}
            >
              {t.copia}
            </button>
            <span aria-live="polite">{copiato ? ` ${t.copiato}` : ""}</span>
            <div className="ws-azioni">
              <button
                type="button"
                disabled={entries.length === 0}
                onClick={() => esporta("csv", entries, provenance)}
              >
                {t.esportaCsv}
              </button>
              <button
                type="button"
                disabled={entries.length === 0}
                onClick={() => esporta("geojson", entries, provenance)}
              >
                {t.esportaGeojson}
              </button>
              {config.demo ? null : (
                <a href={dossierPdfUrl(config.apiUrl, pins)} download>
                  {t.scaricaPdfInsieme}
                </a>
              )}
            </div>
            {config.demo ? <RigaSoloInstallata testo={t.pdfDemo} /> : null}
            {esclusi > 0 && <p className="ws-muto">{t.esclusi(esclusi)}</p>}
            {partial && <p className="ws-muto">{t.provenienzaParziale}</p>}
          </section>
          <div className="ws-griglia">
            {pins.map((istat) => (
              <SchedaComune
                key={istat}
                istat={istat}
                atlas={atlas}
                confine={confineDi(confini, istat)}
                onLoaded={onLoaded}
                onRemove={() => aggiorna(pins.filter((p) => p !== istat))}
                t={t}
              />
            ))}
          </div>
        </>
      )}
      <Provenienza p={provenance} t={t} />
    </>
  );
}

// --- dossier -------------------------------------------------------------

function useForecastRuns(istat: string): Partial<Record<HazardType, Lettura<ForecastRunsResponse>>> {
  const [runs, setRuns] = useState<Partial<Record<HazardType, Lettura<ForecastRunsResponse>>>>({});
  useEffect(() => {
    const ctrl = new AbortController();
    for (const h of HAZARDS) {
      setRuns((r) => ({ ...r, [h]: { stato: "loading" } }));
      defaultApiClient
        .getComuneForecastRuns(istat, h, ctrl.signal)
        .then((dato) => setRuns((r) => ({ ...r, [h]: { stato: "ok", dato } })))
        .catch(() => {
          if (!ctrl.signal.aborted) setRuns((r) => ({ ...r, [h]: { stato: "error" } }));
        });
    }
    return () => ctrl.abort();
  }, [istat]);
  return runs;
}

function UltimaCorsa({
  l,
  t,
}: {
  l: Lettura<ForecastRunsResponse> | undefined;
  t: Testi;
}): JSX.Element {
  const loc = locale(useLingua().lingua);
  if (!l || l.stato === "loading") return <span role="status">{t.caricamento}</span>;
  if (l.stato !== "ok") return <span className="ws-avviso">{t.corseGiu}</span>;
  const corsa = l.dato.runs[0];
  if (!corsa) return <span className="ws-muto">{t.nessunaCorsa}</span>;
  return (
    <>
      <span>
        {t.corsaDel(quando(corsa.slot, loc))} — {t.statoCorsa[corsa.state] ?? corsa.state}
      </span>
      {corsa.steps.length > 0 && (
        <ul className="ws-scadenze">
          {corsa.steps.map((s) => (
            <li key={s.horizon_h}>
              {t.scadenza(s.horizon_h)} ({quando(s.valid_at, loc)}):{" "}
              {!s.stored ? (
                <span className="ws-muto">{t.nonArchiviata}</span>
              ) : !s.measured || s.level === null ? (
                <NonMisurato t={t} />
              ) : (
                <Classe level={s.level} />
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function Dossier({ istat, t }: { istat: string; t: Testi }): JSX.Element {
  const { lingua } = useLingua();
  const loc = locale(lingua);
  const [tentativo, setTentativo] = useState(0);
  const l = useComune(istat, tentativo);
  const atlas = useAtlas();
  const runs = useForecastRuns(istat);
  const confini = useBoundaries([istat]);
  const odUrl = useOpenDecisionUrl(istat);
  const { provenance } = useProvenance();
  const [generato] = useState(() => new Date().toISOString());

  if (l.stato === "loading") return <p role="status">{t.caricamento}</p>;
  if (l.stato === "missing") return <p className="ws-avviso">{t.nonTrovato(istat)}</p>;
  if (l.stato === "error")
    return (
      <p role="alert" className="installazione-errore">
        {t.errore}{" "}
        <button type="button" onClick={() => setTentativo((n) => n + 1)}>
          {t.riprova}
        </button>
      </p>
    );
  const c = l.dato.comune;
  const righe = hazardSummaries(c);
  const calcolo = ultimoCalcolo(l.dato);
  const entry: ExportEntry = {
    comune: c,
    events: atlas.stato === "ok" ? eventsFor(istat, atlas.dato.events) : [],
    boundary: boundaryOf(confini, istat),
  };
  return (
    <article className="ws-dossier" aria-labelledby="ws-dossier-titolo">
      <nav className="ws-azioni ws-non-stampa">
        <a href={WORKSPACE_ROUTE}>← {t.torna}</a>
        {config.demo ? null : (
          <a href={dossierPdfUrl(config.apiUrl, [istat])} download title={t.pdfNota}>
            {t.scaricaPdf}
          </a>
        )}
        <button type="button" onClick={() => window.print()}>
          {t.stampa}
        </button>
        <button type="button" onClick={() => esporta("csv", [entry], provenance)}>
          {t.esportaCsv}
        </button>
        <button type="button" onClick={() => esporta("geojson", [entry], provenance)}>
          {t.esportaGeojson}
        </button>
      </nav>
      {config.demo ? <RigaSoloInstallata testo={t.pdfDemo} /> : null}
      <h2 id="ws-dossier-titolo">{t.dossierDi(c.name)}</h2>
      <p className="ws-disclaimer" role="note">
        <strong>{t.avvertenza}:</strong> {provenance.disclaimer}
      </p>
      <p className="ws-muto">
        {t.generato(quando(generato, loc))}
        {calcolo ? ` · ${t.aggiornato(quando(calcolo, loc))}` : ""}
      </p>

      <section aria-labelledby="ws-area">
        <h3 id="ws-area">{t.area}</h3>
        <dl className="ws-dl">
          <dt>ISTAT</dt>
          <dd>{c.istat_code}</dd>
          <dt>{t.regione}</dt>
          <dd>{c.aoi_id}</dd>
          <dt>{t.coordinate}</dt>
          <dd>
            {c.lat.toFixed(4)}, {c.lon.toFixed(4)}{" "}
            <a className="ws-non-stampa" href={`#/dashboard?centro=${c.lon.toFixed(4)},${c.lat.toFixed(4)}&z=11`}>
              {t.allaMappa}
            </a>
          </dd>
        </dl>
        {entry.boundary && (
          <figure className="ws-confine-figura">
            <Confine geometry={entry.boundary.geometry} nome={c.name} size={220} t={t} />
            <figcaption className="ws-muto">{t.confineNota(entry.boundary.tolerance_m)}</figcaption>
          </figure>
        )}
      </section>

      <section className="ws-non-stampa" aria-labelledby="ws-collegamenti">
        <h3 id="ws-collegamenti">{t.collegamenti}</h3>
        <ul className="ws-collegamenti">
          <li>
            <a href="#/lab">{t.apriLab}</a>
          </li>
          {config.demo ? (
            <li>
              <RigaSoloInstallata testo={t.odDemo} />
            </li>
          ) : null}
          {odUrl && (
            <li>
              <a href={odUrl} target="_blank" rel="noopener noreferrer">
                {t.apriOpenDecision}
              </a>
            </li>
          )}
        </ul>
      </section>

      <section aria-labelledby="ws-situazione">
        <h3 id="ws-situazione">{t.situazione}</h3>
        <TabellaPericoli righe={righe} t={t} />
        <Qualita righe={righe} t={t} />
      </section>

      <section aria-labelledby="ws-corse">
        <h3 id="ws-corse">{t.corse}</h3>
        <dl className="ws-dl">
          {HAZARDS.map((h) => (
            <div key={h}>
              <dt>{NOMI_PERICOLO[lingua][h]}</dt>
              <dd>
                <UltimaCorsa l={runs[h]} t={t} />
              </dd>
            </div>
          ))}
        </dl>
      </section>

      <section aria-labelledby="ws-eventi">
        <h3 id="ws-eventi">{t.eventi(EVENTS_DAYS)}</h3>
        <Eventi istat={istat} atlas={atlas} t={t} conAllerte />
      </section>

      <section aria-labelledby="ws-limiti">
        <h3 id="ws-limiti">{t.limiti}</h3>
        <p>{t.limitiTesto}</p>
      </section>

      <Provenienza p={provenance} t={t} />
    </article>
  );
}

const T_PIN = testi(
  {
    fissa: (n: string) => `Fissa ${n} nel workspace`,
    fissato: "Nel workspace",
    pieno: (n: number) => `Workspace pieno (${n} comuni)`,
    apri: "Apri il workspace",
  },
  {
    fissa: (n: string) => `Pin ${n} to the workspace`,
    fissato: "In the workspace",
    pieno: (n: number) => `Workspace full (${n} municipalities)`,
    apri: "Open the workspace",
  },
);

/** Il bottone che porta un comune della lista nel workspace (#847). */
export function FissaNelWorkspace({ istat, nome }: { istat: string; nome: string }): JSX.Element {
  const t = useTesti(T_PIN);
  const [pins, setPins] = useState<string[]>(() => loadPins());
  const dentro = pins.includes(istat);
  const pieno = !dentro && pins.length >= MAX_PINS;
  return (
    <p className="ws-fissa">
      <button type="button" disabled={dentro || pieno} onClick={() => setPins(pinComune(istat))}>
        {dentro ? t.fissato : pieno ? t.pieno(MAX_PINS) : t.fissa(nome)}
      </button>{" "}
      {dentro && <a href={shareHash(pins)}>{t.apri}</a>}
    </p>
  );
}

export default function WorkspacePage(): JSX.Element {
  const t = useTesti(T);
  const view = useHashView();
  return (
    <div className="explainer sci workspace" aria-label={t.pagina}>
      {view.kind === "dossier" ? (
        <Dossier istat={view.istat} t={t} />
      ) : (
        <>
          <header>
            <p className="exp-eyebrow">{t.occhiello}</p>
            <h2>{t.titolo}</h2>
            <p className="exp-lede">{t.lede}</p>
          </header>
          <Elenco shared={view.shared} t={t} />
        </>
      )}
    </div>
  );
}
