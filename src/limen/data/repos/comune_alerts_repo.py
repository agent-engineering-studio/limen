"""L'allerta per comune, calcolata da limen-core e scritta in ``comune_alerts`` (#884).

Dal punteggio per cella al valore del comune (massimo sulle sole celle
misurate), poi alla regola in vigore (`active_rule`) e all'upsert. Chi legge
(il laboratorio, le tile) trova una riga per (comune, pericolo, giorno,
orizzonte).

* ``horizon_h = 0``: le righe del giorno di ``risk_assessments`` (la storia è
  rada, scrive solo chi cambia o batte il cuore) più lo stato corrente di
  ``latest_risk`` se è del giorno.
* ``horizon_h > 0``: ``latest_forecast`` tiene da Moderato in su più le celle
  non misurate, quindi una cella assente è misurata e sotto Moderato: vale 0.
  Ma solo se la sua regione è tra quelle che la corsa appena finita ha
  scritto per quell'orizzonte (``completed_aois``, che il job ricava da
  `run_forecast_history` e registra in `job_runs.metrics`): per le altre non
  si sa, e non si scrive niente. Il giorno è quello di ``target_at`` (ora del
  persist di ogni regione più H), per regione: ogni regione ha i suoi giorni,
  e una cella la cui riga cade in un altro giorno non vale mai 0 per questo.
  Lo 0 per l'assenza vale solo se la soglia in vigore è almeno il limite
  inferiore di Moderato: sotto, una cella assente potrebbe essere sopra soglia,
  e il comune senza righe misurate resta «non misurato».

Un comune senza celle misurate ha valore e allerta ``None``, mai ``False``.
``measured_now`` dice se l'ultima ora di sweep del giorno lo ha misurato: una
riga calma ma non misurata adesso si serve come «non misurato adesso». Vale
anche per una regione il cui sweep è fallito del tutto: le sue celle restano
all'ora vecchia, misurate, e l'ora più recente del pericolo (di chi ha
scritto) le scavalca. Uno sweep che attraversa il cambio d'ora scrive in due
ore vicine: si tollera un'ora di scarto (``_SWEEP_SLACK``), quindi una regione
ferma si vede al secondo sweep mancato, non al primo.

La storia di ``risk_assessments`` è rada: una cella scrive quando cambia o
quando batte il cuore. Il massimo del giorno legge le ore in cui qualcuno ha
scritto, più lo stato corrente di ``latest_risk``: una cella rimasta ferma su
un valore alto per ore conta nell'ora in cui l'ha scritto e in quella dello
stato corrente, non in ogni ora. Per il massimo del giorno basta.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from limen.core.active_rule import active_rule
from limen.core.comune_alerts import (
    AlertRuleParams,
    comune_alert_states,
    comune_day_values,
    staleness_limit,
)
from limen.core.confronto_bollettino import PrevisioneComune
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.data.db import acquire

log = get_logger(__name__)

ROME = ZoneInfo("Europe/Rome")

# Un'ora in cui le celle del comune ci sono ma nessuna è misurata (o ha un
# punteggio) torna con `v` nullo e non sparisce: è ciò che `measured_now` legge.
# Le celle misurate del comune nel giorno: quelle entrate nel massimo. Diventa
# `cells_measured`, il `cells_count` dell'aggregato spedito (vincolo > 0), e
# l'istante dell'ultima lettura misurata, `last_measured_at`.
_CELLS_SQL = """
SELECT istat_code, count(DISTINCT cell_id)::int AS n, max(t) AS last_t
FROM (
    SELECT cc.istat_code, ra.cell_id, ra.computed_at AS t
    FROM risk_assessments ra
    JOIN cell_comune_tutte cc ON cc.cell_id = ra.cell_id
    WHERE ra.hazard_type = $1::hazard_type
      AND ra.horizon NOT LIKE '+%'
      AND ra.computed_at >= $2 AND ra.computed_at < $3
      AND ra.measured IS NOT FALSE AND ra.score IS NOT NULL
    UNION ALL
    SELECT cc.istat_code, lr.cell_id, lr.computed_at AS t
    FROM latest_risk lr
    JOIN cell_comune_tutte cc ON cc.cell_id = lr.cell_id
    WHERE lr.hazard_type = $1::hazard_type
      AND lr.computed_at >= $2 AND lr.computed_at < $3
      AND lr.measured IS NOT FALSE AND lr.score IS NOT NULL
) t
GROUP BY istat_code
"""

#: Lo scarto tollerato fra l'ultima ora misurata di un comune e l'ultima ora
#: di sweep del pericolo: uno sweep a cavallo dell'ora scrive in due ore.
_SWEEP_SLACK = timedelta(hours=1)

_OBSERVED_SQL = """
SELECT istat_code, h, max(v) AS v
FROM (
    SELECT cc.istat_code,
           date_trunc('hour', ra.computed_at) AS h,
           max(ra.score) FILTER (WHERE ra.measured IS NOT FALSE) AS v
    FROM risk_assessments ra
    JOIN cell_comune_tutte cc ON cc.cell_id = ra.cell_id
    WHERE ra.hazard_type = $1::hazard_type
      AND ra.horizon NOT LIKE '+%'
      AND ra.computed_at >= $2 AND ra.computed_at < $3
    GROUP BY 1, 2
    UNION ALL
    SELECT cc.istat_code,
           date_trunc('hour', lr.computed_at) AS h,
           max(lr.score) FILTER (WHERE lr.measured IS NOT FALSE) AS v
    FROM latest_risk lr
    JOIN cell_comune_tutte cc ON cc.cell_id = lr.cell_id
    WHERE lr.hazard_type = $1::hazard_type
      AND lr.computed_at >= $2 AND lr.computed_at < $3
    GROUP BY 1, 2
) t
GROUP BY istat_code, h
"""

# I giorni sono quelli delle righe di ogni regione (data italiana di
# `target_at`); una regione senza righe ha il giorno chiesto. Per ogni
# (comune, giorno della sua regione): una cella senza riga vale 0 (misurata,
# sotto Moderato) solo se `$5` (la soglia in vigore non scende sotto
# Moderato), altrimenti non entra; una con la riga in quel giorno vale il suo
# punteggio se misurata; una con la riga in un altro giorno o non misurata non
# entra nel massimo, né come 0 né come altro.
_FORECAST_SQL = """
WITH cells AS (
    SELECT cc.cell_id, cc.istat_code, g.aoi_id
    FROM cell_comune_tutte cc
    JOIN grid_cells g ON g.id = cc.cell_id
    WHERE g.aoi_id = ANY($4::text[])
),
found AS (
    SELECT lf.cell_id,
           c.aoi_id,
           lf.score,
           lf.measured,
           (lf.target_at AT TIME ZONE 'Europe/Rome')::date AS d
    FROM latest_forecast lf
    JOIN cells c ON c.cell_id = lf.cell_id
    WHERE lf.hazard_type = $1::hazard_type AND lf.horizon_h = $2
),
days AS (
    SELECT DISTINCT aoi_id, d FROM found
    UNION
    SELECT a.aoi_id, $3::date
    FROM unnest($4::text[]) AS a(aoi_id)
    WHERE NOT EXISTS (SELECT 1 FROM found f WHERE f.aoi_id = a.aoi_id)
)
SELECT c.istat_code,
       days.d AS day,
       max(CASE WHEN f.cell_id IS NULL THEN CASE WHEN $5::boolean THEN 0.0 END
                WHEN f.d = days.d AND f.measured IS NOT FALSE THEN f.score END) AS v,
       count(CASE WHEN f.cell_id IS NULL THEN CASE WHEN $5::boolean THEN 0.0 END
                  WHEN f.d = days.d AND f.measured IS NOT FALSE THEN f.score END)::int AS n
