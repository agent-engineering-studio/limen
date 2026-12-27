// Typed fetch wrapper for the Limen FastAPI backend.
// AbortSignal-aware so callers (React effects) can cancel in-flight
// requests on unmount.

import { baseDati } from "./demo";
import { creaFetchDemo } from "./demo-fetch";
import { config, sullOrigine } from "./env";
import type {
  ComuneAlertsResponse,
  ForecastAlertsResponse,
  InstallazioneStato,
  RispostaDownload,
  SaluteStato,
  SatelliteImagesResponse,
  SourceHealthHistoryResponse,
  SourcesHealthResponse,
  TelegramNotificationsResponse,
  LayersCoverageResponse,
  ComuneLayersCoverageResponse,
  WeatherStatusResponse,
  EventsAtlasResponse,
  ForecastSchedule,
  ForecastRunsResponse,
  LegendResponse,
  NationalReportResponse,
  AlertsResponse,
  AoiListResponse,
  CellBreakdownResponse,
  CellForecastHorizonsResponse,
  CellHistoryResponse,
  CellFwiNormaleResponse,
  CellRainOutlookResponse,
  CellMultiHazardResponse,
  ComuneDetailResponse,
  EdificiSensibiliResponse,
  ComuneGeometry,
  ComuniBoundaries,
  ComuneSituationLinks,
  ComuneHistory,
  ComuneListResponse,
  ContributoRichiesta,
  ContributoRisposta,
  HazardType,
  HazardsResponse,
  JobStatusResponse,
  LlmStatusResponse,
  HealthResponse,
  LatestAssessmentResponse,
  ProvenienzaResponse,
  RainModelsResponse,
  RegioniResponse,
  RegistrazioneSensoreRichiesta,
  RegistrazioneSensoreRisposta,
  RegistrazioneSensoriStato,
  SpiegazioneResponse,
  SusceptibilityExperimentalResponse,
  ReliabilityResponse,
  ShadowSummaryResponse,
  Esperimento,
  EsperimentiResponse,
  ProgrammaLab,
  ApplicazioniLab,
  BenchmarkLab,
  CalibrazionePericolo,
  Osservatorio,
  StatoLab,
  StoriaLab,
} from "../types";
import type {
  LabAiActivity,
  LabAiDecision,
  LabAiJobs,
  LabAiUsage,
  LabChampion,
  LabObjectives,
  LabToday,
  LabOverview,
  LabPlannerSession,
  LabForecastChecks,
  LabScheduledChecks,
  LabTerritory,
  LabTimeline,
} from "./lab-types";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly body: unknown;

  constructor(message: string, status: number, body: unknown) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.body = body;
  }
}

