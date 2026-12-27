"""Pydantic v2 request/response schemas for the API layer.

Kept small on purpose — the heavy DTOs (RiskScore, breakdowns,
MonitoringContext, AggregateAssessment) already live in
:mod:`limen.core.models` and are reused verbatim.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from limen.config.catalogo_dati import Livello
from limen.core.affidabilita_iffi import AffidabilitaIffi
from limen.core.cell_explain import Contributions
from limen.core.dati_di_base import Completezza, DatoDiBase
from limen.core.models.context import (
    CellRiskRecord,
    RiskAnalysisDTO,
)
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.repos.dati_download_repo import Stato as StatoDownload


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = "ok"
    pool: bool
    cache: bool


class ReadinessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    pool: bool
    migrations: bool
    detail: str | None = None


class AoiSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str | None = None
    kind: str | None = None


class AoiListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AoiSummary]


class LatestAssessmentResponse(BaseModel):
    """Latest persisted assessment summary for an AOI."""

    model_config = ConfigDict(extra="forbid")

    aoi_id: str
    hazard_type: HazardType = DEFAULT_HAZARD
    horizon: str
    pipeline_version: str
    computed_at: datetime
    cells: list[CellRiskRecord]
    cells_high_or_above: int
    cells_by_level: dict[str, int]
    briefing_it: str | None = None
    #: True quando ``briefing_it`` è il testo deterministico e non quello del
    #: modello narrativo (#78): lo sweep orario non chiama più l'LLM, il
    #: briefing arriva dopo. Senza questo flag la SPA presenterebbe un
    #: segnaposto come se fosse l'analisi.
    briefing_is_fallback: bool = False
    #: Il nome del modello sul gateway che ha scritto ``briefing_it``
    #: (``quality-cloud`` = Claude), e quando. ``None`` quando il testo è
    #: deterministico: la SPA dice chi ha scritto cosa.
    briefing_model: str | None = None
    briefing_written_at: datetime | None = None
    analysis: RiskAnalysisDTO | None = None
    #: La spiegazione in inglese (migrazione 073): la traduzione di
    #: ``briefing_it``, controllata sui numeri, oppure il testo deterministico
    #: inglese con ``briefing_en_is_fallback``. ``analysis_en`` ha le anomalie
    #: tradotte; il resto dell'analisi è identico.
    briefing_en: str | None = None
    briefing_en_is_fallback: bool = False
    analysis_en: RiskAnalysisDTO | None = None


class PienaOut(BaseModel):
    """La piena prevista detta in periodi di ritorno (#522)."""

    model_config = ConfigDict(extra="forbid")

    #: 2, 5 o 20; None = sotto la piena da 2 anni.
    anni: int | None
    picco_m3s: float
    soglie_m3s: dict[int, float]
    #: Il giorno del picco previsto (corsa GloFAS di controllo); None se ignoto.
    giorno_picco: date | None = None
    lettura: str


class AffidabilitaOut(BaseModel):
    """Quanto fidarsi del punteggio della cella (#828): qualità del dato, non pericolo.

    Metadato: non entra nel punteggio. ``measured`` falso = l'innesco non è
    arrivato, e allora ``score`` è ``None``, non zero.
    """

    model_config = ConfigDict(extra="forbid")

    measured: bool
    score: float | None
    level: str
    reasons: list[str]


class RadarOut(BaseModel):
    """Il radar DPC visto dalla cella (#643): affidabilità e rarità della pioggia caduta.

    Un'etichetta, non entra nel punteggio. Sotto ``affidabile`` falso uno zero
    del radar non vuol dire «asciutto».
    """

    model_config = ConfigDict(extra="forbid")

    affidabile: bool | None
    punteggio: float | None
    visibilita: float | None
    copertura: float | None
    accordo: float | None
    quota_fascio_m: float | None
    radar_vicino: str
    distanza_km: float
    pioggia_mm: float | None = None
    finestra_ore: int | None = None
    #: Ogni quanti anni capita qui quella pioggia (tetto 50), con l'intervallo al 90 %.
    ritorno_anni: float | None = None
    ritorno_basso: float | None = None
    ritorno_alto: float | None = None
    anni_di_dati: int = 0


class TemporaleOut(BaseModel):
    """Un temporale dell'ultimo SRI (#643): macchia di pioggia sopra ``soglia_mmh``."""

    model_config = ConfigDict(extra="forbid")

    osservato_at: datetime
    n: int
    soglia_mmh: float
    lon: float
    lat: float
    area_km2: float
    picco_mmh: float
    media_mmh: float
    picco_lon: float
    picco_lat: float
    bbox: tuple[float, float, float, float]
    #: None = il moto non si è trovato, non «fermo».
    velocita_kmh: float | None
    direzione_gradi: float | None


class TemporaliResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    osservato_at: datetime | None
    temporali: list[TemporaleOut]


class CellBreakdownResponse(BaseModel):
    """Per-cell breakdown of the latest scoring run."""

    model_config = ConfigDict(extra="forbid")

    cell_id: str
    hazard_type: HazardType = DEFAULT_HAZARD
    computed_at: datetime
    score: float
    level: str
    horizon: str
    pipeline_version: str
    factors: dict[str, object]
    explanation: dict[str, object]
    #: Falso quando il segnale dinamico richiesto da questo pericolo non è
    #: arrivato: il punteggio è zero per assenza di misura, non per quiete
    #: (#143). È il posto in cui la domanda nasce — chi clicca una cella
    #: grigia vuole sapere perché.
    measured: bool = True
    #: Il dato di base di ogni ingrediente, con fonte e attribuzione (#422).
    dati_di_base: list[DatoDiBase] = Field(default_factory=list)
    #: Su quanti ingredienti poggia il punteggio, a parole (#484).
    completezza: Completezza | None = None
    #: Segnali del giorno, sorgenti caricate e copertura radar, uniti con
    #: «il più debole decide» (#828). None = la riga non dice niente.
    affidabilita: AffidabilitaOut | None = None
    #: Alluvione: la piena prevista in periodi di ritorno GloFAS (#522).
    #: Un'etichetta, non entra nel punteggio. None = non si può dire.
    piena: PienaOut | None = None
    #: Quanto vede il radar qui e, per l'alluvione, quanto è rara la pioggia caduta (#643).
    radar: RadarOut | None = None
    #: Le quote dei componenti dove il motore somma (frane, #841); None per
    #: le formule moltiplicative o per una riga di un'altra versione del modello.
    contributions: Contributions | None = None


class AlertItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cell_id: str
    aoi_id: str | None = None
    hazard_type: HazardType = DEFAULT_HAZARD
    score: float
    level: str
    computed_at: datetime
    lon: float | None = None
    lat: float | None = None
    # Nome del comune (ISTAT) del centroide — leggibile per non esperti.
    place: str | None = None
    # Tag di esposizione CORINE: "abitato", "vicino abitato",
    # "infrastrutture", "infrastrutture vicine" (comma-separated).
    exposure: str | None = None
    # score x (1 + fattore esposizione) — ordina la lista operativa.
    priority: float | None = None


class AlertsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AlertItem]


