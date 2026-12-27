// Frontend-facing DTOs. These mirror the FastAPI Pydantic models from
// `src/limen/api/schemas.py` and `src/limen/core/models/`. Keep them in
// sync — the typed `api-client` is the single contract with the backend.

export type RiskLevel = "None" | "Low" | "Moderate" | "High" | "VeryHigh";

export const RISK_LEVELS: readonly RiskLevel[] = [
  "None",
  "Low",
  "Moderate",
  "High",
  "VeryHigh",
] as const;

export interface AoiSummary {
  id: string;
  name: string | null;
  kind: string | null;
}

/** Un pericolo dentro la riga di un comune. */
export interface ComuneHazard {
  /** La classe della cella peggiore del comune per questo pericolo. */
  class: RiskLevel;
  score: number;
  /** `punteggio per uno piu l'esposizione`: la priorità degli alert. */
  priority: number;
  n_cells: number;
  n_alert: number;
  /** Falso quando il segnale dinamico che questo pericolo richiede non è
   *  arrivato: il punteggio è zero per assenza di dato, non per quiete.
   *  Si scrive «non misurato», non «0,00 basso». */
  measured: boolean;
  /** Solo per l'alluvione: pioggia a 72 h più alta fra le celle, la soglia
   *  sotto cui il ramo pluviale vale zero, e se la portata dei fiumi c'è. */
  rain_mm?: number | null;
  rain_threshold_mm?: number | null;
  discharge_known?: boolean | null;
  /** Solo allagamenti: quante volte l'anno, lì, tre giorni portano quei mm. */
  rain_volte_anno?: number | null;
  /** Solo incendio: FWI della cella peggiore, mese, percentile nel mese. */
  fwi?: number | null;
  fwi_month?: number | null;
  fwi_percentile?: number | null;
}

export interface ComuneRisk {
  istat_code: string;
  name: string;
  aoi_id: string;
  /** Il peggiore fra i pericoli, e quale. */
  worst_hazard: HazardType;
  worst_class: RiskLevel;
  max_score: number;
  n_cells: number;
  n_alert: number;
  counts: Record<string, number>;
  exposure_rank: number;
  /** Il centroide, per portare la mappa sul comune al clic. */
  lon: number;
  lat: number;
  /** Il numero unico del comune: massimo delle priorità, con l'incremento
   *  quando più di un pericolo è oltre soglia. Non è una somma.
   *  `null` quando nessun pericolo è stato misurato. */
  attention: number | null;
  /** I tre indicatori affiancati: sempre tutti, anche a zero. */
  hazards: Record<string, ComuneHazard>;
  /** Il picco previsto per pericolo. Un pericolo assente è previsto **sotto
   *  Moderato**, non ignoto: lo stato previsionale tiene solo le celle sopra
   *  soglia. */
  forecast: Record<string, ComuneForecast>;
  /** Il bollettino DPC per la zona del comune, se importato. */
  allerta_ufficiale?: AllertaUfficiale | null;
  /** Gli indicatori ISPRA del comune; qui serve solo la predisposizione. */
  esposizione_ispra?: { predisposizione?: PredisposizioneIspra | null } | null;
  /** L'attenzione sul futuro, con la stessa regola: più alta ⇒ sta salendo. */
  forecast_attention: number | null;
}

export interface ComuneForecast {
  class: RiskLevel;
  score: number;
  horizon_h: number;
  target_at: string;
  priority: number;
}

/** Una cella scelta sulla mappa o nella colonna. Viveva in
 *  `RegionAccordion`, che non esiste più: la lista per regione e quella per
 *  comune dicevano cose sovrapposte, e ne è rimasta una. */
export interface CellSelection {
  cellId: string;
  lon: number | null;
  lat: number | null;
  priority?: number;
  exposure?: string | null;
  place?: string | null;
}

/** Una riga dell'allerta pubblica per comune (#884). `alert` `null` = non misurato. */
export interface ComuneAlertItem {
  istat_code: string;
  name: string;
  aoi_id: string;
  lon: number | null;
  lat: number | null;
  value: number | null;
  /** `null` se per il comune non c'è riga (non misurato). */
  cutoff: number | null;
  alert: boolean | null;
  /** Se l'ultimo sweep del giorno l'ha misurato; `false` con `alert` nullo = «non misurato adesso». */
  measured_now: boolean | null;
  /** La classe del valore, coi tagli del pericolo, calcolata dal server; `null` se non misurato. */
  level: RiskLevel | null;
}

/** `ALERT__LEVEL` del server: solo con `comune` l'allerta per comune è pubblica (R34). */
export type LivelloAllerta = "cell" | "comune";

export interface ComuneAlertsResponse {
  hazard: HazardType;
  horizon_h: number;
  /** Assente su un server vecchio: vale `cell`, cioè informativo. */
  alert_level?: LivelloAllerta;
  /** Il giorno italiano delle righe; `null` se per l'orizzonte non c'è ancora niente. */
  day: string | null;
  items: ComuneAlertItem[];
}

export interface ComuneListResponse {
  comuni: ComuneRisk[];
}

/** Una cella dentro il dettaglio di un comune. */
export interface ComuneCell {
  cell_id: string;
  hazard: HazardType;
  score: number;
  level: RiskLevel;
  /** Quando è stato calcolato. Un punteggio senza data non si sa se è di
   *  adesso o di ieri, e su un rischio è la differenza fra
   *  un'informazione e un numero. */
  computed_at: string;
  lon: number;
  lat: number;
}

/** Il confine di un comune: un Feature GeoJSON con il riquadro. */
export type ComuneGeometry = GeoJSON.Feature<
  GeoJSON.Polygon | GeoJSON.MultiPolygon
> & {
  bbox: [number, number, number, number];
};

/** I confini dei comuni chiesti (#848), semplificati di `tolerance_m` metri. */
export interface ComuniBoundaries {
  type: "FeatureCollection";
  tolerance_m: number;
  /** I codici chiesti che non sono comuni. */
  missing: string[];
  features: (ComuneGeometry & { properties: { istat_code: string; name: string } })[];
}

/** Della situazione del comune (`/api/situation/{istat}`) il workspace legge
 *  solo il collegamento a OpenDecision: null se non è configurato. */
export interface ComuneSituationLinks {
  opendecision_url: string | null;
}

export interface SeriePunto {
  t: string;
  score: number;
  level?: RiskLevel;
  /** Solo nei punti previsti dell'alluvione: la pioggia prevista più alta. */
  rain_mm?: number;
}

/** Passato e futuro del comune, una serie per pericolo. I pericoli non
 *  misurati non compaiono: uno zero per assenza di dato disegnerebbe una
 *  discesa a fondo scala che non è mai avvenuta.
 *
 *  `forecast` porta il momento a cui la previsione si riferisce già composto
 *  — chi disegna non deve sapere che `+48h` va sommato all'ora della corsa. */
export interface ComuneHistory {
  observed: Record<string, SeriePunto[]>;
  forecast: Record<string, SeriePunto[]>;
}

/** Una scadenza di una corsa archiviata (#843). `stored` falso: nessuna cella
 *  da Moderato in su — sotto Moderato **o** non archiviata, mai «Basso». */
export interface ForecastRunStep {
  horizon_h: number;
  /** Fascia della corsa + anticipo: lo stesso istante per tutta la corsa. */
  valid_at: string;
  stored: boolean;
  /** Falso solo se le righe c'erano ma erano tutte non misurate. */
  measured: boolean;
  score: number | null;
  level: RiskLevel | null;
}

export interface ForecastRun {
  /** L'ora programmata della corsa (UTC). */
  slot: string;
  /** La partenza registrata dallo scheduler (o, senza registro, la prima
   *  riga scritta). `null` per una corsa mancante. */
  issued_at: string | null;
  /** Dal registro dello scheduler (`job_runs`), non dalle righe:
   *  `rows` riuscita con celle da Moderato in su in Italia, `empty` riuscita
   *  senza (sotto Moderato ovunque), `failed` fallita, `missing` nessuna
   *  traccia. Solo `rows` ed `empty` hanno scadenze. */
  state: ForecastRunState;
  steps: ForecastRunStep[];
}