FROM cells c
JOIN days ON days.aoi_id = c.aoi_id
LEFT JOIN found f ON f.cell_id = c.cell_id
GROUP BY c.istat_code, days.d
"""

_HISTORY_SQL = """
SELECT istat_code, day, value
FROM comune_alerts
WHERE hazard_type = $1::hazard_type AND horizon_h = 0 AND day >= $2 AND day < $3
"""

_VERSION_STATES_SQL = """
SELECT istat_code, day, alert
FROM comune_alerts
WHERE hazard_type = $1::hazard_type AND horizon_h = 0 AND day >= $2 AND day < $3
  AND params_version_id = $4
"""

_UPSERT_SQL = """
INSERT INTO comune_alerts
    (istat_code, hazard_type, day, horizon_h, value, cutoff, alert, measured_now,
     cells_measured, last_measured_at, params_version_id, computed_at)
SELECT r.istat_code, $1::hazard_type, $2::date, $3::int, r.value, $4::float8, r.alert,
       r.measured_now, r.cells_measured, r.last_measured_at, $5::bigint, $6::timestamptz
FROM unnest($7::text[], $8::float8[], $9::boolean[], $10::boolean[], $11::int[],
            $12::timestamptz[])
     AS r(istat_code, value, alert, measured_now, cells_measured, last_measured_at)