class ComuneHazard(BaseModel):
    """Un pericolo dentro la riga di un comune."""

    #: La classe della **cella peggiore**. È la scelta prudente: una soglia
    #: («almeno tre celle sopra Moderato») ridurrebbe il rumore ma
    #: nasconderebbe il versante singolo sopra un abitato, che è il caso per
    #: cui questo sistema esiste. `n_cells` sta accanto a dire quanto è esteso.
    class_: str = Field(alias="class")
    score: float
    #: `punteggio per uno piu l'esposizione`: la stessa priorità che il
    #: dispacciatore degli alert usa per decidere chi viene prima.
    priority: float = 0.0
    n_cells: int
    n_alert: int
    #: Falso quando il segnale dinamico che questo pericolo richiede non è
    #: arrivato: il punteggio è zero per assenza di dato, non per quiete
    #: (#143). Chi lo mostra scrive «non misurato», non «0,00 basso».
    measured: bool = True
    #: Solo per l'alluvione: la pioggia a 72 ore più alta fra le celle del
    #: comune, la soglia sotto cui il ramo pluviale vale zero, e se la portata
    #: dei fiumi c'è. Sotto soglia il punteggio resta 0,00 per settimane, e
    #: questi tre numeri sono ciò che dice quanto manca.
    rain_mm: float | None = None
    rain_threshold_mm: float | None = None
    discharge_known: bool | None = None
    #: Solo per gli allagamenti: quante volte l'anno, nel punto della pioggia
    #: più alta, tre giorni portano almeno quei mm (ERA5 2016-2025). Contesto,
    #: non punteggio: «105 mm» a Trieste capita ogni anno, a Bari mai.
    rain_volte_anno: float | None = None
    #: Solo per l'incendio: l'FWI della cella peggiore e a che percentile cade
    #: fra i giorni dello stesso mese in quel punto (2016-2025). Le classi sono
    #: assolute, come quelle di EFFIS; questo dice se il valore è insolito per
    #: la stagione. ``fwi_percentile`` nullo = climatologia assente.
    fwi: float | None = None
    fwi_month: int | None = None
    fwi_percentile: int | None = None

    model_config = ConfigDict(populate_by_name=True)