export type ForecastRunState = "rows" | "empty" | "failed" | "missing";

/** Lo stato di una scadenza nella scheda della cella (#843): `unmeasured`
 *  è grigio e senza numero, `below` è «sotto Moderato» (lo stato corrente
 *  non tiene il numero), `unknown` vuol dire che nessuna corsa la copre. */
export type HorizonState = "forecast" | "unmeasured" | "below" | "unknown";

export interface CellHorizonStep {
  horizon_h: number;
  state: HorizonState;
  /** null per `unknown`: non si sa. */
  measured: boolean | null;
  score: number | null;
  level: RiskLevel | null;
  run_at: string | null;
  valid_at: string | null;
}

/** Mirror di `cell_forecast_repo.cell_horizons`. */
export interface CellForecastHorizonsResponse {
  cell_id: string;
  hazard: HazardType;
  stored_from: RiskLevel;
  run: {
    state: "rows" | "empty" | "failed";
    started_at: string;
    last_ok_at: string | null;
  } | null;
  steps: CellHorizonStep[];
}

/** Mirror di `forecast_runs_repo.forecast_runs`. */
export interface ForecastRunsResponse {
  hazard: HazardType;
  stored_from: RiskLevel;
  horizons: number[];
  /** Dalla più recente. */
  runs: ForecastRun[];
}

export type TipoEdificio = "school" | "hospital" | "fire_station";

/** Edifici di OpenStreetMap (ODbL) e, a parte, le classi delle loro celle (#1127). */
export interface EdificiSensibiliCaricati {
  disponibile: true;
  caricato: string;
  licenza: string;
  attribuzione: string;
  edifici: { tipo: TipoEdificio; nome: string | null; lon: number; lat: number; cell_id: string | null }[];
  classi: { cell_id: string; hazard: string; level: string; measured: boolean }[];
}

/** Mai caricati: non è «nessun edificio», e non c'è un elenco da leggere. */
export interface EdificiSensibiliAssenti {
  disponibile: false;
  caricato: null;
  licenza: string;
  attribuzione: string;
  edifici: null;
  classi: null;
}

export type EdificiSensibiliResponse = EdificiSensibiliCaricati | EdificiSensibiliAssenti;

export interface ComuneDetailResponse {
  comune: ComuneRisk;
  cells: ComuneCell[];
}

export interface AoiListResponse {
  items: AoiSummary[];
}

export interface StaticBreakdown {
  susc_ispra: number;
  iffi_density: number;
  slope: number;
  pai: number;
  litho_weight: number;
}

export interface MeteoBreakdown {
  caine_excess: number;
  caine_norm: number;
  api_factor: number;
  soil_factor: number;
  /** L'evento di pioggia confrontato con la soglia (#678); assente senza pioggia. */
  evento_pioggia?: {
    durata_h: number;
    cumulata_mm: number;
    intensita_mm_h: number;
    soglia_mm_h: number;
  } | null;
}

/** Mirror di limen.core.models.hazard.HazardType. */
export type HazardType = "landslide" | "flood" | "wildfire";

/**
 * Cosa il selettore sta mostrando. Non è un `HazardType`: "multi" non è un
 * pericolo, e allargare `HazardType` lo farebbe finire nei parametri `hazard`
 * delle richieste API, dove il backend lo rifiuterebbe.
 */
export type HazardView = HazardType | "multi";

export interface Hazard {
  hazard: HazardType;
  /** Etichetta italiana dal database, non hard-coded qui. */
  label_it: string;
}

/** GET /api/hazards — solo i pericoli che questo deployment sa valutare. */
export interface HazardsResponse {
  items: Hazard[];
  default: HazardType;
}

export interface CellRiskRecord {
  cell_id: string;
  // Sempre presente: il DTO Python lo serializza con un default. I campi
  // hazard a livello di risposta (LatestAssessmentResponse, AlertItem)
  // arrivano quando l'API espone il parametro (issue #86).
  hazard_type: HazardType;
  score: number;
  level: RiskLevel;
  // Il breakdown del pericolo, con la sua forma (#62). Non più S/M/E/F/H
  // appiattiti: i componenti hanno nomi diversi per pericolo, e leggerli per
  // nome qui rimetterebbe la conoscenza delle frane nel client.
  breakdown: Record<string, unknown>;
  monitored?: boolean;
  hard_escalation?: boolean;
}

export interface RiskAnalysisDTO {
  driver: string;
  anomalies: string[];
  attention_window_hours: number;
  confidence: number;
}

export interface LatestAssessmentResponse {
  aoi_id: string;
  horizon: string;
  pipeline_version: string;
  computed_at: string;
  cells: CellRiskRecord[];
  cells_high_or_above: number;
  cells_by_level: Record<string, number>;
  briefing_it: string | null;
  // True quando il testo è il riassunto deterministico e non quello del
  // modello narrativo: lo sweep orario non chiama l'LLM, il briefing arriva
  // con qualche minuto di ritardo (#78).
  briefing_is_fallback: boolean;
  analysis: RiskAnalysisDTO | null;
}

export interface CellBreakdownResponse {
  cell_id: string;
  // Il pericolo della riga letta, che può differire dal selettore per un
  // istante mentre una fetch è in volo.
  hazard_type: HazardType;
  computed_at: string;
  score: number;
  level: RiskLevel;
  horizon: string;
  pipeline_version: string;
  factors: Record<string, unknown>;
  explanation: Record<string, unknown>;
  /** Falso quando il segnale dinamico richiesto non è arrivato: il punteggio
   *  è zero per assenza di misura, non per quiete. È qui che la domanda
   *  nasce — chi clicca una cella grigia vuole sapere perché. */
  measured: boolean;
  /** Il dato di base di ogni ingrediente, con fonte e attribuzione (#422). */
  dati_di_base?: DatoDiBase[];
  completezza?: Completezza | null;
  /** Alluvione: la piena prevista in periodi di ritorno GloFAS (#522).
   *  Un'etichetta, non entra nel punteggio; null = non si può dire. */
  piena?: Piena | null;
  /** Il radar DPC visto dalla cella (#643): un'etichetta, non entra nel punteggio. */
  radar?: RadarCella | null;
  /** Le quote dei componenti dove il motore somma (frane, #841). null per le
   *  formule moltiplicative o per una riga di un'altra versione del modello;
   *  assente su un'API più vecchia. */
  contributions?: Contributions | null;
}

/** Un addendo del punteggio additivo: `key` è quella dei `factors`. */
export interface Contribution {
  key: string;
  value: number;
  weight: number;
  weighted: number;
  /** null quando la somma pesata è zero. */
  share: number | null;
}

export interface Contributions {
  model_version: string;
  /** Prima del tetto del cancello d'innesco: se supera il punteggio, è stato tagliato. */
  weighted_sum: number;
  items: Contribution[];
}

/** Quanto vede il radar qui e, per l'alluvione, quanto è rara la pioggia caduta (#643). */
export interface RadarCella {
  /** null fuori dalla mappa del radar. */
  affidabile: boolean | null;
  punteggio: number | null;
  visibilita: number | null;
  copertura: number | null;
  accordo: number | null;
  quota_fascio_m: number | null;
  radar_vicino: string;
  distanza_km: number;
  pioggia_mm?: number | null;
  finestra_ore?: number | null;
  /** Ogni quanti anni capita qui quella pioggia (tetto 50). */
  ritorno_anni?: number | null;
  ritorno_basso?: number | null;
  ritorno_alto?: number | null;
  anni_di_dati?: number;
}