export interface ApiClientOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: typeof fetch;

  constructor(options: ApiClientOptions = {}) {
    const fallback = sullOrigine(
      typeof import.meta !== "undefined" && import.meta.env?.VITE_API_URL
        ? (import.meta.env.VITE_API_URL as string)
        : "http://localhost:8080",
    );
    this.baseUrl = (options.baseUrl ?? fallback).replace(/\/+$/, "");
    this.fetchImpl = options.fetchImpl ?? globalThis.fetch.bind(globalThis);
  }

  private async request<T>(
    path: string,
    init: RequestInit = {},
    signal?: AbortSignal,
  ): Promise<T> {
    const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
      ...init,
      signal: signal ?? init.signal ?? null,
      headers: {
        Accept: "application/json",
        ...(init.headers ?? {}),
      },
    });
    if (!response.ok) {
      // Il corpo si legge UNA volta sola e poi si prova a interpretarlo.
      // Prima si tentava `json()` e, fallendo, `text()`: ma il primo tentativo
      // consuma comunque il flusso, quindi il secondo lanciava "body stream
      // already read" e quel messaggio finiva in pagina al posto dell'errore
      // vero — con l'API giù, la dashboard diceva tre volte una cosa che non
      // c'entrava nulla.
      const raw = await response.text().catch(() => "");
      let body: unknown = raw || null;
      try {
        body = raw ? JSON.parse(raw) : null;
      } catch {
        // Non era JSON: resta il testo, che è comunque più informativo.
      }
      throw new ApiClientError(
        `request to ${path} failed with ${response.status}`,
        response.status,
        body,
      );
    }
    return (await response.json()) as T;
  }

  health(signal?: AbortSignal): Promise<HealthResponse> {
    return this.request<HealthResponse>("/health", {}, signal);
  }

  getAoiList(signal?: AbortSignal): Promise<AoiListResponse> {
    return this.request<AoiListResponse>("/api/aoi", {}, signal);
  }

  /**
   * `hazard` è l'ultimo parametro di ogni metodo, non il primo: le firme
   * esistenti restano valide e ometterlo produce la stessa richiesta di
   * prima, che è il contratto di retrocompatibilità di #86.
   */
  private static hazardQuery(hazard?: HazardType, prefix = "?"): string {
    return hazard ? `${prefix}hazard=${encodeURIComponent(hazard)}` : "";
  }

  getHazards(signal?: AbortSignal): Promise<HazardsResponse> {
    return this.request<HazardsResponse>("/api/hazards", {}, signal);
  }

  getLatestRisk(
    aoiId: string,
    signal?: AbortSignal,
    hazard?: HazardType,
  ): Promise<LatestAssessmentResponse> {
    return this.request<LatestAssessmentResponse>(
      `/api/aoi/${encodeURIComponent(aoiId)}/risk/latest` +
        ApiClient.hazardQuery(hazard),
      {},
      signal,
    );
  }

  getCellBreakdown(
    cellId: string,
    signal?: AbortSignal,
    hazard?: HazardType,
  ): Promise<CellBreakdownResponse> {
    return this.request<CellBreakdownResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/breakdown` +
        ApiClient.hazardQuery(hazard),
      {},
      signal,
    );
  }

  /** La pioggia a 48 ore sulla cella, dalla nostra istanza meteo (#159). */
  getCellRainOutlook(cellId: string, signal?: AbortSignal): Promise<CellRainOutlookResponse> {
    return this.request<CellRainOutlookResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/rain-outlook`,
      {},
      signal,
    );
  }

  /** La pioggia a 72 ore sulla cella secondo cinque modelli meteo. */
  getCellRainModels(cellId: string, signal?: AbortSignal): Promise<RainModelsResponse> {
    return this.request<RainModelsResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/rain-models`,
      {},
      signal,
    );
  }

  /** La suscettibilità senza IFFI della cella: sperimentale, non usata nel punteggio (#815). */
  getCellSusceptibilityExperimental(
    cellId: string,
    signal?: AbortSignal,
  ): Promise<SusceptibilityExperimentalResponse> {
    return this.request<SusceptibilityExperimentalResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/susceptibility-experimental`,
      {},
      signal,
    );
  }

  /** La spiegazione scritta dall'AI per una regione e un pericolo. */
  getAoiSpiegazione(
    aoiId: string,
    hazard: HazardType,
    signal?: AbortSignal,
  ): Promise<SpiegazioneResponse> {
    return this.request<SpiegazioneResponse>(
      `/api/aoi/${encodeURIComponent(aoiId)}/spiegazione?hazard=${hazard}`,
      {},
      signal,
    );
  }

  /** Le regioni dalla più da guardare, con allerta e spiegazione dell'AI. */
  getRegioni(signal?: AbortSignal): Promise<RegioniResponse> {
    return this.request<RegioniResponse>("/api/regioni", {}, signal);
  }

  /** Il modulo «Sei un esperto?» sotto la cella: parte per mail, non si salva. */
  inviaContributo(body: ContributoRichiesta): Promise<ContributoRisposta> {
    return this.request<ContributoRisposta>("/api/contributi", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  /** Se il modulo di registrazione dei sensori accetta richieste (#253). */
  getRegistrazioneSensori(signal?: AbortSignal): Promise<RegistrazioneSensoriStato> {
    return this.request<RegistrazioneSensoriStato>("/api/sensori/registrazione", {}, signal);
  }

  /** La richiesta di registrazione di un sensore: una mail, nessun dispositivo. */
  registraSensore(body: RegistrazioneSensoreRichiesta): Promise<RegistrazioneSensoreRisposta> {
    return this.request<RegistrazioneSensoreRisposta>("/api/sensori/registrazione", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  /** Chi calcola i numeri, con quale meteo, e cosa fanno oggi ML e AI. */
  getProvenienza(signal?: AbortSignal): Promise<ProvenienzaResponse> {
    return this.request<ProvenienzaResponse>("/api/provenienza", {}, signal);
  }

  /** A che percentile cade un FWI fra i giorni dello stesso mese in quel
   *  punto (climatologia, migrazione 061). */
  getCellFwiNormale(
    cellId: string,
    fwi: number,
    month: number,
    signal?: AbortSignal,
  ): Promise<CellFwiNormaleResponse> {
    return this.request<CellFwiNormaleResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/fwi-normale?fwi=${fwi.toFixed(2)}&month=${month}`,
      {},
      signal,
    );
  }

  getCellHistory(
    cellId: string,
    hours = 72,
    signal?: AbortSignal,
    hazard?: HazardType,
  ): Promise<CellHistoryResponse> {
    return this.request<CellHistoryResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/history?hours=${hours}` +
        ApiClient.hazardQuery(hazard, "&"),
      {},
      signal,
    );
  }

  /** La previsione corrente della cella a +24/+48/+72 h (#843). */
  getCellForecastHorizons(
    cellId: string,
    hazard: HazardType,
    signal?: AbortSignal,
  ): Promise<CellForecastHorizonsResponse> {
    return this.request<CellForecastHorizonsResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/forecast-horizons?hazard=${encodeURIComponent(hazard)}`,
      {},
      signal,
    );
  }

  getAlerts(
    opts: {
      threshold?: string;
      sinceHours?: number;
      limit?: number;
      hazard?: HazardType;
    } = {},
    signal?: AbortSignal,
  ): Promise<AlertsResponse> {
    const params = new URLSearchParams();
    if (opts.threshold) params.set("threshold", opts.threshold);
    if (opts.sinceHours != null)
      params.set("since_hours", String(opts.sinceHours));
    if (opts.limit != null) params.set("limit", String(opts.limit));
    if (opts.hazard) params.set("hazard", opts.hazard);
    const query = params.toString() ? `?${params.toString()}` : "";
    return this.request<AlertsResponse>(`/api/alerts${query}`, {}, signal);
  }

  getForecastAlerts(
    opts: { sinceHours?: number; limit?: number; hazard?: HazardType } = {},
    signal?: AbortSignal,
  ): Promise<ForecastAlertsResponse> {
    const params = new URLSearchParams();
    if (opts.sinceHours != null)
      params.set("since_hours", String(opts.sinceHours));
    if (opts.limit != null) params.set("limit", String(opts.limit));
    if (opts.hazard) params.set("hazard", opts.hazard);
    const query = params.toString() ? `?${params.toString()}` : "";
    return this.request<ForecastAlertsResponse>(
      `/api/alerts/forecast${query}`,
      {},
      signal,
    );
  }

  getLegend(signal?: AbortSignal, hazard?: HazardType): Promise<LegendResponse> {
    return this.request<LegendResponse>(
      `/api/legend${ApiClient.hazardQuery(hazard)}`,
      {},
      signal,
    );
  }

  getNationalReport(
    signal?: AbortSignal,
    hazard?: HazardType,
  ): Promise<NationalReportResponse> {
    return this.request<NationalReportResponse>(
      `/api/report/national${ApiClient.hazardQuery(hazard)}`,
      {},
      signal,
    );
  }

  getCellMultiHazard(
    cellId: string,
    signal?: AbortSignal,
  ): Promise<CellMultiHazardResponse> {
    return this.request<CellMultiHazardResponse>(
      `/api/cell/${encodeURIComponent(cellId)}/multi-hazard`,
      {},
      signal,
    );
  }

  getEsperimenti(signal?: AbortSignal): Promise<EsperimentiResponse> {
    return this.request<EsperimentiResponse>("/api/lab/esperimenti", {}, signal);
  }

  getEsperimento(id: number, signal?: AbortSignal): Promise<Esperimento> {
    return this.request<Esperimento>(`/api/lab/esperimenti/${id}`, {}, signal);
  }

  getProgrammaLab(signal?: AbortSignal): Promise<ProgrammaLab> {
    return this.request<ProgrammaLab>("/api/lab/programma", {}, signal);
  }

  /** Il tabellone dell'Osservatorio scientifico (#834). */
  getOsservatorio(signal?: AbortSignal): Promise<Osservatorio> {
    return this.request<Osservatorio>("/api/observatory", {}, signal);
  }

  getBenchmarkLab(signal?: AbortSignal): Promise<{ benchmark: BenchmarkLab[] }> {
    return this.request<{ benchmark: BenchmarkLab[] }>("/api/lab/benchmark", {}, signal);
  }

  getCalibrazioniLab(
    signal?: AbortSignal,
  ): Promise<Record<string, CalibrazionePericolo>> {
    return this.request<Record<string, CalibrazionePericolo>>(
      "/api/lab/calibrazioni",
      {},
      signal,
    );
  }

  getApplicazioniLab(signal?: AbortSignal): Promise<ApplicazioniLab> {
    return this.request<ApplicazioniLab>("/api/lab/applicazioni", {}, signal);
  }

  getStatoLab(signal?: AbortSignal): Promise<StatoLab> {
    return this.request<StatoLab>("/api/lab/stato", {}, signal);
  }

  getStoriaLab(
    chiave: { issue: number } | { impronta: string },
    signal?: AbortSignal,
  ): Promise<StoriaLab> {
    const q =
      "issue" in chiave
        ? `issue=${chiave.issue}`
        : `impronta=${encodeURIComponent(chiave.impronta)}`;
    return this.request<StoriaLab>(`/api/lab/storia?${q}`, {}, signal);
  }

  // --- La dashboard `#/lab`: in sola lettura, niente dollari ---

  getLabAiJobs(signal?: AbortSignal): Promise<LabAiJobs> {
    return this.request<LabAiJobs>("/api/lab/ai-jobs", {}, signal);
  }

  getLabAiUsage(signal?: AbortSignal): Promise<LabAiUsage> {
    return this.request<LabAiUsage>("/api/lab/ai-usage", {}, signal);
  }

  getLabAiActivity(days = 30, signal?: AbortSignal): Promise<LabAiActivity> {
    return this.request<LabAiActivity>(`/api/lab/ai-activity?giorni=${days}`, {}, signal);
  }

  getLabOverview(signal?: AbortSignal): Promise<LabOverview> {
    return this.request<LabOverview>("/api/lab/overview", {}, signal);
  }

  getLabTerritory(hazard: HazardType, signal?: AbortSignal): Promise<LabTerritory> {
    return this.request<LabTerritory>(`/api/lab/territory?hazard=${hazard}`, {}, signal);
  }

  getLabToday(signal?: AbortSignal): Promise<LabToday> {
    return this.request<LabToday>("/api/lab/today", {}, signal);
  }

  getLabChampion(signal?: AbortSignal): Promise<LabChampion> {
    return this.request<LabChampion>("/api/lab/champion", {}, signal);
  }

  getLabTimeline(days = 30, signal?: AbortSignal): Promise<LabTimeline> {
    return this.request<LabTimeline>(`/api/lab/timeline?giorni=${days}`, {}, signal);
  }

  getLabForecastChecks(signal?: AbortSignal): Promise<LabForecastChecks> {
    return this.request<LabForecastChecks>("/api/lab/forecast-checks", {}, signal);
  }

  getLabScheduledChecks(signal?: AbortSignal): Promise<LabScheduledChecks> {
    return this.request<LabScheduledChecks>("/api/lab/scheduled-checks", {}, signal);
  }

  getLabObjectives(signal?: AbortSignal): Promise<LabObjectives> {
    return this.request<LabObjectives>("/api/lab/objectives", {}, signal);
  }

  getLabPlannerSessions(
    limit = 10,
    signal?: AbortSignal,
  ): Promise<{ sessions: LabPlannerSession[] }> {
    return this.request<{ sessions: LabPlannerSession[] }>(
      `/api/lab/planner-sessions?limite=${limit}`,
      {},
      signal,
    );
  }

  /** Le decisioni dell'AI. Un 404 (il decisore non è ancora distribuito) è
   *  una lista vuota: la pagina dice che l'AI non ha ancora deciso. */
  async getLabAiDecisions(limit = 50, signal?: AbortSignal): Promise<LabAiDecision[]> {
    try {
      const r = await this.request<{ decisions: LabAiDecision[] }>(
        `/api/lab/ai-decisions?limit=${limit}`,
        {},
        signal,
      );
      return r.decisions ?? [];
    } catch (e) {
      if (e instanceof ApiClientError && e.status === 404) return [];
      throw e;
    }
  }

  getShadowSummary(signal?: AbortSignal): Promise<ShadowSummaryResponse> {
    return this.request<ShadowSummaryResponse>("/api/shadow/summary", {}, signal);
  }

  getShadowReliability(signal?: AbortSignal): Promise<ReliabilityResponse> {
    return this.request<ReliabilityResponse>("/api/shadow/reliability", {}, signal);
  }

  getJobStatus(signal?: AbortSignal): Promise<JobStatusResponse> {
    return this.request<JobStatusResponse>("/api/status/jobs", {}, signal);
  }

  getLlmStatus(signal?: AbortSignal): Promise<LlmStatusResponse> {
    return this.request<LlmStatusResponse>("/api/status/llm", {}, signal);
  }

  getTopComuni(
    aoi?: string,
    limit = 50,
    signal?: AbortSignal,
    /** Cerca per nome. Con una ricerca la soglia non si applica: chi cerca il
     *  proprio comune vuole vederlo anche quando è tranquillo, ed è il caso in
     *  cui «nessun pericolo sopra soglia» è la notizia. */
    q?: string,
    /** `forecast` ordina sul picco previsto: trova il comune che oggi è
     *  sotto soglia e domani no. */
    order: "now" | "forecast" = "now",
    /** Soglia e ordine su un solo pericolo; senza, su tutti. */
    hazard?: HazardType,
  ): Promise<ComuneListResponse> {
    const qs = new URLSearchParams();
    if (aoi) qs.set("aoi", aoi);
    qs.set("limit", String(limit));
    if (q) qs.set("q", q);
    if (order !== "now") qs.set("order", order);
    if (hazard) qs.set("hazard", hazard);
    return this.request<ComuneListResponse>(`/api/comuni?${qs.toString()}`, {}, signal);
  }

  /** L'allerta pubblica per comune (#884): oggi (0) o la previsione a 24/48/72 ore. */
  getComuneAlerts(
    hazard: HazardType,
    horizon = 0,
    signal?: AbortSignal,
  ): Promise<ComuneAlertsResponse> {
    const qs = new URLSearchParams({ hazard, horizon: String(horizon) });
    return this.request<ComuneAlertsResponse>(`/api/comuni/alerts?${qs.toString()}`, {}, signal);
  }

  /** Quando gira il prossimo calcolo previsionale, e quanto è vecchio l'ultimo. */
  getForecastSchedule(signal?: AbortSignal): Promise<ForecastSchedule> {
    return this.request<ForecastSchedule>("/api/alerts/forecast/schedule", {}, signal);
  }

  /** Il dettaglio di un comune: la riga e le sue celle peggiori. */
  getComune(istatCode: string, signal?: AbortSignal): Promise<ComuneDetailResponse> {
    return this.request<ComuneDetailResponse>(
      `/api/comune/${encodeURIComponent(istatCode)}`,
      {},
      signal,
    );
  }

  /** Scuole, ospedali e caserme del comune, con le classi delle loro celle (#1127). */
  getEdificiSensibili(istatCode: string, signal?: AbortSignal): Promise<EdificiSensibiliResponse> {
    return this.request<EdificiSensibiliResponse>(
      `/api/comune/${encodeURIComponent(istatCode)}/edifici-sensibili`,
      {},
      signal,
    );
  }

  /** Il confine del comune in GeoJSON, con `bbox` per inquadrarlo. */
  getComuneGeometry(istatCode: string, signal?: AbortSignal): Promise<ComuneGeometry> {
    return this.request<ComuneGeometry>(
      `/api/comune/${encodeURIComponent(istatCode)}/geometry`,
      {},
      signal,
    );
  }

  /** I confini dei soli comuni chiesti, in una richiesta (#848). */
  getComuniBoundaries(istatCodes: readonly string[], signal?: AbortSignal): Promise<ComuniBoundaries> {
    const qs = new URLSearchParams({ istat: istatCodes.join(",") });
    return this.request<ComuniBoundaries>(`/api/comuni/boundaries?${qs.toString()}`, {}, signal);
  }

  /** La situazione del comune, per il collegamento a OpenDecision (#768). */
  getComuneSituation(istatCode: string, signal?: AbortSignal): Promise<ComuneSituationLinks> {
    return this.request<ComuneSituationLinks>(
      `/api/situation/${encodeURIComponent(istatCode)}`,
      {},
      signal,
    );
  }

  getComuneHistory(
    istatCode: string,
    hours = 168,
    signal?: AbortSignal,
  ): Promise<ComuneHistory> {
    return this.request<ComuneHistory>(
      `/api/comune/${encodeURIComponent(istatCode)}/history?hours=${hours}`,
      {},
      signal,
    );
  }

  /** Le ultime corse previsionali archiviate per il comune (#843). */
  getComuneForecastRuns(
    istatCode: string,
    hazard: HazardType,
    signal?: AbortSignal,
  ): Promise<ForecastRunsResponse> {
    return this.request<ForecastRunsResponse>(
      `/api/comune/${encodeURIComponent(istatCode)}/forecast-runs?hazard=${encodeURIComponent(hazard)}`,
      {},
      signal,
    );
  }

  /** Cosa serve a Limen e a che punto è (#404): pubblico. */
  getInstallazioneStato(signal?: AbortSignal): Promise<InstallazioneStato> {
    return this.request<InstallazioneStato>("/api/installazione/stato", {}, signal);
  }

  /** Fonti, quote, non misurato, disco e backup (#408): pubblico. */
  getSalute(signal?: AbortSignal): Promise<SaluteStato> {
    return this.request<SaluteStato>("/api/installazione/salute", {}, signal);
  }

  /** La salute delle sorgenti (#842): pubblica, in sola lettura. Con
   * `region` i conteggi delle celle e dei comuni non misurati sono di quella
   * regione; lo stato delle fonti resta nazionale. */
  getSourcesHealth(
    signal?: AbortSignal,
    region?: string | null,
  ): Promise<SourcesHealthResponse> {
    const q = region ? `?region=${encodeURIComponent(region)}` : "";
    return this.request<SourcesHealthResponse>(
      `/api/sources/health${q}`,
      {},
      signal,
    );
  }

  /** Lo storico di una fonte, giorno per giorno (#848): pubblico. */
  getSourceHealthHistory(
    source: string,
    days: number,
    signal?: AbortSignal,
  ): Promise<SourceHealthHistoryResponse> {
    return this.request<SourceHealthHistoryResponse>(
      `/api/sources/health/${encodeURIComponent(source)}/history?days=${days}`,
      {},
      signal,
    );
  }

  /** Le foto Sentinel salvate prima e dopo un evento (#1047): pubblico. */
  getSatelliteImages(signal?: AbortSignal): Promise<SatelliteImagesResponse> {
    return this.request<SatelliteImagesResponse>("/api/satellite/images", {}, signal);
  }

  /** Copertura dei dati statici e freschezza per pericolo (#844): pubblico. */
  getLayersCoverage(signal?: AbortSignal): Promise<LayersCoverageResponse> {
    return this.request<LayersCoverageResponse>("/api/layers/coverage", {}, signal);
  }

  /** La copertura dei dati statici di un comune (#848): pubblico, in cache 15 min. */
  getComuneLayersCoverage(
    istatCode: string,
    signal?: AbortSignal,
  ): Promise<ComuneLayersCoverageResponse> {
    return this.request<ComuneLayersCoverageResponse>(
      `/api/layers/coverage?istat=${encodeURIComponent(istatCode)}`,
      {},
      signal,
    );
  }

  /** Modelli, corse, endpoint e consumatori del meteo (#861): pubblico. */
  getWeatherStatus(signal?: AbortSignal): Promise<WeatherStatusResponse> {
    return this.request<WeatherStatusResponse>("/api/weather/status", {}, signal);
  }

  /** Il bot Telegram delle iscrizioni per comune (#838): pubblico, mai il token. */
  getTelegramNotifications(signal?: AbortSignal): Promise<TelegramNotificationsResponse> {
    return this.request<TelegramNotificationsResponse>("/api/notifications/telegram", {}, signal);
  }

  /** L'atlante degli eventi verificati e delle allerte senza evento (#845). */
  getEventsAtlas(days: number, signal?: AbortSignal): Promise<EventsAtlasResponse> {
    return this.request<EventsAtlasResponse>(`/api/events-atlas?days=${days}`, {}, signal);
  }

  /** Mette in coda dei download per il worker: chiede il token (#403). */
  avviaDownload(voci: string[], token: string): Promise<RispostaDownload> {
    return this.request<RispostaDownload>("/api/installazione/download", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Limen-Token": token },
      body: JSON.stringify({ voci }),
    });
  }

  /** Mette in coda la semina di regioni da monitorare (#407). */
  aggiungiRegioni(regioni: string[], token: string): Promise<RispostaDownload> {
    return this.request<RispostaDownload>("/api/installazione/regioni", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Limen-Token": token },
      body: JSON.stringify({ regioni }),
    });
  }

  avviaElaborazione(token: string): Promise<RispostaDownload> {
    return this.request<RispostaDownload>("/api/installazione/elabora", {
      method: "POST",
      headers: { "X-Limen-Token": token },
    });
  }
}

export const defaultApiClient = new ApiClient(
  config.demo ? { fetchImpl: creaFetchDemo(baseDati()) } : {},
);