class ComuneForecast(BaseModel):
    """Il picco previsto di un pericolo su un comune, e quando arriva."""

    class_: str = Field(alias="class")
    score: float
    #: A quale orizzonte cade il picco: +24, +48 o +72 ore.
    horizon_h: int
    #: Il momento a cui la previsione si riferisce, già composto.
    target_at: str
    priority: float = 0.0

    model_config = ConfigDict(populate_by_name=True)


class AllertaGiorno(BaseModel):
    """Un giorno del bollettino DPC per la zona del comune: 0 nessuna allerta,
    1 gialla, 2 arancione, 3 rossa."""

    valido: date
    livello: int
    idrogeologico: int
    idraulico: int
    temporali: int


class ClassePredisposizione(BaseModel):
    #: none | low | medium | high | very high; ``None``: quota non disponibile.
    classe: str | None = None
    quota_pct: float | None = None


class PredisposizioneIspra(BaseModel):
    """Le classi ufficiali di predisposizione del comune (ispra-idrogeo, #672).

    Quota del territorio in pericolosità frana P3+P4 (mosaico PAI 2024) e in
    scenario idraulico P2 (100-200 anni), in cinque passi a soglie fisse. Non
    usa la pioggia: non è un'allerta e non entra nel punteggio.
    """

    frana: ClassePredisposizione
    alluvione: ClassePredisposizione
    regola: str


class EsposizioneIspra(BaseModel):
    """Chi vive dove la mappa di pericolosità ISPRA dice frana o alluvione.

    Gli indicatori di IdroGEO per il comune (residenti del censimento 2021
    nelle aree a pericolosità frana P3+P4 del mosaico PAI 2020-2021 e
    idraulica media P2 del mosaico 2020), aggiornati una volta al mese. Dice
    quanto pesa un evento qui, non se arriverà: non entra nel punteggio.
    """

    pop_residenti: int | None = None
    pop_frana_p3p4: int | None = None
    pop_frana_p3p4_pct: float | None = None
    pop_idraulica_p2: int | None = None
    pop_idraulica_p2_pct: float | None = None
    edifici: int | None = None
    imprese: int | None = None
    aggiornato: str
    predisposizione: PredisposizioneIspra | None = None
    #: La voce di ``config/dati.yaml`` e la citazione che la licenza chiede (#666).
    dataset: str | None = None
    licenza: str | None = None
    attribuzione: str | None = None


class AllertaUfficiale(BaseModel):
    """L'allerta della Protezione Civile per la zona del comune (#155).

    Accanto al nostro numero perché è l'unica che vale: Limen affianca e non
    sostituisce l'allertamento ufficiale.
    """

    zona: str
    emesso: datetime
    oggi: AllertaGiorno | None = None
    domani: AllertaGiorno | None = None