ON CONFLICT (istat_code, hazard_type, day, horizon_h) DO UPDATE SET
    value = EXCLUDED.value,
    cutoff = EXCLUDED.cutoff,
    alert = EXCLUDED.alert,
    measured_now = EXCLUDED.measured_now,
    cells_measured = EXCLUDED.cells_measured,
    last_measured_at = EXCLUDED.last_measured_at,
    params_version_id = EXCLUDED.params_version_id,
    computed_at = EXCLUDED.computed_at
"""


# LEFT JOIN dai comuni: un comune senza riga per il giorno torna con `alert`
# nullo, «non misurato», e non sparisce dalla risposta (sparire si legge calmo).
# `computed_after` sta nel JOIN: una riga troppo vecchia vale nessuna riga.
# Una riga calma non misurata adesso torna con `alert` nullo: il massimo delle
# ore misurate del mattino non dice com'è il comune durante un guasto in corso.
# Orologio: per l'orizzonte 0 di oggi una riga la cui ultima lettura misurata
# è più vecchia di `$7` (`max_staleness_hours` di `alert_rule.yaml`) non è
# misurata adesso, anche se lo sweep l'aveva scritta così: lo sweep nazionale
# fallito o il worker fermo non riscrivono niente, e la riga resterebbe calma.
# `$8` è l'istante di riferimento (NULL = adesso).
_READ_SQL = """
SELECT c.istat_code, c.name, c.aoi_id,
       ST_X(c.centroid) AS lon, ST_Y(c.centroid) AS lat,
       $3::date AS day, ca.value, ca.cutoff,
       CASE WHEN ca.alert IS FALSE AND NOT m.now_ok THEN NULL
            ELSE ca.alert END AS alert,
       m.now_ok AS measured_now, ca.cells_measured
FROM comuni c
LEFT JOIN comune_alerts ca
       ON ca.istat_code = c.istat_code
      AND ca.hazard_type = $1::hazard_type
      AND ca.horizon_h = $2
      AND ca.day = $3
      AND ($6::timestamptz IS NULL OR ca.computed_at >= $6)
LEFT JOIN LATERAL (
    SELECT CASE
        WHEN ca.istat_code IS NULL THEN NULL
        WHEN $2 = 0
             AND $3 = (COALESCE($8::timestamptz, now()) AT TIME ZONE 'Europe/Rome')::date
             AND (ca.last_measured_at IS NULL
                  OR ca.last_measured_at < COALESCE($8::timestamptz, now()) - $7::interval)
        THEN false
        ELSE ca.measured_now
    END AS now_ok
) m ON true
WHERE ($4::text IS NULL OR c.aoi_id = $4)
  AND (NOT $5::boolean OR ca.alert IS TRUE)