/** La piena prevista detta in periodi di ritorno (#522). */
export interface Piena {
  /** 2, 5 o 20; null = sotto la piena da 2 anni. */
  anni: number | null;
  picco_m3s: number;
  soglie_m3s: Record<string, number>;
  /** Giorno del picco previsto (ISO), dalla corsa GloFAS di controllo. */
  giorno_picco?: string | null;
  lettura: string;
}

/** Su quanti ingredienti poggia il punteggio (#484): i dati di base non
 *  caricati in regione e i segnali del giorno non arrivati. */
export interface Completezza {
  presenti: number;
  totali: number;
  dati_mancanti: string[];
  segnali_mancanti: string[];
  lettura: string;
}

/** Un dato di base della cella. `valore` null non è zero: `stato` dice se
 *  il dato non è caricato in regione o se la cella ne è fuori. */
export interface DatoDiBase {
  id: string;
  nome: string;
  colonna: string;
  stato: "presente" | "assente_qui" | "non_caricato";
  valore: number | string | null;
  classe: string | null;
  nome_classe_en?: string | null;
  lettura: string;
  fonte: string;
  licenza: string;
  attribuzione: string | null;
  url: string | null;
  /** Solo IFFI (#669): quanto fidarsi dell'inventario nel comune della cella. */
  affidabilita?: AffidabilitaIffi | null;
}

/** Le classi ufficiali di predisposizione del comune (ispra-idrogeo, #672):
 *  quota di territorio in pericolosità frana P3+P4 e in scenario idraulico P2.
 *  Non usano la pioggia: non sono un'allerta e non entrano nel punteggio. */
export type ClassePredisposizione = "none" | "low" | "medium" | "high" | "very high";
export interface PredisposizioneIspra {
  frana: { classe: ClassePredisposizione | null; quota_pct: number | null };
  alluvione: { classe: ClassePredisposizione | null; quota_pct: number | null };
  regola: string;
}

/** Quanto fidarsi di IFFI in un'area, dalla tabella di ispra-idrogeo (#669). */
export interface AffidabilitaIffi {
  frane: number;
  frane_al_giorno: number;
  quota_modificate_dal_2021: number | null;
  lettura: string;
  lettura_en: string;
  aggiornata_al: string;
}

export interface AlertItem {
  cell_id: string;
  aoi_id: string | null;
  score: number;
  level: RiskLevel;
  computed_at: string;
  lon?: number | null;
  lat?: number | null;
  place?: string | null;
  exposure?: string | null;
  priority?: number | null;
}

export interface CellHistoryPoint {
  t: string; // ISO time
  score: number;
  level: RiskLevel;
}

/** Per-cell risk trend: observed past + forecast tail (#41). */
export interface CellHistoryResponse {
  observed: CellHistoryPoint[];
  forecast: CellHistoryPoint[];
}

export interface AlertsResponse {
  items: AlertItem[];
}

export interface HealthResponse {
  status: string;
  pool: boolean;
  cache: boolean;
}

export interface LegendClass {
  level: RiskLevel;
  lo: number;
  hi: number;
  pc_alert: "verde" | "gialla" | "arancione" | "rossa";
}

export interface CaineParams {
  alpha: number;
  beta: number;
}

/** Model card served by /api/legend — the versioned YAML weights/thresholds,
 * so the "Il modello, spiegato" page never hard-codes numbers. */
export interface ModelCard {
  weights: {
    static: number;
    meteo: number;
    seismic: number;
    fire: number;
    hydrology: number;
  };
  meteo_weights: { caine: number; api: number; soil: number };
  caine: { macroregions: Record<string, CaineParams> };
  api: { sigmoid_sigma_mm: number; baseline_fallback_mm: number };
  soil: { sigmoid_center: number; sigmoid_steepness: number };
  seismic: { tau_days: number; pga_threshold_g: number; pga_scale_g: number };
  post_fire: {
    peak_months: number;
    curve_denominator: number;
    window_months_max: number;
  };
}

export interface LegendResponse {
  classes: LegendClass[];
  model_version: string;
  // Optional for backward-compat with older backends / cached responses.
  model?: ModelCard;
}

export interface ReliabilityBin {
  lo: number;
  hi: number;
  predicted_mean: number;
  observed_freq: number;
  count: number;
}

/** ML calibration curve — gated: `sufficient` false until enough real events. */
export interface ReliabilityResponse {
  sufficient: boolean;
  n_positives: number;
  min_positives: number;
  bins: ReliabilityBin[];
}

export interface ShadowRegion {
  aoi_id: string;
  aoi_name: string;
  n: number;
  mean_abs_div: number;
  p95_abs_div: number;
  max_abs_div: number;
  correlation: number | null;
  class_agreement: number;
}

/** Champion (V1) vs shadow challenger (ML) diagnostics — NON-authoritative. */
export interface ShadowSummaryResponse {
  since: string;
  aoi_filter: string | null;
  model_versions: string[];
  /** versione → ± semiampiezza dell'intervallo conforme al 90 % (#484). */
  forbice_q90?: Record<string, number | null>;
  total_pairs: number;
  regions: ShadowRegion[];
  truth_events: {
    cell_id: string;
    aoi_id: string;
    aoi_name: string;
    event_time: string;
    champion_score: number | null;
    ml_probability: number | null;
  }[];
}

export interface NationalRegionSummary {
  aoi_id: string;
  computed_at: string;
  cells_scored: number;
  /** `null`: nessuna cella misurata. */
  max_score: number | null;
  high_or_above: number;
  moderate: number;
}

export interface NationalTopCell {
  cell_id: string;
  aoi_id: string;
  score: number;
  level: RiskLevel;
  computed_at: string;
}

export interface NationalMlCell {
  cell_id: string;
  aoi_id: string;
  probability: number;
  level: string;
  place?: string | null;
}

/** Un blocco per pericolo dentro il report nazionale (#58). */
export interface NationalHazardBlock {
  hazard: HazardType;
  label_it: string;
  regions: NationalRegionSummary[];
  totals: {
    regions: number;
    cells: number;
    high_or_above: number;
    moderate: number;
    /** Celle senza dato: il loro zero non è calma. */
    not_measured?: number;
  };
  /** Quando è stato calcolato l'ultimo dato di **questo** pericolo: senza,
   *  la pagina mostrava un solo «aggiornato» per tutti e tre e con uno fermo
   *  da due giorni diceva una cosa falsa. `null` se non c'è nulla. */
  computed_at: string | null;
  top_cells: NationalTopCell[];
}

/** Sezione cascate del report nazionale. Le chiavi mancano quando la regola
 *  corrispondente è disattivata in `cascades.yaml`. */
export interface NationalCascades {
  post_fire_flood?: {
    window_months: number;
    cells: number;
    max_multiplier: number | null;
    months_since_fire_min: number | null;
  };
  joint_rain?: {
    min_level: RiskLevel;
    window_hours: number;
    cells: number;
    top_cells: {
      cell_id: string;
      aoi_id: string;
      score: number;
      hazards: HazardType[];
    }[];
  };
}

export interface CellMultiHazardResponse {
  scope: "cell";
  cell_id: string;
  aoi_id: string;
  worst_hazard: HazardType | null;
  worst_level: RiskLevel | null;
  hazards_at_moderate: HazardType[];
  hazards_at_high: HazardType[];
  per_hazard: {
    hazard: HazardType;
    score: number | null;
    level: RiskLevel | null;
    computed_at: string | null;
    /** `false`: il dato mancava, e il punteggio zero non vuol dire niente. */
    measured?: boolean;
  }[];
}

export interface NationalReportResponse {
  generated_at: string;
  hazard: HazardType;
  regions: NationalRegionSummary[];
  totals: {
    regions: number;
    cells: number;
    high_or_above: number;
    moderate: number;
    /** Celle senza dato: il loro zero non è calma. */
    not_measured?: number;
  };
  top_cells: NationalTopCell[];
  ml_top_cells: NationalMlCell[];
  alerts_24h: number;
  forecast_alerts_24h: number;
  hazards: NationalHazardBlock[];
  cascades: NationalCascades;
  report_it: string;
  /** Lo stesso quadro in inglese (assente su un backend precedente). */
  report_en?: string;
}