class ComuneRisk(BaseModel):
    istat_code: str
    name: str
    aoi_id: str
    #: Il peggiore fra i pericoli, e quale: ordina la classifica e resta la
    #: forma che i consumatori a pericolo unico leggevano.
    worst_hazard: str
    worst_class: str
    max_score: float
    n_cells: int
    n_alert: int
    counts: dict[str, int]
    exposure_rank: float
    #: Il centroide, per portare la mappa sul comune al clic. Sta nella lista
    #: e non dietro una seconda richiesta: la vista lo ha già calcolato.
    lon: float
    lat: float
    #: Il numero unico: il massimo delle priorità, con l'incremento quando
    #: più di un pericolo è oltre soglia. Non è una somma — sommare i tre
    #: punteggi farebbe passare tre pericoli blandi davanti a un versante
    #: sopra la soglia alta.
    #: `None` quando **nessuno** dei pericoli è stato misurato: è l'unica
    #: risposta vera, e vale più di uno zero che si legge come "tranquillo".
    attention: float | None
    #: I tre indicatori affiancati, sempre tutti: un pericolo a zero mostra
    #: un trattino, e un trattino è una risposta — una colonna che sparisce no.
    hazards: dict[str, ComuneHazard]
    #: Il futuro, per pericolo. Un pericolo assente è **previsto sotto
    #: Moderato**, non ignoto: lo stato previsionale tiene solo le celle sopra
    #: soglia.
    forecast: dict[str, ComuneForecast] = Field(default_factory=dict)
    #: Il bollettino DPC per la zona del comune; `None` se non è ancora stato
    #: importato o il comune non cade in nessuna zona.
    allerta_ufficiale: AllertaUfficiale | None = None
    #: L'esposizione ISPRA del comune; `None` finché il passo notturno non
    #: l'ha importata, o per un comune che IdroGEO non elenca.
    esposizione_ispra: EsposizioneIspra | None = None
    #: Quanto fidarsi dell'inventario IFFI nel comune (#669), dalla tabella di
    #: ispra-idrogeo; solo nel dettaglio di un comune. Non entra nel punteggio.
    affidabilita_iffi: AffidabilitaIffi | None = None
    #: Lo stesso numero di `attention`, sul futuro e con la stessa regola:
    #: se è più alto, il comune sta salendo.
    forecast_attention: float | None = None


class ComuneListResponse(BaseModel):
    comuni: list[ComuneRisk]


class EdificioSensibile(BaseModel):
    tipo: Literal["school", "hospital", "fire_station"]
    nome: str | None
    lon: float
    lat: float
    #: `None` fuori da ogni cella: si legge «non misurato».
    cell_id: str | None


class ClasseCella(BaseModel):
    cell_id: str
    hazard: str
    level: str
    measured: bool


class EdificiSensibiliResponse(BaseModel):
    """Gli edifici di OSM (ODbL) e, in un elenco separato, le classi delle loro celle."""

    #: Falso se il dato non è mai stato caricato: non è «nessun edificio».
    disponibile: bool
    caricato: datetime | None
    licenza: str
    attribuzione: str
    #: `None` se non caricato: un elenco vuoto vuol dire «OSM non ne segna».
    edifici: list[EdificioSensibile] | None
    classi: list[ClasseCella] | None


class ComuneDetailResponse(BaseModel):
    comune: ComuneRisk
    cells: list[dict[str, object]]


# --- Stato dei job (#75) ---
class SweepStatus(BaseModel):
    """L'ultimo sweep nazionale nel suo insieme."""

    started_at: datetime
    finished_at: datetime | None = None
    status: str
    duration_s: float | None = None


class JobRunStatus(BaseModel):
    """Quando una regione è stata valutata l'ultima volta, e quanto ci è voluto."""

    aoi_id: str
    last_assessed_at: datetime | None = None
    duration_s: float | None = None
    status: str
    cells: int | None = None


class JobStatusResponse(BaseModel):
    sweep: SweepStatus | None = None
    per_aoi: list[JobRunStatus] = Field(default_factory=list)


class ConsumoLlm(BaseModel):
    """Token e richieste di un giorno o di un modello. Niente dollari: la
    spesa non è pubblica (`limen llm-spend`)."""

    chiave: str
    richieste: int
    input_tokens: int
    output_tokens: int