ORDER BY ca.value DESC NULLS LAST, c.name
"""

# Le righe che una corsa di previsione ha scritto (`computed_at` identico per
# tutti i suoi giorni), per ogni giorno, con allerta vera: per comune la riga
# col valore più alto. Il giorno è quello della riga, non uno calcolato qui.
_RUN_SQL = """
SELECT DISTINCT ON (c.istat_code)
       c.istat_code, c.name, c.aoi_id,
       ST_X(c.centroid) AS lon, ST_Y(c.centroid) AS lat,
       ca.day, ca.value, ca.cutoff, ca.alert, ca.measured_now, ca.cells_measured
FROM comune_alerts ca
JOIN comuni c ON c.istat_code = ca.istat_code
WHERE ca.hazard_type = $1::hazard_type
  AND ca.horizon_h = $2
  AND ca.computed_at = $3
  AND ca.alert IS TRUE AND ca.value IS NOT NULL
ORDER BY c.istat_code, ca.value DESC, ca.day
"""

# L'ultima corsa di previsione per (pericolo, orizzonte), eventualmente di una
# sola regione: la riga scritta per ultima, e fra i giorni della stessa corsa
# il primo. Mai `min(day)` su tutte le righe: una corsa di due giorni fa ha
# ancora giorni futuri, e leggerli darebbe un quadro vecchio per l'ultimo.
_LATEST_RUN_SQL = """
SELECT ca.day
FROM comune_alerts ca
JOIN comuni c ON c.istat_code = ca.istat_code
WHERE ca.hazard_type = $1::hazard_type AND ca.horizon_h = $2
  AND ($3::text IS NULL OR c.aoi_id = $3)
ORDER BY ca.computed_at DESC, ca.day
LIMIT 1
"""


@dataclass(frozen=True, slots=True)
class ComuneAlertRow:
    """Una riga di `comune_alerts` col nome e la posizione del comune.

    `alert` `None` è «non misurato», mai «nessuna allerta».
    """

    istat_code: str
    name: str
    aoi_id: str
    lon: float | None
    lat: float | None
    day: date
    value: float | None
    #: `None` se il comune non ha riga per il giorno.
    cutoff: float | None
    alert: bool | None
    #: Se l'ultima ora del giorno (o la corsa, per la previsione) l'ha misurato;
    #: `None` se il comune non ha riga.
    measured_now: bool | None = None
    #: Le celle misurate entrate nel valore; 0 senza riga.
    cells_measured: int = 0


def _row(r: Any) -> ComuneAlertRow:
    return ComuneAlertRow(
        istat_code=r["istat_code"],
        name=r["name"],
        aoi_id=r["aoi_id"],
        lon=r["lon"],
        lat=r["lat"],
        day=r["day"],
        value=r["value"],
        cutoff=r["cutoff"],
        alert=r["alert"],
        measured_now=r["measured_now"],
        cells_measured=r["cells_measured"] or 0,
    )


async def fetch_run_alerts(
    hazard: HazardType, horizon_h: int, computed_at: datetime
) -> list[ComuneAlertRow]:
    """I comuni in allerta scritti dalla corsa con questo `computed_at`.

    Su tutti i giorni della corsa, uno per comune (il valore più alto, col suo
    giorno). Solo allerta vera e valore presente: «non misurato» non parte.
    """
    async with acquire() as conn:
        rows = await conn.fetch(_RUN_SQL, hazard.value, horizon_h, computed_at)
    return [_row(r) for r in rows]


_GIORNO_PRIMA_SQL = """
SELECT c.istat_code, c.name, c.aoi_id, ST_X(c.centroid) AS lon, ST_Y(c.centroid) AS lat,
       ca.value, ca.cutoff, ca.alert, ca.computed_at, ca.params_version_id
FROM comuni c
LEFT JOIN comune_alerts ca
       ON ca.istat_code = c.istat_code AND ca.hazard_type = $1::hazard_type
      AND ca.horizon_h = 24 AND ca.day = $2