export interface ForecastAlertItem {
  aoi_id: string;
  hazard_type: HazardType;
  horizon_h: number;
  max_level: string;
  max_score: number;
  cells_alerted: number;
  summary: string | null;
  dispatched_at: string;
  /** Avviso per comune (`ALERT__LEVEL=comune`): codice e nome; `null` per regione. */
  istat_code?: string | null;
  comune?: string | null;
}

export interface ForecastAlertsResponse {
  items: ForecastAlertItem[];
}

/** Sono due calcoli diversi, e il timer li mostra tutti e due: l'allerta per
 *  regione ogni `interval_hours`, e la previsione **per cella** — quella del
 *  grafico dei comuni — una volta al giorno, dentro il job notturno. */
export interface ForecastSchedule {
  /** Il calcolo che spedisce gli avvisi è girato di recente? */
  notices_checked?: boolean;
  cells: {
    next_run_at: string | null;
    last_run_by_hazard: Record<string, string>;
    /** I pericoli senza una previsione intera: corsa mancante, fallita, o che
     *  non ha misurato tutte le regioni. */
    gaps?: string[];
    /** L'ultima corsa conclusa per pericolo, dal registro dello scheduler
     *  (#843). Un pericolo assente non ha corse negli ultimi tre giorni.
     *  Facoltativo: un backend più vecchio non lo manda. */
    runs_by_hazard?: Record<
      string,
      {
        state: "rows" | "empty" | "failed";
        started_at: string;
        finished_at: string | null;
        cells: number | null;
        last_ok_at: string | null;
      }
    >;
  };
  interval_hours: number;
  horizon_hours: number;
  /** `null` = il worker non l'ha pubblicato: «non lo so», non «subito». */
  next_run_at: string | null;
  running_since: string | null;
  last_run: {
    started_at: string;
    finished_at: string | null;
    status: string;
    duration_s: number | null;
  } | null;
}

// --- Stato dei job (mirror src/limen/api/schemas.py, #75) ---
export interface SweepStatus {
  started_at: string;
  finished_at: string | null;
  status: string;
  duration_s: number | null;
}

export interface JobRunStatus {
  aoi_id: string;
  last_assessed_at: string | null;
  duration_s: number | null;
  status: string;
  cells: number | null;
}

export interface JobStatusResponse {
  sweep: SweepStatus | null;
  per_aoi: JobRunStatus[];
}

/** Token e richieste di un giorno (`YYYY-MM-DD`) o di un modello. */
export interface ConsumoLlm {
  chiave: string;
  richieste: number;
  input_tokens: number;
  output_tokens: number;
}

/** `GET /api/status/llm`: i token del mese, e se il tetto di spesa ha messo
 *  in pausa l'AI. Nessun importo: la spesa non è pubblica. */
export interface LlmStatusResponse {
  mese: string;
  in_pausa: boolean;
  ripresa: string | null;
  richieste: number;
  input_tokens: number;
  output_tokens: number;
  per_giorno: ConsumoLlm[];
  per_modello: ConsumoLlm[];
  /** Testi delle regioni nelle ultime 24 h e quanti di ripiego (#488). */
  testi_24h?: number;
  ripiego_24h?: number;
  ultimo_testo_ai?: string | null;
}

/** `GET /api/cell/{id}/rain-outlook` (#159): `outlook` nullo se la fonte
 *  meteo non risponde — «non lo so», non «niente pioggia». */
export interface CellRainOutlookResponse {
  cell_id: string;
  hours: number;
  outlook: { total_mm: number; peak_mmh: number } | null;
}

/** `GET /api/cell/{id}/fwi-normale`: `normale` nullo finché la climatologia
 *  di quel punto non è calcolata — «non lo so», non «nella norma». */
export interface FwiNormale {
  percentile: number;
  mediana: number;
  p90: number;
  giorni: number;
  anni: [number, number];
}

export interface CellFwiNormaleResponse {
  cell_id: string;
  normale: FwiNormale | null;
}

/** Un giorno del bollettino DPC: 0 nessuna allerta, 1 gialla, 2 arancione, 3 rossa. */
export interface AllertaGiorno {
  valido: string;
  livello: number;
  idrogeologico: number;
  idraulico: number;
  temporali: number;
}

/** L'allerta ufficiale per la zona del comune: l'unica che vale. */
export interface AllertaUfficiale {
  zona: string;
  emesso: string;
  oggi: AllertaGiorno | null;
  domani: AllertaGiorno | null;
}

/** Un modello chiesto per la forbice: c'era o no, e perché no (#859).
 *  `empty` nessun valore, `gappy` ore mancanti, `stalled` corsa ferma (fuori
 *  dalla forbice anche con le ore piene), `no_response` la fonte tace. */
export interface RainModelRequested {
  id: string;
  nome: string;
  available: boolean;
  reason: "empty" | "gappy" | "stalled" | "no_response" | null;
  valid_hours: number;
}

/** `GET /api/cell/{id}/rain-models`: la pioggia a 72 ore secondo cinque
 *  modelli meteo, dal più asciutto al più piovoso. Vuoto se la fonte tace.
 *  `requested` manca nelle risposte di un'API precedente alla #859. */
export interface RainModelsResponse {
  cell_id: string;
  hours: number;
  modelli: { id: string; nome: string; mm: number }[];
  requested?: RainModelRequested[];
}

/** `GET /api/cell/{id}/susceptibility-experimental` (#815): la suscettibilità
 *  senza IFFI accanto alla S di produzione. Sperimentale, non usata nel
 *  punteggio; `model` è `null` finché la regione non ha un modello salvato. */
export interface SusceptibilityExperimentalModel {
  truth: string;
  fitted_at: string;
  score: number | null;
  percentile: number | null;
  s_percentile: number | null;
  contributions: Record<string, number | null>;
  classes: Record<string, string | null>;
  unknown: string[];
  auc: Record<string, number | null>;
}

export interface SusceptibilityExperimentalResponse {
  cell_id: string;
  aoi_id: string;
  experimental: true;
  used_in_score: false;
  s_static: number | null;
  model: SusceptibilityExperimentalModel | null;
}

/** `GET /api/aoi/{id}/spiegazione`: il testo che l'AI ha scritto per la
 *  regione. `null` finché non l'ha scritto, o se il modello non ha risposto. */
export interface SpiegazioneResponse {
  aoi_id: string;
  hazard_type: HazardType;
  spiegazione: {
    testo: string;
    modello: string;
    scritta: string;
    livello: string;
    analisi: RiskAnalysisDTO | null;
  } | null;
}

/** `GET /api/provenienza`: chi calcola i numeri e cosa fanno oggi ML e AI. */
export interface ProvenienzaResponse {
  motore: string;
  /** Lo sfidante dello shadow (`ml`, `regional`…); null fuori dallo shadow. */
  sfidante: string | null;
  sfidante_ml_attivo: boolean;
  meteo_modello: string;
  correttore_pioggia: {
    stato: string;
    nodi_raccolti: number;
    nodi_obiettivo: number;
  };
  spiegazioni_modello: string | null;
  /** Licenza e citazione del mosaico PAI in uso (#670); assente su un'API più vecchia. */
  pai_frana?: { licenza: string; attribuzione: string | null };
  /** Il modello meteo che ha risposto davvero all'ultimo sweep (#859); assente su un'API più vecchia. */
  weather_sweep?: WeatherSweep;
}

/** Perché lo sweep ha saltato un modello della catena (#859). */
export type WeatherSkipReason = "stalled_run" | "empty" | "stale_data";

/** Il meteo dell'ultima corsa dello sweep per una regione e un pericolo. */
export interface WeatherSweepRegion {
  aoi_id: string;
  hazard: string | null;
  at: string | null;
  /** Il modello che ha risposto; null = catena esaurita, pioggia non misurata. */
  model: string | null;
  primary: string | null;
  /** Il primario è stato saltato e ha risposto un altro modello. */
  fallback: boolean;
  measured: boolean;
  skipped: { model: string; reason: WeatherSkipReason | string }[];
}