class LlmStatusResponse(BaseModel):
    """`GET /api/status/llm`: i token del mese, e se l'AI è in pausa."""

    mese: str
    in_pausa: bool
    ripresa: date | None = None
    richieste: int
    input_tokens: int
    output_tokens: int
    per_giorno: list[ConsumoLlm] = Field(default_factory=list)
    per_modello: list[ConsumoLlm] = Field(default_factory=list)
    #: Testi delle regioni scritti nelle ultime 24 h, e quanti di ripiego
    #: deterministico (#488): tutto ripiego vuol dire AI spenta.
    testi_24h: int = 0
    ripiego_24h: int = 0
    ultimo_testo_ai: datetime | None = None


# ---------------------------------------------------------------------------
# Installazione guidata (#403, #404, epic #409)
# ---------------------------------------------------------------------------
class DownloadDato(BaseModel):
    """A che punto è il download di una voce (tabella `dati_download`)."""

    model_config = ConfigDict(extra="forbid")

    stato: StatoDownload
    byte_fatti: int
    byte_totali: int | None
    aggiornato_il: datetime
    errore: str | None


class VoceDato(BaseModel):
    """Una voce del catalogo `config/dati.yaml`, con copertura e download."""

    model_config = ConfigDict(extra="forbid")

    id: str
    nome: str
    a_cosa_serve: str
    pericoli: list[HazardType]
    livello: Livello
    fonte: str
    url: str | None
    licenza: str
    attribuzione: str | None
    peso_gb: float
    #: L'id della voce da cui si calcola: queste non si scaricano.
    deriva_da: str | None
    #: Celle con il dato, o righe della sua tabella.
    copertura: int
    #: ``veri``: ``copertura`` conta le celle a ``true`` di una colonna booleana
    #: (es. vicinanza ad abitati), non le celle coperte (#473).
    #: ``righe``: le righe di una tabella, che non sono celle.
    conta: Literal["valori", "veri", "righe"] = "valori"
    #: Le regioni seminate dove il dato manca (solo per i dati per cella).
    regioni_senza: list[str]
    #: Regioni dove il dato c'è ma è quasi tutto a zero: da controllare (#467).
    regioni_da_verificare: list[str] = []
    download: DownloadDato | None


class PericoloPronto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pericolo: HazardType
    pronto: bool
    #: Gli id delle voci essenziali senza copertura.
    mancano: list[str]


class RegioneInstallazione(BaseModel):
    """Una regione del seme: monitorata o da aggiungere (#407)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    nome: str
    #: Le celle seminate; 0 se la regione non è monitorata.
    celle: int
    #: La semina chiesta dalla pagina; `None` se mai chiesta.
    semina: DownloadDato | None


class InstallazioneStato(BaseModel):
    """`GET /api/installazione/stato`: pubblico, in sola lettura."""

    model_config = ConfigDict(extra="forbid")

    celle_totali: int
    regioni: int
    elenco_regioni: list[RegioneInstallazione]
    pericoli: list[PericoloPronto]
    voci: list[VoceDato]
    #: Il passo che porta nelle celle i file scaricati; `None` se mai partito.
    elaborazione: DownloadDato | None
    #: Se il server ha un token di installazione: senza, i pulsanti non servono.
    azioni_abilitate: bool


class RichiestaDownload(BaseModel):
    """`POST /api/installazione/download`."""

    model_config = ConfigDict(extra="forbid")

    voci: list[str] = Field(min_length=1)


class RichiestaRegioni(BaseModel):
    """`POST /api/installazione/regioni`: le regioni da aggiungere."""

    model_config = ConfigDict(extra="forbid")

    regioni: list[str] = Field(min_length=1)


class RispostaDownload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accodate: list[str]
    #: Già in corso: non si rimettono in coda.
    gia_in_corso: list[str]


# ---------------------------------------------------------------------------
# Salute, dopo l'installazione (#408)
# ---------------------------------------------------------------------------
class FonteSalute(BaseModel):
    """Una fonte esterna: l'ultima chiamata riuscita e l'ultimo errore."""

    model_config = ConfigDict(extra="forbid")

    id: str
    nome: str
    pericoli: list[HazardType]
    ultimo_ok: datetime | None = None
    ultimo_errore: datetime | None = None
    errore: str | None = None
    in_errore: bool


class NonMisurate(BaseModel):
    """Le celle di un pericolo valutate senza il dato dinamico, e le fonti in errore
    da cui il pericolo dipende (la causa, quando è nota)."""

    model_config = ConfigDict(extra="forbid")

    pericolo: HazardType
    celle: int
    totali: int
    cause: list[str] = Field(default_factory=list)


class DiscoSalute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: str
    libero_gb: float
    totale_gb: float


class PassoSalute(BaseModel):
    """Un passo del notturno (o il backup), dall'ultima riga di `job_runs`."""

    model_config = ConfigDict(extra="forbid")

    nome: str
    stato: Literal["ok", "avviso", "errore", "saltato", "in_corso"]
    finito_il: datetime | None = None
    nota: str | None = None