WHERE $3::text[] IS NULL OR c.istat_code = ANY($3::text[])
ORDER BY c.istat_code
"""


async def previsione_del_giorno_prima(
    hazard: HazardType, giorno: date, comuni: list[str] | None = None
) -> list[PrevisioneComune]:
    """La riga a +24 h scritta per ``giorno``; un comune senza riga torna senza valori.

    Senza ``comuni`` li legge tutti."""
    async with acquire() as conn:
        rows = await conn.fetch(_GIORNO_PRIMA_SQL, hazard.value, giorno, comuni)
    return [
        PrevisioneComune(
            istat=r["istat_code"],
            nome=r["name"],
            lon=r["lon"],
            lat=r["lat"],
            valore=r["value"],
            soglia=r["cutoff"],
            avviso=r["alert"],
            calcolata=r["computed_at"],
            versione=r["params_version_id"],
            regione=r["aoi_id"],
        )
        for r in rows
    ]


async def primo_giorno_previsto() -> date | None:
    """Il primo giorno con una previsione a +24 h salvata, di qualunque pericolo."""
    async with acquire() as conn:
        giorno: date | None = await conn.fetchval(
            "SELECT min(day) FROM comune_alerts WHERE horizon_h = 24"
        )
    return giorno


def rome_today(now: datetime | None = None) -> date:
    """Il giorno italiano corrente: la riga che vale «oggi»."""
    return (now or datetime.now(ROME)).astimezone(ROME).date()


async def fetch_alerts(
    hazard: HazardType,
    horizon_h: int,
    *,
    now: datetime | None = None,
    aoi_id: str | None = None,
    only_alerting: bool = False,
    day: date | None = None,
    computed_after: datetime | None = None,
    max_staleness: timedelta | None = None,
) -> tuple[date | None, list[ComuneAlertRow]]:
    """Le righe dell'orizzonte chiesto, per un giorno solo.

    Orizzonte 0: esattamente oggi (Europe/Rome), mai un giorno più vecchio
    scambiato per oggi. Orizzonte > 0: `day` se dato (chi spedisce conosce il
    giorno di destinazione della corsa che sta riportando), altrimenti il
    giorno dell'ultima corsa scritta (per `computed_at`, della regione se
    `aoi_id` c'è). `computed_after` scarta le righe scritte prima: chi
    spedisce non rilegge una corsa vecchia. Ogni comune compare (salvo
    ``only_alerting``): uno senza riga in `comune_alerts` è «non misurato» ed
    esce con ``value`` e ``alert`` nulli, e chi legge non lo deve prendere per
    calmo. Così anche una riga calma non misurata adesso (``alert`` nullo).
    ``max_staleness`` (default: quella del pericolo in ``alert_rule.yaml``):
    una riga di oggi la cui ultima misura è più vecchia non è misurata adesso.
    """
    async with acquire() as conn:
        if horizon_h == 0:
            day = rome_today(now)
        elif day is None:
            row = await conn.fetchrow(_LATEST_RUN_SQL, hazard.value, horizon_h, aoi_id)
            day = row["day"] if row else None
        if day is None:
            return None, []
        rows = await conn.fetch(
            _READ_SQL,
            hazard.value,
            horizon_h,
            day,
            aoi_id,
            only_alerting,
            computed_after,
            max_staleness if max_staleness is not None else staleness_limit(hazard),
            now,
        )
    return day, [_row(r) for r in rows]


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """Gli istanti, in UTC, di inizio e fine del giorno italiano."""
    start = datetime.combine(day, time.min, tzinfo=ROME)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=ROME)
    return start, end


async def alert_days(
    hazard: HazardType, since: date
) -> tuple[date | None, list[tuple[str, date]], dict[str, int]]:
    """Da ``since``, all'orizzonte 0: il primo giorno misurato, i comuni-giorno
    in allerta e, per mese (``YYYY-MM``), quanti comuni-giorno misurati (#1020).

    Una riga non misurata (``alert`` nullo) non è un'allerta né un giorno
    misurato: un mese senza righe misurate resta «non misurato»."""
    async with acquire() as conn:
        per_month = await conn.fetch(
            """
            SELECT to_char(day, 'YYYY-MM') AS month, min(day) AS first, count(*) AS days
            FROM comune_alerts
            WHERE hazard_type = $1 AND horizon_h = 0 AND day >= $2 AND alert IS NOT NULL
            GROUP BY 1
            """,
            hazard.value,
            since,
        )
        rows = await conn.fetch(
            """
            SELECT istat_code, day FROM comune_alerts
            WHERE hazard_type = $1 AND horizon_h = 0 AND day >= $2 AND alert
            """,
            hazard.value,
            since,
        )
    first = min((r["first"] for r in per_month), default=None)
    return (
        first,
        [(r["istat_code"], r["day"]) for r in rows],
        {r["month"]: int(r["days"]) for r in per_month},
    )


async def _observed(
    conn: Any, hazard: HazardType, start: datetime, end: datetime
) -> dict[str, dict[datetime, float | None]]:
    hourly: dict[str, dict[datetime, float | None]] = defaultdict(dict)
    for r in await conn.fetch(_OBSERVED_SQL, hazard.value, start, end):
        hourly[r["istat_code"]][r["h"]] = r["v"]
    return hourly


async def day_series(
    hazard: HazardType, start: date, end: date
) -> dict[str, dict[date, float | None]]:
    """Il valore grezzo comune-giorno osservato (orizzonte 0) dei giorni in ``[start, end)``.

    È la serie su cui la regola si applica, la stessa che ``_write`` rilegge
    come storia: il massimo delle ore osservate sulle celle misurate, non il
    valore aggregato dalla regola. ``None`` = non misurato; un giorno senza
    riga non c'è.
    """
    series: dict[str, dict[date, float | None]] = defaultdict(dict)
    async with acquire() as conn:
        for r in await conn.fetch(_HISTORY_SQL, hazard.value, start, end):
            series[r["istat_code"]][r["day"]] = r["value"]
    return dict(series)


async def version_states(
    hazard: HazardType, version_id: int, start: date, end: date
) -> dict[str, dict[date, bool | None]]:
    """Lo stato d'allerta osservato (orizzonte 0) scritto dalla versione in ``[start, end)``.

    Le righe di altre versioni non ci sono: un giorno calcolato da un'altra
    regola non è di questa. ``None`` = comune non misurato, mai «nessuna allerta».
    """
    states: dict[str, dict[date, bool | None]] = defaultdict(dict)
    async with acquire() as conn:
        for r in await conn.fetch(_VERSION_STATES_SQL, hazard.value, start, end, version_id):
            states[r["istat_code"]][r["day"]] = r["alert"]
    return dict(states)


def latest_hour_measured(hourly: dict[str, dict[datetime, float | None]]) -> dict[str, bool]:
    """Per comune, se è misurato all'ultimo sweep del pericolo nel giorno.

    Vero se l'ultima ora con righe del comune aveva almeno una cella misurata
    **e** la sua ultima ora misurata non è più vecchia, oltre ``_SWEEP_SLACK``,
    dell'ultima ora scritta da qualunque comune (lo sweep più recente).
    """
    hours = [h for per_hour in hourly.values() for h in per_hour]
    if not hours:
        return {}
    latest_sweep = max(hours)
    out: dict[str, bool] = {}
    for c, per_hour in hourly.items():
        measured = [h for h, v in per_hour.items() if v is not None]
        out[c] = (
            bool(per_hour)
            and per_hour[max(per_hour)] is not None
            and max(measured) >= latest_sweep - _SWEEP_SLACK
        )
    return out


def moderate_floor(hazard: HazardType) -> float:
    """Il limite inferiore della classe Moderato del pericolo (YAML)."""
    return load_hazard_thresholds(hazard).classes.moderate.lo


async def _write(
    conn: Any,
    hazard: HazardType,
    day: date,
    horizon_h: int,
    hourly: dict[str, dict[datetime, float | None]],
    measured_now: dict[str, bool],
    cells: dict[str, int],
    now: datetime,
    rule: tuple[AlertRuleParams, int | None],
    *,
    last_measured: dict[str, datetime] | None = None,
) -> int:
    params, version_id = rule
    today = comune_day_values(hourly, ROME)
    history_start = day - timedelta(days=params.window_days)
    series: dict[str, dict[date, float | None]] = defaultdict(dict)
    for r in await conn.fetch(_HISTORY_SQL, hazard.value, history_start, day):
        series[r["istat_code"]][r["day"]] = r["value"]
    for comune, per_day in today.items():
        series[comune].update(per_day)
    states = comune_alert_states(series, params, day)
    codes = list(today)
    await conn.execute(
        _UPSERT_SQL,
        hazard.value,
        day,
        horizon_h,
        params.cutoff,
        version_id,
        now,
        codes,
        [today[c].get(day) for c in codes],
        [states.get(c) for c in codes],
        [measured_now.get(c, False) for c in codes],
        [cells.get(c, 0) for c in codes],
        [(last_measured or {}).get(c) for c in codes],
    )
    return len(codes)


async def compute_and_store(
    hazard: HazardType,
    day: date,
    horizon_h: int,
    now: datetime,
    *,
    completed_aois: Collection[str] | None = None,
) -> int:
    """Calcola l'allerta dei comuni e la scrive. Torna le righe scritte.

    ``horizon_h`` 0 è l'osservato per ``day`` (il giorno in corso mentre si
    compone). Per 24/48/72 è la previsione e **dipende da** ``completed_aois``:
    le regioni che la corsa appena finita ha scritto per quell'orizzonte. Solo
    per le celle di quelle regioni una riga assente vale 0; senza regioni non
    si scrive niente (meglio nessuna riga che uno 0 inventato). I giorni della
    previsione vengono da ``target_at``, ``day`` conta solo se la corsa non ha
    lasciato righe.
    """
    start, end = day_bounds(day)
    rule = await active_rule(hazard)
    async with acquire() as conn:
        if horizon_h == 0:
            hourly = await _observed(conn, hazard, start, end)
            if not hourly:
                return 0
            cells: dict[str, int] = {}
            last: dict[str, datetime] = {}
            for r in await conn.fetch(_CELLS_SQL, hazard.value, start, end):
                cells[r["istat_code"]] = r["n"]
                last[r["istat_code"]] = r["last_t"]
            return await _write(
                conn,
                hazard,
                day,
                0,
                hourly,
                latest_hour_measured(hourly),
                cells,
                now,
                rule,
                last_measured=last,
            )
        if not completed_aois:
            log.info("comune_alerts.no_forecast_run", hazard=hazard.value, horizon_h=horizon_h)
            return 0
        # `latest_forecast` tiene da Moderato in su: con una soglia più bassa
        # una cella assente non è «sotto soglia», e non vale 0.
        zero_absent = rule[0].cutoff >= moderate_floor(hazard)
        if not zero_absent:
            log.warning(
                "comune_alerts.cutoff_below_moderate",
                hazard=hazard.value,
                horizon_h=horizon_h,
                cutoff=rule[0].cutoff,
            )
        per_day: dict[date, dict[str, dict[datetime, float | None]]] = defaultdict(dict)
        counts: dict[date, dict[str, int]] = defaultdict(dict)
        for r in await conn.fetch(
            _FORECAST_SQL, hazard.value, horizon_h, day, list(completed_aois), zero_absent
        ):
            giorno = r["day"]
            per_day[giorno][r["istat_code"]] = {day_bounds(giorno)[0]: r["v"]}
            counts[giorno][r["istat_code"]] = r["n"]
        written = 0
        for giorno in sorted(per_day):
            hourly = per_day[giorno]
            measured = {c: v[day_bounds(giorno)[0]] is not None for c, v in hourly.items()}
            written += await _write(
                conn, hazard, giorno, horizon_h, hourly, measured, counts[giorno], now, rule
            )
        return written


async def compute_and_store_safe(
    hazard: HazardType,
    day: date,
    horizon_h: int,
    now: datetime,
    *,
    completed_aois: Collection[str] | None = None,
) -> int:
    """Come `compute_and_store`, ma un errore si registra e basta.

    L'allerta per comune viene dopo lo sweep e dopo la previsione: se fallisce
    non deve fermare né l'uno né l'altra.
    """
    try:
        return await compute_and_store(hazard, day, horizon_h, now, completed_aois=completed_aois)
    except Exception as exc:
        log.error(
            "comune_alerts.failed",
            hazard=hazard.value,
            horizon_h=horizon_h,
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return 0


#: Il carico delle due allerte sugli stessi comuni-giorno misurati (#891),
#: giorno per giorno (#978): quella per comune (`comune_alerts`, orizzonte 0,
#: `alert` vero) e quella per cella che si spedisce oggi (`alert_dispatches`
#: senza `istat_code`, la cella riportata al suo comune). Il denominatore è
#: uno: i comuni-giorno con `alert` non NULL, perché un comune non misurato
#: non è un comune calmo.
_LOAD_COMPARISON_SQL = """
WITH c AS (
    SELECT istat_code, day, alert
    FROM comune_alerts
    WHERE hazard_type = $1::hazard_type AND horizon_h = 0
      AND day >= $2::date AND day < $3::date AND alert IS NOT NULL
),
celle AS (
    SELECT DISTINCT cc.istat_code, (ad.dispatched_at AT TIME ZONE 'Europe/Rome')::date AS day
    FROM alert_dispatches ad
    JOIN cell_comune_tutte cc ON cc.cell_id = ad.cell_id
    WHERE ad.hazard_type = $1::hazard_type AND ad.istat_code IS NULL
      AND ad.dispatched_at >= $4 AND ad.dispatched_at < $5
)
SELECT c.day,
       count(*)::int AS measured,
       count(*) FILTER (WHERE c.alert)::int AS comune_alerts,
       count(celle.istat_code)::int AS cell_alerts