export interface WeatherSweep {
  models: string[];
  fallback: boolean;
  unmeasured: number;
  regions: WeatherSweepRegion[];
}

/** `GET /api/regioni`: una regione nella pagina «Regioni da monitorare».
 *  L'ordine lo decidono i numeri; `spiegazioni` è il testo dell'AI. */
export interface RegioneMonitorata {
  aoi_id: string;
  nome: string;
  lon: number;
  lat: number;
  geom: GeoJSON.Geometry;
  peggiore: {
    hazard: HazardType;
    classe: RiskLevel;
    score: number;
    previsto: boolean;
    rango: number;
  } | null;
  pericoli: Partial<
    Record<
      HazardType,
      { alte: number; moderate: number; max_score: number; classe: RiskLevel }
    >
  >;
  previsto: Partial<
    Record<HazardType, { score: number; classe: RiskLevel; target_at: string }>
  >;
  comuni: {
    istat_code: string;
    nome: string;
    hazard: HazardType;
    score: number;
    celle_alte: number;
  }[];
  allerta: { oggi: number | null; domani: number | null } | null;
  spiegazioni: Partial<
    Record<
      HazardType,
      SpiegazioneRegione & {
        /** La traduzione, controllata sui numeri, se c'è (migrazione 073). */
        traduzioni?: Partial<Record<"en", SpiegazioneRegione>>;
      }
    >
  >;
}

export interface SpiegazioneRegione {
  testo: string;
  modello: string;
  scritta: string;
  livello: string;
  analisi: RiskAnalysisDTO | null;
}

export interface RegioniResponse {
  regioni: RegioneMonitorata[];
}

/** POST /api/contributi — il modulo dell'esperto sotto la cella: parte per mail, non si salva. */
export type TipoContributo =
  | "frana_non_censita"
  | "valutazione"
  | "pesi_soglie"
  | "mitigazione"
  | "altro";

export interface ContributoRichiesta {
  cell_id: string;
  hazard: HazardType | null;
  tipo: TipoContributo;
  testo: string;
  fonte_url: string | null;
  nome: string | null;
  email: string;
  affiliazione: string | null;
  linkedin_url: string | null;
  consenso: true;
  compilato_in_ms: number;
  sito_web: string;
}

export interface ContributoRisposta {
  ricevuto: boolean;
}

/** I tipi di sensore che un cittadino può registrare (#253). */
export type TipoSensore = "pluviometro" | "umidita_suolo";

export interface RegistrazioneSensoriStato {
  aperta: boolean;
  /** Falso se l'installazione non ha un indirizzo pubblico (#517). */
  indirizzo_pubblico: boolean;
}

export type CollegamentoSensore = "certificato" | "lorawan";

export interface RegistrazioneSensoreRichiesta {
  tipo: TipoSensore;
  lat: number;
  lon: number;
  modo: CollegamentoSensore;
  /** Solo con un certificato: il CN è l'id del dispositivo. */
  csr?: string;
  /** Solo LoRaWAN (#266): niente CSR, l'id si scrive a mano. */
  device_id?: string;
  dev_eui?: string;
  ttn_applicazione?: string;
  email: string;
  note: string | null;
  /** Base64 di un JPEG o PNG, senza il prefisso `data:`. */
  foto: string | null;
  licenza: "CC-BY-4.0";
  regole_sicurezza: true;
  informativa: true;
  compilato_in_ms: number;
  sito_web: string;
}

export interface RegistrazioneSensoreRisposta {
  ricevuta: boolean;
}

// ---------------------------------------------------------------------------
// Installazione guidata (#404, epic #409) — `GET /api/installazione/stato`
// ---------------------------------------------------------------------------
export type StatoDownload = "in_coda" | "in_corso" | "fatto" | "errore";
export type LivelloDato = "essenziale" | "consigliato" | "avanzato";

export interface DownloadDato {
  stato: StatoDownload;
  byte_fatti: number;
  byte_totali: number | null;
  aggiornato_il: string;
  errore: string | null;
}

export interface VoceDato {
  id: string;
  nome: string;
  a_cosa_serve: string;
  pericoli: HazardType[];
  livello: LivelloDato;
  fonte: string;
  url: string | null;
  licenza: string;
  attribuzione: string | null;
  peso_gb: number;
  deriva_da: string | null;
  /** «veri»: `copertura` conta le celle a vero (es. vicinanza ad abitati), non quelle coperte. */
  conta?: "valori" | "veri" | "righe";
  copertura: number;
  /** Le regioni seminate dove il dato manca (solo per i dati per cella). */
  regioni_senza: string[];
  /** Regioni con il dato presente ma quasi tutto a zero: da verificare (#467). */
  regioni_da_verificare?: string[];
  download: DownloadDato | null;
}

export interface PericoloPronto {
  pericolo: HazardType;
  pronto: boolean;
  mancano: string[];
}

/** Una regione del seme, monitorata (`celle` > 0) o da aggiungere (#407). */
export interface RegioneInstallazione {
  id: string;
  nome: string;
  celle: number;
  semina: DownloadDato | null;
}

export interface InstallazioneStato {
  celle_totali: number;
  regioni: number;
  elenco_regioni: RegioneInstallazione[];
  pericoli: PericoloPronto[];
  voci: VoceDato[];
  elaborazione: DownloadDato | null;
  azioni_abilitate: boolean;
}

export interface RispostaDownload {
  accodate: string[];
  gia_in_corso: string[];
}

// --- Salute, dopo l'installazione (#408) ---
export interface FonteSalute {
  id: string;
  nome: string;
  pericoli: HazardType[];
  ultimo_ok: string | null;
  ultimo_errore: string | null;
  errore: string | null;
  in_errore: boolean;
}

export interface NonMisurate {
  pericolo: HazardType;
  celle: number;
  totali: number;
  cause: string[];
}

export interface DiscoSalute {
  nome: string;
  libero_gb: number;
  totale_gb: number;
}

export type StatoPasso = "ok" | "avviso" | "errore" | "saltato" | "in_corso";

export interface PassoSalute {
  nome: string;
  stato: StatoPasso;
  finito_il: string | null;
  nota: string | null;
}

export interface SaluteStato {
  fonti: FonteSalute[];
  openmeteo: "locale" | "pubblica";
  glofas_in_pausa_fino: string | null;
  non_misurate: NonMisurate[];
  dischi: DiscoSalute[];
  db_gb: number | null;
  battito: string | null;
  backup: PassoSalute | null;
  notturno: PassoSalute[];
}

// --- Salute delle sorgenti (#842): `GET /api/sources/health` ---
export interface UnmeasuredCount {
  unmeasured: number;
  total: number;
}

export interface SourceFeed {
  hazard: HazardType;
  /** La componente nel breakdown del pericolo (`M`, `pluvial`, `fwi`, …). */
  component: string;
  decides_measured: boolean;
  likely_cause: boolean;
  /** Solo quando la fonte è una causa probabile: `null` non vuol dire zero. */
  cells: UnmeasuredCount | null;
  municipalities: UnmeasuredCount | null;
}

/** `stale`: l'ultimo dato è più vecchio della cadenza attesa per la tolleranza. */
export type SourceStatus = "ok" | "stale" | "error" | "unknown";

export interface SourceHealth {
  id: string;
  name: string;
  static: boolean;
  status: SourceStatus;
  last_ok: string | null;
  last_error: string | null;
  error: string | null;
  http_status: number | null;
  /** `null`: nessuna cadenza fissa, la fonte non va mai in ritardo. */
  cadence_minutes?: number | null;
  stale_after_minutes?: number | null;
  feeds: SourceFeed[];
}

export interface HazardCoverage {
  hazard: HazardType;
  cells: UnmeasuredCount;
  municipalities: UnmeasuredCount | null;
  likely_causes: string[];
}