class SaluteStato(BaseModel):
    """`GET /api/installazione/salute`: pubblico, in sola lettura, senza segreti né importi."""

    model_config = ConfigDict(extra="forbid")

    fonti: list[FonteSalute]
    openmeteo: Literal["locale", "pubblica"]
    glofas_in_pausa_fino: datetime | None = None
    non_misurate: list[NonMisurate]
    dischi: list[DiscoSalute]
    db_gb: float | None = None
    battito: datetime | None = None
    backup: PassoSalute | None = None
    notturno: list[PassoSalute]


# ---------------------------------------------------------------------------
# Salute delle sorgenti (#842)
# ---------------------------------------------------------------------------
class UnmeasuredCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unmeasured: int
    total: int


class SourceFeed(BaseModel):
    """Una componente di un pericolo che la fonte alimenta."""

    model_config = ConfigDict(extra="forbid")

    hazard: HazardType
    component: str
    decides_measured: bool
    likely_cause: bool
    #: Solo quando la fonte è una causa probabile; `null` non vuol dire zero.
    cells: UnmeasuredCount | None = None
    municipalities: UnmeasuredCount | None = None


class SourceHealthItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    static: bool
    #: `stale`: l'ultimo dato è più vecchio di cadenza per tolleranza.
    status: Literal["ok", "stale", "error", "unknown"]
    last_ok: datetime | None = None
    last_error: datetime | None = None
    error: str | None = None
    http_status: int | None = None
    #: `null`: la fonte non ha una cadenza fissa e non va mai in ritardo.
    cadence_minutes: int | None = None
    stale_after_minutes: int | None = None
    feeds: list[SourceFeed]


class HazardCoverageItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hazard: HazardType
    cells: UnmeasuredCount
    municipalities: UnmeasuredCount | None = None
    likely_causes: list[str]


class CanaryConsumerItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    probe: str
    consumer: str
    required: bool
    #: `unknown`: il canary non ha registrato l'esito; mai «ok» per difetto.
    status: Literal["ok", "failing", "unknown"]


class CanaryConsumersItem(BaseModel):
    """L'ultimo canary meteo del notturno (`job_runs`, scope `weather.canary`)."""

    model_config = ConfigDict(extra="forbid")

    checked_at: datetime | None = None
    status: str
    consumers: list[CanaryConsumerItem]


class SourceHealthDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Il giorno, in ora italiana.
    day: date
    #: Battiti del worker con almeno un successo / un errore, non chiamate.
    ok: int
    errors: int


class SourceHealthError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: datetime
    http_status: int | None = None
    detail: str | None = None


class SourceHealthHistoryResponse(BaseModel):
    """`GET /api/sources/health/{source}/history`: pubblico, in sola lettura."""

    model_config = ConfigDict(extra="forbid")

    source: str
    #: Un elemento per giorno della finestra, dal più vecchio a oggi, anche
    #: senza chiamate (`ok` = `errors` = 0: nessuna notizia, non «ok»).
    days: list[SourceHealthDay]
    #: Gli errori più recenti della finestra, dal più nuovo (al più 20).
    recent_errors: list[SourceHealthError]