FROM c LEFT JOIN celle USING (istat_code, day)
GROUP BY c.day
ORDER BY c.day
"""


async def load_comparison(
    hazard: HazardType, start: date, end: date
) -> list[tuple[date, int, int, int]]:
    """``(giorno, misurati, in allerta per comune, per cella)`` per ogni giorno di ``[start, end)``
    con comuni misurati."""
    lo, _ = day_bounds(start)
    hi, _ = day_bounds(end)
    async with acquire() as conn:
        rows = await conn.fetch(_LOAD_COMPARISON_SQL, hazard.value, start, end, lo, hi)
    return [
        (r["day"], int(r["measured"]), int(r["comune_alerts"]), int(r["cell_alerts"])) for r in rows
    ]


async def first_run_after(job_id: str, hazard: HazardType, at: datetime) -> datetime | None:
    """L'inizio della prima corsa di ``job_id`` da ``at`` in poi riuscita **per
    ``hazard``** (#978): la riga del pericolo, o quella della corsa intera solo
    senza righe per pericolo, la stessa regola di `carico.sql`."""
    async with acquire() as conn:
        started: datetime | None = await conn.fetchval(
            """
            SELECT min(jr.started_at) FROM job_runs jr
            WHERE jr.job_id = $1 AND jr.status = 'ok' AND jr.started_at >= $3
              AND (jr.scope = $2 OR (jr.scope IS NULL AND NOT EXISTS (
                    SELECT 1 FROM job_runs p
                    WHERE p.job_id = jr.job_id AND p.scope IS NOT NULL
                      AND p.started_at BETWEEN jr.started_at
                                           AND coalesce(jr.finished_at, now()))))
            """,
            job_id,
            hazard.value,
            at,
        )
    return started