/** Un consumatore del meteo nell'ultimo canary notturno (#862). */
export interface CanaryConsumer {
  probe: string;
  consumer: string;
  required: boolean;
  /** `unknown`: il canary non ha registrato l'esito; mai «ok» per difetto. */
  status: "ok" | "failing" | "unknown";
}

export interface CanaryConsumers {
  checked_at: string | null;
  status: string;
  consumers: CanaryConsumer[];
}

export interface SourcesHealthResponse {
  /** La regione (`aoi_id`) dei conteggi; `null` = tutta l'Italia. */
  region?: string | null;
  sources: SourceHealth[];
  coverage: HazardCoverage[];
  /** `null`: il canary meteo non ha ancora girato. */
  weather_consumers?: CanaryConsumers | null;
}

/** Un giorno (ora italiana) dello storico di una fonte (#848, migrazione 134). */
export interface SourceHealthDay {
  day: string;
  /** Battiti del worker con almeno un successo / un errore, non chiamate. */
  ok: number;
  errors: number;
}

/** `/api/sources/health/{source}/history`: un giorno per elemento, dal più
 * vecchio a oggi, anche senza chiamate; gli errori recenti dal più nuovo. */
export interface SourceHealthHistoryResponse {
  source: string;
  days: SourceHealthDay[];
  recent_errors: {
    at: string;
    http_status: number | null;
    detail: string | null;
  }[];
}

/** Il bot Telegram delle iscrizioni per comune (#838): `/api/notifications/telegram`. */
export interface TelegramCommand {
  command: string;
  usage: string;
  description_it: string;
  description_en: string;
}

export interface TelegramMessageKind {
  kind: "alert" | "forecast" | "daily_summary";
  /** `null`: arriva a ogni iscritto senza chiederlo. */
  command: string | null;
  description_it: string;
  description_en: string;
}

export interface TelegramNotificationsResponse {
  configured: boolean;
  bot_username: string | null;
  bot_url: string | null;
  max_municipalities: number;
  commands: TelegramCommand[];
  messages: TelegramMessageKind[];
}

/** Il catalogo dei livelli (#844): `/api/layers/coverage`. */
export interface StaticLayerCoverage {
  id: string;
  name: string;
  purpose: string;
  hazards: HazardType[];
  level: "essenziale" | "consigliato" | "avanzato";
  /** Assente nelle fotografie prima del 28/12/2026. */
  in_score?: boolean;
  source: string;
  url: string | null;
  licence: string;
  attribution: string | null;
  /** `cells`: celle con un valore; `flags`: celle a `true`; `rows`: righe. */
  counted: "cells" | "flags" | "rows";
  /** `null` = copertura illeggibile, non «non caricato». */
  loaded: number | null;
  regions_missing: number | null;
}

export interface HazardLayerFreshness {
  hazard: HazardType;
  assessed_cells: number;
  unmeasured_cells: number;
  last_assessed_at: string | null;
  last_forecast_at: string | null;
}

export interface LayersCoverageResponse {
  generated_at: string;
  total_cells: number | null;
  regions: number | null;
  static: StaticLayerCoverage[];
  hazards: HazardLayerFreshness[];
}

/** La copertura dei dati di un comune (#848): `/api/layers/coverage?istat=`. */
export interface ComuneLayerCoverage {
  id: string;
  name: string;
  hazards: HazardType[];
  level: "essenziale" | "consigliato" | "avanzato";
  source: string;
  /** Quota 0–1 delle celle del comune; `null` = non so, mai 0. */
  coverage: number | null;
  version: string | null;
  loaded_at: string | null;
}

export interface ComuneLayersCoverageResponse {
  generated_at: string;
  istat_code: string;
  name: string | null;
  aoi_id: string | null;
  cells: number | null;
  layers: ComuneLayerCoverage[];
}

/** Il laboratorio degli esperimenti (#834): `/api/lab/esperimenti`. */
export type StatoEsperimento = "in_coda" | "in_corso" | "finito" | "fallito" | "annullato";

export interface MetrichePerComune {
  eventi: number;
  finestra_ore: number;
  colti_classe: number;
  carico_classe: number;
  carico_massimo: number;
  obiettivo: number;
  soglia_carico: number;
  colti_carico: number;
  carico_effettivo: number;
  mancati: number;
}

export interface MetricheEsperimento {
  aoi: string;
  inizio: string;
  fine: string;
  motore: string;
  configurazione: string;
  celle: number;
  per_cella: {
    eventi: number;
    colti: number;
    hit_rate: number;
    far: number;
    anticipo_medio_ore: number;
    quota_celle_in_allerta: number;
  };
  per_comune: MetrichePerComune | null;
}

export interface AvanzamentoEsperimento {
  fase?: string;
  aoi?: string;
  ore_fatte?: number;
  ore_totali?: number;
  aggiornato?: string;
}

export interface Esperimento {
  id: number;
  nome: string;
  descrizione: string;
  hazard_type: string | null;
  comando: string;
  parametri: Record<string, string>;
  argomenti: string[];
  issue: number | null;
  stato: StatoEsperimento;
  priorita: number;
  creato_at: string;
  iniziato_at: string | null;
  finito_at: string | null;
  avanzamento: AvanzamentoEsperimento | null;
  metriche: MetricheEsperimento | null;
  provenienza: { commit?: string; versioni?: Record<string, string> } | null;
  errore: string | null;
  decisione: "GO" | "NO-GO" | "INCONCLUSIVE" | null;
  decisione_nota: string | null;
  decisione_at: string | null;
  report: string | null;
}

export interface EsperimentiResponse {
  esperimenti: Esperimento[];
}

/** Una misura del programma del laboratorio: diventa un esperimento con lo stesso nome. */
export interface CorsaProgramma {
  nome: string;
  comando: string;
  parametri: Record<string, string>;
  argomenti: string[];
  pericolo: string | null;
  priorita: number;
  descrizione: string;
}

/** Un'issue di misura: le sue corse, o perché oggi non ne ha. */
export interface IssueProgramma {
  numero: number;
  titolo: string;
  pericolo: string | null;
  bloccata: string | null;
  corse: CorsaProgramma[];
}

export interface ProgrammaLab {
  issue: IssueProgramma[];
}

/** Benchmark e auto-tuning del laboratorio (#826, #866): `/api/lab/benchmark`, `/calibrazioni`, `/applicazioni`. */
export interface IntervalloLab {
  stima: number | null;
  basso: number | null;
  alto: number | null;
}

export interface ValutazioneBenchmark {
  soglia: number | null;
  eventi: number;
  verificabili: number;
  verificabili_con_anticipo?: number;
  colti: number;
  colti_certi?: number;
  colti_incerti?: number;
  recall: number | null;
  carico: number | null;
  far: number | null;
  pr_auc: number | null;
  comuni_giorno: number;
}

export interface LetturaMotore {
  soglia_calibrata: number | null;
  carico_in_calibrazione: number | null;
  a_carico: ValutazioneBenchmark | null;
  recall_a_carico: IntervalloLab;
  recall_certa_a_carico?: IntervalloLab;
  pubblica: ValutazioneBenchmark | null;
  note: string[];
}

export type GateOutcome = "GO" | "NO_GO" | "INDETERMINATE";

export interface MetricheBenchmark {
  pericolo: string;
  motori: Record<string, LetturaMotore>;
  confronti: Record<
    string,
    { differenza: IntervalloLab; non_regredisce: boolean | null }
  >;
  /** Il gate dello sfidante (#873): GO solo se tutti i controlli passano. */
  gate?: Record<string, { outcome: GateOutcome; reasons: string[] }>;
}

export interface BenchmarkLab {
  id: number;
  nome: string;
  pericolo: string | null;
  stato: StatoEsperimento;
  finito_at: string | null;
  decisione: string | null;
  metriche: MetricheBenchmark | null;
}