class SourcesHealthResponse(BaseModel):
    """`GET /api/sources/health`: pubblico, in sola lettura, senza segreti."""

    model_config = ConfigDict(extra="forbid")

    #: La regione (`aoi_id`) a cui sono ristretti i conteggi; `null` = Italia.
    region: str | None = None
    sources: list[SourceHealthItem]
    coverage: list[HazardCoverageItem]
    #: `null`: il canary non ha ancora girato.
    weather_consumers: CanaryConsumersItem | None = None


# ---------------------------------------------------------------------------
# Meteo: modelli, corse, endpoint e consumatori (#861)
# ---------------------------------------------------------------------------
class WeatherModelItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    #: `fallback`: un ripiego dello sweep (`OPENMETEO__SWEEP_FALLBACK_MODELS`, #859).
    roles: list[Literal["operational", "fallback", "spread"]]
    #: Il dominio del bucket letto per la corsa; `null` se non ne ha uno.
    domain: str | None = None
    #: `unknown` non è «ok»: manca la corsa o la fine dei dati.
    status: Literal["current", "stalled", "empty", "unknown"]
    last_run: datetime | None = None
    run_available: datetime | None = None
    run_age_hours: float | None = None
    data_until: datetime | None = None
    stalled_since: datetime | None = None


class WeatherEndpointItem(BaseModel):
    """Solo il tipo di host: nessun URL esce dall'API."""

    model_config = ConfigDict(extra="forbid")

    id: Literal["forecast", "archive", "flood", "marine"]
    host: Literal["own", "public"]


class WeatherSeriesItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series: str
    known: int
    total: int
    ok: bool


class WeatherConsumerItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    consumer: str
    endpoint: Literal["forecast", "archive", "flood", "marine"]
    required: bool
    models: list[str]
    ok: bool
    error: str | None = None
    series: list[WeatherSeriesItem]


class WeatherStatusResponse(BaseModel):
    """`GET /api/weather/status`: pubblico, in sola lettura, senza URL né segreti."""

    model_config = ConfigDict(extra="forbid")

    checked_at: datetime
    #: `null` ⇒ nessun `OPENMETEO__MODELS`: l'API sceglie da sé (`best_match`).
    operational_model: str | None = None
    spread_models: list[str]
    models: list[WeatherModelItem]
    endpoints: list[WeatherEndpointItem]
    consumers: list[WeatherConsumerItem]
    #: `OPENMETEO__PROFILE` effettivo (#862); `mixed` ⇒ URL singoli in parte
    #: sull'istanza e in parte sull'API pubblica.
    profile: Literal["public", "autonomous", "mixed"]
    #: Endpoint che restano sull'API pubblica con qualunque profilo
    #: (corse passate, previsioni storiche: l'istanza non le serve).
    public_only: list[Literal["previous_runs", "historical_forecast"]]
    #: I modelli che lo sweep prova dopo l'operativo, in ordine (#859).
    fallback_models: list[str] = []
    #: I modelli della forbice dalla corsa ferma: la scheda cella non li
    #: conta e lo dice (#859).
    spread_excluded: list[str] = []


class AtlasSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["press", "authority", "other"]
    label: str
    title: str | None = None
    url: str | None = None
    licence: str | None = None


class AtlasLead(BaseModel):
    """L'anticipo sopra il fondo; un intervallo se l'ora dell'evento è incerta."""

    model_config = ConfigDict(extra="forbid")

    hours: int
    min_hours: int
    max_hours: int
    #: La classe più alta fra le corse sopra il fondo.
    class_: str = Field(alias="class")