export interface CalibrazionePericolo {
  model_version: string | null;
  sha256_yaml: string;
  parametri: Record<string, unknown>;
}

/** Una versione di parametri del laboratorio (#880). */
export interface ApplicazioneLab {
  id: number;
  hazard: string;
  kind: string;
  params: Record<string, unknown>;
  params_sha256: string;
  status: "proposed" | "rejected" | "active" | "retired" | "rolled_back";
  source_experiment_id: number | null;
  gate: { outcome?: string } | null;
  previous_id: number | null;
  created_at: string;
  activated_at: string | null;
  ended_at: string | null;
}

/** Una decisione sul registro, anche in prova (#880). */
export interface DecisioneLab {
  id: number;
  version_id: number | null;
  hazard: string;
  kind: string;
  action: string;
  dry_run: boolean;
  actor: string;
  reasons: string[];
  at: string;
}

export interface ApplicazioniLab {
  apply?: boolean;
  applicazioni: ApplicazioneLab[];
  audit?: DecisioneLab[];
  /** Quale allerta è pubblica (`ALERT__LEVEL`): la nota dice cosa cambia una versione attiva. */
  alert_level?: "cell" | "comune";
  nota?: string;
}

// --- Laboratorio, stato e storia (#879): `GET /api/lab/stato`, `/api/lab/storia` ---
export interface CorsaLab {
  id: number;
  name: string;
  issue: number | null;
  hazard: string | null;
  command: string;
  state: StatoEsperimento;
  priority: number;
  /** Il numero dell'ultimo tentativo; 0 = mai partita. */
  attempt: number;
  runner: string | null;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  heartbeat_at: string | null;
  waiting_s: number | null;
  duration_s: number | null;
  heartbeat_age_s: number | null;
  /** Fra 0 e 1; null = l'avanzamento non è noto, non «zero». */
  progress: number | null;
  stage: string | null;
  requires: string[];
  fingerprint: string | null;
  identity: string | null;
  /** Le risorse registrate dell'ultimo tentativo (`picco_gb`, …); null = non registrate. */
  resources: Record<string, number | string | null> | null;
  exit_code: number | null;
  error: string | null;
  over_timeout: boolean;
  stale_heartbeat: boolean;
}

export type CodiceAllarmeLab = "over_timeout" | "stale_heartbeat" | "queue_idle";

export interface AllarmeLab {
  code: CodiceAllarmeLab;
  run?: number;
  name?: string;
  queued?: number;
  seconds: number | null;
  limit_s: number;
}

export interface SaluteLab {
  /** `unknown`: il laboratorio non ha mai corso — non vuol dire «ok». */
  state: "ok" | "alert" | "unknown";
  last_heartbeat_at: string | null;
  last_started_at: string | null;
  last_finished_at: string | null;
  last_activity_at: string | null;
  idle_s: number | null;
  running: number;
  queued: number;
  failed_24h: number;
  lease_s: number;
  timeout_s: number;
  alerts: AllarmeLab[];
}

export interface BudgetProponenteLab {
  proposed: number;
  proposed_cap: number;
  proposals_left: number;
  enqueued: number;
  enqueued_cap: number;
  enqueue_left: number;
}

export interface SessionePlannerLab {
  id: number;
  hazard: string;
  proposer: "model" | "baseline";
  model: string | null;
  outcome: "ok" | "fallback" | "call_error" | "skipped";
  requests: number;
  registered: number;
  enqueued: number;
  /** Errori pubblici e conti del broker: `over_cap:N`, `duplicates:N`, `rejected:N`. */
  reasons: string[];
  recorded_at: string;
}