class AtlasDiagnosis(BaseModel):
    """La causa deterministica di ``limen.core.failure_intelligence``."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["missed", "hit", "not_verifiable", "alert_without_event"]
    cause: str
    target: str | None = None
    gap: float | None = None
    trigger_name: str | None = None
    trigger: float | None = None
    trigger_needed: float | None = None
    predisposition: float | None = None
    flags: list[str]


class AtlasEoEvidence(BaseModel):
    """La qualità delle evidenze satellitari di un evento (``config/eo_quality.yaml``)."""

    model_config = ConfigDict(extra="forbid")

    sources: list[str]
    source: str
    sensor: str | None = None
    sensor_type: str | None = None
    same_image_s1: bool | None = None
    lag_hours: float | None = None
    cloud_cover: float | None = None
    coverage: float | None = None
    resolution_m: float | None = None
    resolution_ratio: float | None = None
    confidence: str | None = None
    flags: list[str]
    score: int
    max_score: int
    quality_class: Literal["high", "medium", "low"]


class AtlasEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    hazard: HazardType
    outcome: Literal["ahead", "same_time", "missed", "not_verifiable"]
    event_at: datetime
    #: ITALICA: T1 l'ora, T2 la mezza giornata, T3 la giornata.
    time_precision: str | None = None
    place: str
    region: str | None = None
    municipalities: list[str]
    lon: float | None = None
    lat: float | None = None
    #: ITALICA: P0/P1 il punto, P10 il comune, P100 più comuni.
    place_precision: str | None = None
    sources: list[AtlasSource]
    background: str | None = None
    forecast_max: str | None = None
    lead: AtlasLead | None = None
    diagnosis: AtlasDiagnosis
    #: Solo per gli eventi con una fonte satellitare (#830); metadato, mai punteggio.
    eo_evidence: AtlasEoEvidence | None = None


class AtlasAlert(BaseModel):
    """Un comune-giorno con un'allerta e nessun evento noto: un candidato."""

    model_config = ConfigDict(extra="forbid")

    id: str
    hazard: HazardType
    istat: str
    municipality: str | None = None
    day: date
    dispatched_at: datetime
    level: str
    score: float
    lon: float | None = None
    lat: float | None = None
    diagnosis: AtlasDiagnosis


class AtlasCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hazard: HazardType
    events: int
    ahead: int
    same_time: int
    missed: int
    not_verifiable: int
    alerts_without_event: int


class EventsAtlasResponse(BaseModel):
    """`GET /api/events-atlas`: pubblico, in sola lettura."""

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    events_from: datetime
    alerts_from: datetime
    alerts_to: datetime
    counts: list[AtlasCounts]
    events: list[AtlasEvent]
    alerts_without_event: list[AtlasAlert]


# ---------------------------------------------------------------------------
# Catalogo dei livelli: copertura dei dati statici e freschezza (#844)
# ---------------------------------------------------------------------------
class StaticLayerCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    purpose: str
    hazards: list[HazardType]
    level: Livello
    in_score: bool
    source: str
    url: str | None = None
    licence: str
    attribution: str | None = None
    #: `cells`: celle con un valore; `flags`: celle a `true`; `rows`: righe di una tabella.
    counted: Literal["cells", "flags", "rows"]
    #: `null` = copertura illeggibile, non «non caricato».
    loaded: int | None = None
    regions_missing: int | None = None


class HazardLayerFreshness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hazard: HazardType
    assessed_cells: int
    unmeasured_cells: int
    last_assessed_at: datetime | None = None
    last_forecast_at: datetime | None = None


class LayersCoverageResponse(BaseModel):
    """`GET /api/layers/coverage`: pubblico, in sola lettura."""

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    total_cells: int | None = None
    regions: int | None = None
    static: list[StaticLayerCoverage]
    hazards: list[HazardLayerFreshness]


class ComuneLayerCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    hazards: list[HazardType]
    level: Livello
    source: str
    #: Quota (da 0 a 1) delle celle del comune con un valore; `null` = non so, mai 0.
    coverage: float | None = None
    #: Impronta (12 caratteri) e data dell'ultimo giro del bootstrap nella regione.
    version: str | None = None
    loaded_at: datetime | None = None


class ComuneLayersCoverageResponse(BaseModel):
    """`GET /api/layers/coverage?istat=`: la copertura dei dati di un comune (#848)."""

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    istat_code: str
    #: `null` quando la lettura non è riuscita.
    name: str | None = None
    aoi_id: str | None = None
    cells: int | None = None
    layers: list[ComuneLayerCoverage]