export interface PropostaLab {
  id: number;
  hazard: string;
  name: string;
  command: string;
  state: "proposta" | "rifiutata" | "accettata";
  source: string | null;
  proposer: "model" | "baseline";
  hypothesis: string | null;
  evidence: string[];
  reasons: string[];
  experiment_id: number | null;
  decided_by: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface PlannerLab {
  day: string;
  mode: "propose_only" | "enqueue";
  caps: { max_proposals_per_day: number; max_enqueued_per_day: number };
  budget: { model: BudgetProponenteLab; baseline: BudgetProponenteLab };
  sessions: SessionePlannerLab[];
  proposals: PropostaLab[];
}

export interface ControlloLab {
  paused: boolean;
  changed_at: string | null;
  changed_by: string | null;
}

export interface StatoLab {
  generated_at: string;
  /** La pausa dell'operatore (#884); assente da un'API più vecchia. */
  control?: ControlloLab;
  health: SaluteLab;
  runs: CorsaLab[];
  planner: PlannerLab;
}

export interface TentativoStoriaLab {
  attempt: number;
  state: string;
  runner: string | null;
  started_at: string | null;
  finished_at: string | null;
  commit: string | null;
  exit_code: number | null;
  error: string | null;
  metrics: Record<string, unknown> | null;
  resources: Record<string, number | string | null> | null;
  fingerprint: string | null;
}

export interface EsperimentoStoriaLab {
  id: number;
  name: string;
  description: string;
  issue: number | null;
  command: string;
  hazard: string | null;
  parameters: Record<string, string>;
  arguments: string[];
  identity: string | null;
  fingerprint: string | null;
  state: StatoEsperimento;
  created_at: string;
  finished_at: string | null;
  metrics: Record<string, unknown> | null;
  error: string | null;
  decision: "GO" | "NO-GO" | "INCONCLUSIVE" | null;
  decision_note: string | null;
  decided_at: string | null;
  attempts: TentativoStoriaLab[];
}

export interface StoriaLab {
  issue: number | null;
  impronta: string | null;
  esperimenti: EsperimentoStoriaLab[];
}

// --- Meteo (#861): `GET /api/weather/status` ---
/** `unknown` non è «ok»: manca la corsa o la fine dei dati. */
export type WeatherModelStatus = "current" | "stalled" | "empty" | "unknown";
export type WeatherEndpointId = "forecast" | "archive" | "flood" | "marine";

export interface WeatherModel {
  id: string;
  name: string;
  roles: ("operational" | "fallback" | "spread")[];
  /** Il dominio del bucket letto per la corsa. */
  domain: string | null;
  status: WeatherModelStatus;
  last_run: string | null;
  run_available: string | null;
  run_age_hours: number | null;
  /** Ultima ora con un valore sull'endpoint di previsione configurato. */
  data_until: string | null;
  stalled_since: string | null;
}

export interface WeatherEndpoint {
  id: WeatherEndpointId;
  /** Solo il tipo di host: l'URL non esce dall'API. */
  host: "own" | "public";
}

export interface WeatherSeries {
  series: string;
  known: number;
  total: number;
  ok: boolean;
}

export interface WeatherConsumer {
  name: string;
  consumer: string;
  endpoint: WeatherEndpointId;
  required: boolean;
  models: string[];
  ok: boolean;
  error: string | null;
  series: WeatherSeries[];
}

export interface WeatherStatusResponse {
  checked_at: string;
  /** `null` ⇒ nessun `OPENMETEO__MODELS`: l'API sceglie da sé. */
  operational_model: string | null;
  spread_models: string[];
  /** I ripieghi dello sweep dopo l'operativo, in ordine (#859). Assente
   *  nelle risposte di un'API precedente. */
  fallback_models?: string[];
  /** I modelli della forbice dalla corsa ferma, che la scheda non conta. */
  spread_excluded?: string[];
  models: WeatherModel[];
  endpoints: WeatherEndpoint[];
  consumers: WeatherConsumer[];
}

// --- Atlante degli eventi (#845) --------------------------------------------

export type AtlasOutcome = "ahead" | "same_time" | "missed" | "not_verifiable";

export interface AtlasSource {
  kind: "press" | "authority" | "other";
  label: string;
  title: string | null;
  url: string | null;
  licence: string | null;
}

/** L'anticipo sopra il fondo; un intervallo se l'ora dell'evento è incerta. */
export interface AtlasLead {
  hours: number;
  min_hours: number;
  max_hours: number;
  class: string;
}

/** La causa deterministica della failure intelligence (#832). */
export interface AtlasDiagnosis {
  kind: "missed" | "hit" | "not_verifiable" | "alert_without_event";
  cause: string;
  target: string | null;
  gap: number | null;
  trigger_name: string | null;
  trigger: number | null;
  trigger_needed: number | null;
  predisposition: number | null;
  flags: string[];
}

export interface AtlasEvent {
  id: string;
  hazard: HazardType;
  outcome: AtlasOutcome;
  event_at: string;
  /** ITALICA: T1 l'ora, T2 la mezza giornata, T3 la giornata. */
  time_precision: string | null;
  place: string;
  region: string | null;
  municipalities: string[];
  lon: number | null;
  lat: number | null;
  /** ITALICA: P0/P1 il punto, P10 il comune, P100 più comuni. */
  place_precision: string | null;
  sources: AtlasSource[];
  background: string | null;
  forecast_max: string | null;
  lead: AtlasLead | null;
  diagnosis: AtlasDiagnosis;
  /** Qualità delle evidenze satellitari (#830): solo con una fonte satellitare. */
  eo_evidence?: AtlasEoEvidence | null;
}

/** Metadato del metro, mai del punteggio: `config/eo_quality.yaml`. */
export interface AtlasEoEvidence {
  sources: string[];
  source: string;
  sensor: string | null;
  sensor_type: string | null;
  same_image_s1: boolean | null;
  lag_hours: number | null;
  cloud_cover: number | null;
  coverage: number | null;
  resolution_m: number | null;
  resolution_ratio: number | null;
  confidence: string | null;
  flags: string[];
  score: number;
  max_score: number;
  quality_class: "high" | "medium" | "low";
}

export interface AtlasAlert {
  id: string;
  hazard: HazardType;
  istat: string;
  municipality: string | null;
  day: string;
  dispatched_at: string;
  level: string;
  score: number;
  lon: number | null;
  lat: number | null;
  diagnosis: AtlasDiagnosis;
}

export interface AtlasCounts {
  hazard: HazardType;
  events: number;
  ahead: number;
  same_time: number;
  missed: number;
  not_verifiable: number;
  alerts_without_event: number;
}

export interface EventsAtlasResponse {
  generated_at: string;
  events_from: string;
  alerts_from: string;
  alerts_to: string;
  counts: AtlasCounts[];
  events: AtlasEvent[];
  alerts_without_event: AtlasAlert[];
}

// --- Osservatorio scientifico (#834) -------------------------------------

/** Una quota con il suo denominatore; `value` null = non misurato, mai zero. */
export interface QuotaOss {
  value: number | null;
  numerator: number | null;
  denominator: number | null;
}

/** Il tasso di base, con la sua definizione: un hit rate senza è illeggibile. */
export interface TassoBaseOss extends QuotaOss {
  definition: "background_moderate" | "alert_load" | "season_base_rate";
}

export interface IntervalloOss {
  estimate: number | null;
  low: number;
  high: number;
}

export interface PeriodoOss {
  from: string | null;
  to: string | null;
  days?: number | null;
}

export interface LiveOss {
  source: "verifiche";
  unit: "event";
  period: PeriodoOss;
  events: number;
  unverifiable: number;
  hit_rate: QuotaOss;
  base_rate: TassoBaseOss;
  lift: number | null;
  anticipated: QuotaOss;
  missed: number;
  far: null;
  alert_load: null;
  lead_time: { kind: "median_hours"; value: number | null; n: number };
  interval: null;
}

export interface LetturaOss {
  threshold: number | null;
  events: number | null;
  hit_rate: QuotaOss;
  hit_rate_lead: QuotaOss;
  base_rate: TassoBaseOss;
  lift: number | null;
  alert_load: QuotaOss;
  far: QuotaOss;
  precision: number | null;
  pr_auc: number | null;
  lead_time: {
    kind: "caught_by_days";
    denominator: number | null;
    days: Record<string, number | null>;
  };
}

export interface MotoreOss {
  engine: string;
  role: "champion" | "challenger";
  at_fixed_load: LetturaOss | null;
  at_public_thresholds: LetturaOss | null;
  interval_hit_rate: IntervalloOss | null;
  interval_hit_rate_lead: IntervalloOss | null;
  interval_public_hit_rate: IntervalloOss | null;
  gate: { outcome: string | null; reasons: string[] } | null;
  difference: IntervalloOss | null;
  non_regression: boolean | null;
}

export interface BenchmarkOss {
  source: "benchmark";
  unit: "comune_day";
  experiment_id: number;
  name: string;
  finished_at: string | null;
  test_period: PeriodoOss | null;
  calibration_period: PeriodoOss | null;
  manifest: string | null;
  champion: string | null;
  engines: MotoreOss[];
  decision: string | null;
  decision_note: string | null;
}

export interface BacktestOss {
  source: "backtest";
  unit: "cell";
  experiment_id: number;
  name: string;
  command: string;
  aoi: string | null;
  finished_at: string | null;
  period: PeriodoOss;
  events: number | null;
  hit_rate: QuotaOss;
  base_rate: TassoBaseOss;
  lift: number | null;
  far: QuotaOss;
  alert_load: QuotaOss | null;
  lead_time: { kind: "mean_hours"; value: number | null };
  interval: null;
  decision: string | null;
  decision_note: string | null;
}

export interface PericoloOss {
  hazard: string;
  live: LiveOss | null;
  benchmark: BenchmarkOss | null;
  backtest: BacktestOss | null;
}

export interface EsperimentoOss {
  id: number;
  name: string;
  hazard: string | null;
  command: string;
  issue: number | null;
  status: string;
  finished_at: string | null;
  metric: { key: string; value: number } | null;
  decision: string | null;
  decision_note: string | null;
  decision_at: string | null;
  commit: string | null;
  report_url: string | null;
}

export interface Osservatorio {
  generated_at: string;
  degraded: string[];
  champion: { engine: string; mode: string; promotion: "operator" };
  hazards: PericoloOss[];
  experiments: EsperimentoOss[];
}

export type SatelliteKind = "optical" | "radar";
export type SatelliteMoment = "before" | "after";
/** Ciò che si guarda di un insieme: una foto o l'acqua vista (solo «dopo»). */
export type SatelliteView = SatelliteKind | "water";

/** L'acqua vista da Copernicus GFM dopo l'evento. */
export interface SatelliteWater {
  status: "observed" | "not_observable" | "no_pass" | "not_yet" | "failed";
  /** Solo `observed` e `not_observable` hanno il file; gli altri tutto null. */
  file: string | null;
  satellite: string | null;
  acquired_at: string | null;
  hours_from_event: number | null;
  /** Limite inferiore. Null: non si sa, mai «nessun allagamento». */
  flood_km2: number | null;
  permanent_km2: number | null;
  observable_pct: number | null;
  attribution: string | null;
}

/** Una foto Sentinel di un'area (`GET /api/satellite/images`). */
export interface SatelliteImage {
  kind: SatelliteKind;
  moment: SatelliteMoment;
  /** Null: l'immagine non c'è, e `missing_reason` dice perché. */
  file: string | null;
  satellite: string | null;
  acquired_at: string | null;
  cloud_pct: number | null;
  hours_from_event: number | null;
  missing_reason: "cloudy" | "no_pass" | "not_yet" | "failed" | null;
}

export interface SatelliteSet {
  id: string;
  istat_code: string;
  name: string;
  aoi_id: string;
  hazard: HazardType;
  event_at: string;
  created_at: string;
  /** Ovest, sud, est, nord in gradi. */
  bounds: [number, number, number, number];
  attribution: string;
  images: SatelliteImage[];
  /** Assente o null: non cercata. */
  water?: SatelliteWater | null;
}

export interface SatelliteImagesResponse {
  /** False: l'archivio non si è potuto leggere, non «nessuna immagine». */
  available: boolean;
  sets: SatelliteSet[];
}
