"""Open-Meteo dedicated flood/marine signals (issue #8).

Three forward-looking signals for the dynamic flood factor, each degrading to
``None`` independently (neutral degradation — never raises on a read):

* **pluvial** — forecast 72 h cumulated rain (forecast API);
* **fluvial** — peak river discharge against a normal (Flood API, GloFAS).
  Two normals, deliberately: the AOI-level signal keeps the trailing-month
  mean it was calibrated with for the landslide H component, the per-node one
  divides by each node's own ordinary high flow, which is the only way the
  number means the same thing on the Po and on its tributaries (#108);
* **coastal** — normalised wave height (Marine API; ``None`` inland).

These are combined with the ISPRA static hydraulic hazard by the pure scoring
factor in :mod:`limen.core.scoring.flood_forecast`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from typing import Any, Protocol

import httpx
from glofas_ewds import MIN_REFERENCE_DAYS as _MIN_REFERENCE_DAYS
from glofas_ewds import percentile as _percentile
from tenacity import RetryError

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import forecast_url, timed_get, weather_model
from limen.integrations.openmeteo.profile import PUBLIC_URLS, endpoint_url

log = get_logger(__name__)

#: Gli endpoint pubblici di portata e onde. Restano i default, come quelli
#: del client meteo: `OPENMETEO__FLOOD_URL` / `__MARINE_URL` li sostituiscono
#: con l'istanza propria, che li serve dal bucket AWS (#858). Con una chiave
#: EWDS la previsione per nodo arriva da `glofas_previsione`, e di qui passano
#: solo il ripiego e lo scalare per AOI delle frane.
FLOOD_URL = PUBLIC_URLS["flood"]
MARINE_URL = PUBLIC_URLS["marine"]


def flood_url() -> str:
    return endpoint_url("flood")


def marine_url() -> str:
    return endpoint_url("marine")


# Wave height (m) mapped to the maximal coastal signal (1.0).
_WAVE_REF_M = 4.0

_DEGRADATION_EXC: tuple[type[BaseException], ...] = (
    httpx.HTTPError,
    RetryError,
    TimeoutError,
    OSError,
)


class _Cache(Protocol):
    """La parte di ``DistributedCache`` che serve qui.

    Dichiarata invece che importata: il client è un modulo di integrazione e
    non deve tirarsi dietro il livello dati per una firma.
    """

    async def get_json(self, key: str) -> Any | None: ...

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None: ...


class _Previsioni(Protocol):
    """Chi legge il picco previsto per nodo dall'EWDS: il repo, o un finto."""

    async def __call__(
        self, nodes: list[tuple[float, float]], *, dal: date
    ) -> dict[tuple[float, float], float] | None: ...


class _Riferimenti(Protocol):
    """Chi legge la portata ordinaria per nodo: il repo, o un finto nei test."""

    async def __call__(
        self, nodes: list[tuple[float, float]], *, percentile: float, window_days: int
    ) -> dict[tuple[float, float], float | None]: ...


@dataclass(frozen=True, slots=True)
class FloodSignals:
    rain_72h_mm: float | None = None
    river_discharge_ratio: float | None = None
    coastal_surge_norm: float | None = None
    #: Per-node signals, present only when ``per_node`` was requested. The
    #: AOI-level scalars above stay for the landslide H component, which has
    #: always used them; the flood hazard reads these, because a single number
    #: copied onto every cell of a region is exactly the failure this repo
    #: already documented for rainfall (13 mm at the Puglia centroid against
    #: 77 mm at the cells that actually failed).
    nodes: tuple[tuple[float, float], ...] = ()
    rain_by_node: tuple[float | None, ...] = ()
    #: La stessa pioggia prevista, ma sulle sole ore della finestra che
    #: restano dopo quelle che il radar ha già misurato (#199): sommata alla
    #: cumulata osservata ricompone una finestra lunga quanto la soglia.
    rain_head_by_node: tuple[float | None, ...] = ()
    #: Attenzione: questo rapporto **non** è lo stesso di
    #: ``river_discharge_ratio`` qui sopra. Quello, che alimenta il componente
    #: H delle frane, è il picco previsto sulla media dei 31 giorni
    #: precedenti; questo è il picco sulla piena ordinaria del nodo (#108). Il
    #: primo resta com'è perché cambiarlo sposterebbe il campione V1 senza un
    #: backtest; le soglie del secondo stanno in `flood.yaml` e sono tarate su
    #: questa definizione.
    river_ratio_by_node: tuple[float | None, ...] = ()


#: Passo del reticolo su cui i due segnali dell'alluvione sono campionati.
#: Misurato sulla Basilicata: a 0.25° (~25 km) solo 2 nodi su 35 cadono su un
#: corso d'acqua modellato da GloFAS, quindi quasi nessuna cella riceverebbe il
#: segnale fluviale; a 0.1° sono 20 su 176. Più fitto non regge una sola
#: richiesta — 0.05° fa 677 punti e l'API risponde con qualcosa che non è
#: JSON — ed è anche il motivo per cui le richieste vanno a lotti.
NODE_SPACING_DEG = 0.1

#: Punti per richiesta. Lo stesso limite che usa la griglia di pioggia.
_GRID_BATCH = 100

#: Come la degradazione condivisa, più `ValueError`: una richiesta troppo
#: grande risponde con un corpo che non è JSON, e `resp.json()` alza di lì.
_GRID_DEGRADATION_EXC: tuple[type[BaseException], ...] = (*_DEGRADATION_EXC, ValueError)

#: La pausa di GloFAS dopo un 429, condivisa fra processi attraverso la cache.
#:
#: Vale per l'API pubblica soltanto (l'istanza propria non ha tetto), e il
#: suo 429 dice «Daily API request limit exceeded. Please try again tomorrow»: un
#: limite **giornaliero**. La politica di retry condivisa lo tratta come un
#: 429 qualunque — quattro tentativi, attesa fino a 60 s — e lo fa per ogni
#: blocco di cento nodi. Misurato il 30 settembre: la previsione d'alluvione
#: è rimasta mezz'ora sui tentativi della prima regione, 88 volte 429, senza
#: scrivere una riga. Dopo il primo 429 si smette fino alla mezzanotte UTC,
#: quando il limite riparte; nel frattempo il ramo fluviale è «non so»
#: (`None`), e l'alluvione si misura sul ramo pluviale, che viene dalla
#: nostra istanza. Con `OPENMETEO__FLOOD_URL` verso l'istanza propria la
#: pausa non scatta né ferma nulla: tocca solo l'URL pubblico.
_PAUSA_KEY = "openmeteo:glofas:pausa"
_pausa_fino: datetime | None = None
#: Quando si è guardata la cache l'ultima volta. Senza pausa attiva la si
#: rilegge al più una volta al minuto: le richieste GloFAS di uno sweep sono
#: migliaia, e una lettura per ciascuna sarebbe traffico per niente.
_ultimo_controllo: datetime | None = None


def _mezzanotte_utc(adesso: datetime) -> datetime:
    domani = (adesso + timedelta(days=1)).date()
    return datetime.combine(domani, datetime.min.time(), UTC)


def _stato_http(exc: BaseException) -> int | None:
    """Lo status HTTP dietro un'eccezione, anche se avvolta dal retry."""
    if isinstance(exc, RetryError):
        ultimo = exc.last_attempt.exception()
        return _stato_http(ultimo) if ultimo is not None else None
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    return None


async def _in_pausa() -> bool:
    """Vero finché GloFAS ha detto di riprovare domani."""
    global _pausa_fino, _ultimo_controllo
    adesso = datetime.now(UTC)
    if _pausa_fino is not None and _pausa_fino > adesso:
        return True
    if _ultimo_controllo is not None and adesso - _ultimo_controllo < timedelta(minutes=1):
        return False
    _ultimo_controllo = adesso
    try:
        from limen.data.caching.postgres_cache import PostgresCache

        valore = await PostgresCache().get_json(_PAUSA_KEY)
    except Exception:
        return False
    if isinstance(valore, str):
        fino = datetime.fromisoformat(valore)
        if fino > adesso:
            _pausa_fino = fino
            return True
    return False


async def pausa_glofas_fino() -> datetime | None:
    """Fino a quando GloFAS è sospeso dopo un 429, letto dalla cache condivisa.

    Per la pagina «Salute» (#408), che gira nel processo dell'API: la pausa la
    decide il worker, e la variabile di modulo qui non la vede.
    """
    try:
        from limen.data.caching.postgres_cache import PostgresCache

        valore = await PostgresCache().get_json(_PAUSA_KEY)
    except Exception as exc:
        log.warning("integration.degraded", label="openmeteo.flood.pausa_cache", error=str(exc))
        return None
    if not isinstance(valore, str):
        return None
    fino = datetime.fromisoformat(valore)
    return fino if fino > datetime.now(UTC) else None


async def _entra_in_pausa(label: str) -> None:
    global _pausa_fino
    adesso = datetime.now(UTC)
    _pausa_fino = _mezzanotte_utc(adesso)
    log.warning(
        "integration.degraded",
        label="openmeteo.flood.pausa",
        cause=label,
        until=_pausa_fino.isoformat(),
        note="GloFAS: limite giornaliero esaurito, ramo fluviale sospeso",
    )
    try:
        from limen.data.caching.postgres_cache import PostgresCache

        await PostgresCache().set_json(
            _PAUSA_KEY,
            _pausa_fino.isoformat(),
            ttl_seconds=max(600, int((_pausa_fino - adesso).total_seconds())),
        )
    except Exception as exc:
        log.warning("integration.degraded", label="openmeteo.flood.pausa_cache", error=str(exc))


#: Giorni minimi perché il percentile di riferimento di un nodo sia un numero
#: e non un artefatto della stagione in cui è stato calcolato: quello di
#: glofas-ewds, e ``percentile_of`` è il suo ``percentile``.
MIN_REFERENCE_DAYS = _MIN_REFERENCE_DAYS
percentile_of = _percentile

#: Come si misura la piena ordinaria di un nodo. I valori operativi stanno in
#: `config/hazards/flood.yaml` e il workflow li passa da lì; questi sono per i
#: chiamanti diretti del client e devono restare gli stessi numeri.
DEFAULT_REFERENCE_PERCENTILE = 0.90
DEFAULT_REFERENCE_WINDOW_DAYS = 730

#: Per quanto vale la previsione di portata. GloFAS gira **una volta al
#: giorno**: richiederla a ogni tick orario restituisce gli stessi numeri e
#: costa 8538 località per ventiquattro volte, che è la metà di ciò che ha
#: esaurito il tetto giornaliero di Open-Meteo (#142). Sei ore lasciano vivo
#: il ricambio giornaliero senza inseguirlo ventiquattro volte. Dodici e non
#: sei dalla #200: anche ristretta ai nodi con un fiume, la previsione per
#: 3.366 nodi quattro volte al giorno supererebbe da sola il tetto. Ventiquattro
#: e non dodici: GloFAS pubblica una corsa al giorno, e a dodici la seconda
#: lettura ricompra gli stessi numeri — ~5.500 chiamate a tabella piena, più
#: di metà del tetto, tolte al riempimento dei riferimenti.
_FLUVIAL_TTL_SECONDS = 24 * 3600

#: Per quanto valgono i due scalari sul centroide dell'AOI (componente H delle
#: frane). Erano chiesti a ogni tick orario, per ogni AOI e per frana e
#: alluvione, senza cache: ~1.920 chiamate al giorno all'API pubblica per un
#: dato giornaliero (#858). La chiave porta il giorno UTC, quindi la finestra
#: della richiesta (31 giorni passati e 7 futuri, o 3 di onde) resta quella
#: che si sarebbe chiesta senza cache; la scadenza dice solo quanto si aspetta
#: una corsa nuova dentro lo stesso giorno. La portata: una corsa GloFAS al
#: giorno. Le onde: i modelli marini girano più volte al giorno, sei ore ne
#: seguono il ricambio.
_FLUVIAL_CENTROID_TTL_SECONDS = 24 * 3600
_COASTAL_TTL_SECONDS = 6 * 3600


def _with_model(params: dict[str, Any]) -> dict[str, Any]:
    """Nomina il modello, se ce n'e' uno da nominare.

    Solo sulle chiamate di previsione: portata e onde hanno modelli loro,
    sull'API pubblica come sull'istanza propria.
    """
    chosen = weather_model()
    return params if chosen is None else {**params, "models": chosen}


def _centroid(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
    min_lon, min_lat, max_lon, max_lat = bbox
    return ((min_lon + max_lon) / 2.0, (min_lat + max_lat) / 2.0)


def _floats(values: Any) -> list[float]:
    if not isinstance(values, list):
        return []
    return [float(v) for v in values if v is not None]


def _hours(values: Any) -> list[float | None]:
    """La serie oraria con i buchi al loro posto, allineata a ``time``.

    Diversamente da :func:`_floats` un'ora ``null`` resta ``None``: toglierla
    farebbe scorrere le ore successive sugli orari sbagliati, e sommare le sole
    presenti abbasserebbe la pioggia prevista, l'errore che rassicura.
    """
    if not isinstance(values, list):
        return []
    return [None if v is None else float(v) for v in values]


def _fluvial_key(nodes: list[tuple[float, float]]) -> str:
    fingerprint = ";".join(f"{lon:.4f},{lat:.4f}" for lon, lat in nodes)
    return f"flood:fluvial_forecast:{sha256(fingerprint.encode()).hexdigest()[:32]}"


def _centroid_key(signal: str, lon: float, lat: float) -> str:
    giorno = datetime.now(UTC).date().isoformat()
    return f"flood:centroid:{signal}:{giorno}:{lon:.4f},{lat:.4f}"


def _rapporto_fluviale(payload: dict[str, Any]) -> float | None:
    """Picco previsto a 7 giorni sulla media dei ~31 giorni passati."""
    vals = _floats((payload.get("daily") or {}).get("river_discharge"))
    if len(vals) < 8:
        return None
    past, future = vals[:-7], vals[-7:]
    baseline = sum(past) / len(past) if past else 0.0
    if baseline <= 0.0 or not future:
        return None
    return max(future) / baseline


def _onde_norm(payload: dict[str, Any]) -> float | None:
    nums = _floats((payload.get("hourly") or {}).get("wave_height"))
    if not nums:
        return None
    return min(1.0, max(nums) / _WAVE_REF_M)


def _espandi(n: int, indici: list[int], valori: list[float | None]) -> list[float | None]:
    """I valori di un sottoinsieme di nodi, rimessi al loro posto fra ``n``."""
    out: list[float | None] = [None] * n
    for i, v in zip(indici, valori, strict=True):
        out[i] = v
    return out


class OpenMeteoFloodClient:
    """Fetches the dedicated flood/marine signals. All methods degrade to None."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        cache: _Cache | None = None,
        riferimenti: _Riferimenti | None = None,
        previsioni: _Previsioni | None = None,
    ) -> None:
        self._http = http_client
        self._cache = cache
        self._riferimenti = riferimenti
        self._previsioni = previsioni

    async def _client(self) -> httpx.AsyncClient:
        return self._http if self._http is not None else await SharedHttpClient.get()

    def _store(self) -> _Cache:
        if self._cache is not None:
            return self._cache
        from limen.data.caching.postgres_cache import PostgresCache

        return PostgresCache()

    async def _dalla_cache(self, key: str, label: str) -> tuple[bool, float | None]:
        """``(trovato, valore)``: il valore può essere ``None`` anche se trovato.

        Uno scalare in cache è avvolto in ``{"value": ...}`` perché «il centroide
        non è su un fiume» o «non è sul mare» è una risposta, e va ricordata;
        un degrado invece non arriva mai qui (vedi :meth:`_in_cache`).
        Cache irraggiungibile ⇒ si richiede: più lento, mai sbagliato.
        """
        try:
            cached = await self._store().get_json(key)
        except Exception as exc:
            log.warning(
                "integration.degraded", label=label, error=str(exc), error_type=type(exc).__name__
            )
            return False, None
        if isinstance(cached, dict) and "value" in cached:
            v = cached["value"]
            return True, float(v) if v is not None else None
        return False, None

    async def _in_cache(self, key: str, value: float | None, *, ttl: int, label: str) -> None:
        try:
            await self._store().set_json(key, {"value": value}, ttl_seconds=ttl)
        except Exception as exc:
            log.warning(
                "integration.degraded", label=label, error=str(exc), error_type=type(exc).__name__
            )

    async def _get(self, url: str, params: dict[str, Any], label: str) -> dict[str, Any] | None:
        if url == FLOOD_URL and await _in_pausa():
            return None
        try:
            resp = await timed_get(url, client=await self._client(), params=params, call=label)
        except _DEGRADATION_EXC as exc:
            log.warning(
                "integration.degraded", label=label, error=str(exc), error_type=type(exc).__name__
            )
            if url == FLOOD_URL and _stato_http(exc) == 429:
                await _entra_in_pausa(label)
            return None
        payload = resp.json()
        return payload if isinstance(payload, dict) else None

    async def fetch_grid(
        self,
        url: str,
        nodes: list[tuple[float, float]],
        params: dict[str, Any],
        label: str,
    ) -> list[dict[str, Any]]:
        """A multi-coordinate request, in batches. Open-Meteo answers with an array.

        Separate from :meth:`_get`, which narrows to ``dict`` and would drop
        the whole response on the floor.

        Public because the flood backtest needs the same batching against the
        historical endpoints: duplicating it there would duplicate the 677-point
        lesson below, and one of the two copies would eventually lose it.

        Batched because the coordinates travel in the query string: 677 points
        came back as something that was not JSON at all. A failed batch
        contributes empty dicts rather than shortening the list, so the
        caller's positional mapping onto nodes stays aligned.
        """
        out: list[dict[str, Any]] = []
        for i in range(0, len(nodes), _GRID_BATCH):
            batch = nodes[i : i + _GRID_BATCH]
            if url == FLOOD_URL and await _in_pausa():
                # Allineato come un blocco degradato: chi chiama mappa per
                # posizione, e una lista più corta sposterebbe i nodi.
                out.extend({} for _ in batch)
                continue
            batch_params = {
                **params,
                "latitude": ",".join(f"{lat:.4f}" for _, lat in batch),
                "longitude": ",".join(f"{lon:.4f}" for lon, _ in batch),
            }
            try:
                resp = await timed_get(
                    url, client=await self._client(), params=batch_params, call=label
                )
                payload = resp.json()
            except _GRID_DEGRADATION_EXC as exc:
                # ValueError copre un corpo che non è JSON: una richiesta
                # sovradimensionata risponde così, e uno sweep deve degradare.
                log.warning(
                    "integration.degraded",
                    label=label,
                    error=str(exc),
                    error_type=type(exc).__name__,
                    batch_size=len(batch),
                )
                if url == FLOOD_URL and _stato_http(exc) == 429:
                    await _entra_in_pausa(label)
                out.extend({} for _ in batch)
                continue
            if isinstance(payload, list):
                points: list[dict[str, Any]] = [p if isinstance(p, dict) else {} for p in payload]
            elif isinstance(payload, dict):
                points = [payload]
            else:
                points = []
            if len(points) != len(batch):
                log.warning(
                    "openmeteo.flood.batch_size_mismatch",
                    label=label,
                    expected=len(batch),
                    got=len(points),
                )
                out.extend({} for _ in batch)
                continue
            out.extend(points)
        return out

    async def fetch_signals(
        self,
        *,
        bbox: tuple[float, float, float, float],
        valuation_time: datetime,
        horizon_hours: int = 72,
        per_node: bool = False,
        reference_percentile: float = DEFAULT_REFERENCE_PERCENTILE,
        reference_window_days: int = DEFAULT_REFERENCE_WINDOW_DAYS,
        observed_hours: int = 0,
    ) -> FloodSignals:
        """The three AOI-level signals, plus per-node ones when asked.

        ``per_node`` exists because both dynamic signals are useless as a
        single number per region once they *are* the engine. The centroid of
        an AOI almost never sits on a river GloFAS models (measured: 0.0 for
        Basilicata), and a centroid rain reading misses the convective cell
        that actually floods somewhere else.

        Off by default **on purpose**: the landslide champion has been scored
        with the centroid scalars, and changing them under the same names
        would move V1's numbers without a backtest.
        """
        lon, lat = _centroid(bbox)
        signals = FloodSignals(
            rain_72h_mm=await self._pluvial(lon, lat, valuation_time, horizon_hours),
            river_discharge_ratio=await self._fluvial(lon, lat),
            coastal_surge_norm=await self._coastal(lon, lat),
        )
        if not per_node:
            return signals

        from limen.integrations.openmeteo.grid import build_snapped_nodes

        nodes = build_snapped_nodes(bbox, spacing=NODE_SPACING_DEG)
        rain, head = await self._pluvial_by_node(
            nodes, valuation_time, horizon_hours, head_hours=horizon_hours - observed_hours
        )
        reference = await self._cached_reference(
            nodes,
            percentile=reference_percentile,
            window_days=reference_window_days,
        )
        rivers = await self._cached_fluvial_by_node(nodes, reference=reference)
        return replace(
            signals,
            nodes=tuple(nodes),
            rain_by_node=tuple(rain),
            rain_head_by_node=tuple(head),
            river_ratio_by_node=tuple(rivers),
        )

    async def _pluvial(
        self, lon: float, lat: float, t0: datetime, horizon_hours: int
    ) -> float | None:
        end = (t0 + timedelta(hours=horizon_hours)).date()
        payload = await self._get(
            forecast_url(),
            _with_model(
                {
                    "latitude": lat,
                    "longitude": lon,
                    "hourly": "precipitation",
                    "start_date": t0.date().isoformat(),
                    "end_date": end.isoformat(),
                    "timezone": "UTC",
                }
            ),
            "openmeteo.flood.pluvial",
        )
        if payload is None:
            return None
        nums = _floats((payload.get("hourly") or {}).get("precipitation"))
        return sum(nums) if nums else None

    async def _fluvial(self, lon: float, lat: float) -> float | None:
        """GloFAS: peak forecast discharge (next 7 d) / recent normal (past ~30 d).

        In cache per il giorno: una risposta vuota dell'API (``None`` da
        :meth:`_get`) non ci finisce mai, un centroide lontano dai fiumi sì.
        """
        key = _centroid_key("fluvial", lon, lat)
        trovato, valore = await self._dalla_cache(key, "openmeteo.flood.fluvial_cache")
        if trovato:
            return valore
        payload = await self._get(
            flood_url(),
            {
                "latitude": lat,
                "longitude": lon,
                "daily": "river_discharge",
                "past_days": 31,
                "forecast_days": 7,
                "timezone": "UTC",
            },
            "openmeteo.flood.fluvial",
        )
        if payload is None:
            return None
        valore = _rapporto_fluviale(payload)
        await self._in_cache(
            key, valore, ttl=_FLUVIAL_CENTROID_TTL_SECONDS, label="openmeteo.flood.fluvial_cache"
        )
        return valore

    async def _pluvial_by_node(
        self,
        nodes: list[tuple[float, float]],
        t0: datetime,
        horizon_hours: int,
        *,
        head_hours: int | None = None,
    ) -> tuple[list[float | None], list[float | None]]:
        """Forecast rain at each node over ``horizon_hours`` and over the first
        ``head_hours`` of it (default: the whole window), in one request.

        Hour-bounded, not day-bounded: summing whole calendar days from
        ``t0.date()`` would stretch a 72 h window to as much as 96 h, and the
        thresholds it feeds are stated per window.
        """
        end = t0 + timedelta(hours=horizon_hours)
        end_head = t0 + timedelta(hours=horizon_hours if head_hours is None else head_hours)
        results = await self.fetch_grid(
            forecast_url(),
            nodes,
            _with_model(
                {
                    "hourly": "precipitation",
                    "start_date": t0.date().isoformat(),
                    "end_date": end.date().isoformat(),
                    "timezone": "UTC",
                }
            ),
            "openmeteo.flood.pluvial_grid",
        )
        if len(results) != len(nodes):
            return [None] * len(nodes), [None] * len(nodes)
        out: list[float | None] = []
        heads: list[float | None] = []
        for point in results:
            hourly = point.get("hourly") or {}
            stamps = hourly.get("time") if isinstance(hourly.get("time"), list) else []
            values = _hours(hourly.get("precipitation"))
            if not stamps or len(values) != len(stamps):
                # Senza orari la finestra non si ritaglia: un'ora mancante
                # potrebbe cadere dentro, quindi la somma non è una misura.
                present = [v for v in values if v is not None]
                complete = bool(present) and len(present) == len(values)
                out.append(sum(present) if complete else None)
                heads.append(None)
                continue
            total = head = 0.0
            seen = False
            gap = gap_head = False
            for stamp, mm in zip(stamps, values, strict=False):
                when = datetime.fromisoformat(str(stamp))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
                if t0 <= when <= end:
                    seen = True
                    in_head = when <= end_head
                    # Un'ora mancante nella finestra non è un'ora asciutta: la
                    # cumulata del nodo diventa «non misurata», come per le
                    # frane (#988). Fuori dalla finestra non conta.
                    if mm is None:
                        gap = True
                        gap_head = gap_head or in_head
                        continue
                    total += mm
                    if in_head:
                        head += mm
            out.append(total if seen and not gap else None)
            heads.append(head if seen and not gap_head else None)
        return out, heads

    async def _cached_reference(
        self, nodes: list[tuple[float, float]], *, percentile: float, window_days: int
    ) -> list[float | None]:
        """Il riferimento per nodo, letto da `glofas_riferimento` (#200).

        Lo sweep non lo calcola più: due anni di archivio per nodo esaurivano
        il tetto giornaliero dell'API pubblica in diciotto minuti, e da lì il
        ramo fluviale restava spento ovunque. Lo calcola un passo notturno un
        po' alla volta (`glofas_riferimenti.riempi`); un nodo non ancora
        calcolato vale ``None``, «non so quanto è grande questo fiume».

        Tabella irraggiungibile ⇒ tutti ``None``: il ramo fluviale tace per
        un giro, lo sweep continua.
        """
        leggi: _Riferimenti
        if self._riferimenti is not None:
            leggi = self._riferimenti
        else:
            from limen.data.repos.glofas_repo import riferimenti

            leggi = riferimenti
        try:
            noti = await leggi(nodes, percentile=percentile, window_days=window_days)
        except Exception as exc:
            log.warning(
                "integration.degraded",
                label="openmeteo.flood.reference_table",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return [None] * len(nodes)
        return [noti.get(n) for n in nodes]

    async def discharge_reference(
        self,
        nodes: list[tuple[float, float]],
        *,
        percentile: float,
        window_days: int,
        today: date | None = None,
    ) -> list[float | None]:
        """Each node's own ordinary high flow, in m³/s (``None`` if unknown).

        A percentile of the node's own multi-year daily discharge, from the
        GloFAS archive. It is what makes the ratio comparable between a
        tributary and the Po, and it is fetched rarely -- the caller caches
        it, because a river's ordinary high flow does not move week to week.
        """
        end = (today or datetime.now(UTC).date()) - timedelta(days=1)
        results = await self.fetch_grid(
            flood_url(),
            nodes,
            {
                "daily": "river_discharge",
                "start_date": (end - timedelta(days=window_days)).isoformat(),
                "end_date": end.isoformat(),
                "timezone": "UTC",
            },
            "openmeteo.flood.discharge_reference",
        )
        if len(results) != len(nodes):
            return [None] * len(nodes)
        out: list[float | None] = []
        for point in results:
            vals = _floats((point.get("daily") or {}).get("river_discharge"))
            # Una serie corta non è un riferimento: meglio nessun segnale che
            # un percentile calcolato su due settimane di magra.
            out.append(percentile_of(vals, percentile) if len(vals) >= MIN_REFERENCE_DAYS else None)
        return out

    async def _cached_fluvial_by_node(
        self,
        nodes: list[tuple[float, float]],
        *,
        reference: list[float | None],
    ) -> list[float | None]:
        """Il rapporto per nodo, riletto dalla cache finché GloFAS non gira.

        Stessa forma del riferimento, ragione diversa: là la piena ordinaria
        non si muove di settimana in settimana, qui la **previsione** esiste
        in una sola versione al giorno. Rifarla ogni ora non la aggiorna, la
        ricompra.

        Cache irraggiungibile ⇒ si richiede: più lento, mai sbagliato.
        """
        # Solo i nodi di cui si conosce la piena ordinaria (#200): per gli altri
        # il rapporto sarebbe comunque «non so», e chiederne la previsione
        # bruciava quota per migliaia di nodi in mare o senza fiume.
        noti = [i for i, r in enumerate(reference) if r is not None and r > 0.0]
        if not noti:
            return [None] * len(nodes)
        sotto = [nodes[i] for i in noti]
        picchi = await self._previsione_ewds(sotto)
        if picchi is not None:
            rapporti: list[float | None] = []
            for i, n in zip(noti, sotto, strict=True):
                ref = reference[i]
                rapporti.append(picchi[n] / ref if n in picchi and ref else None)
            return _espandi(len(nodes), noti, rapporti)
        key = _fluvial_key(sotto)
        cache = self._store()
        try:
            cached = await cache.get_json(key)
        except Exception as exc:
            log.warning(
                "integration.degraded",
                label="openmeteo.flood.fluvial_cache",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            cached = None
        if isinstance(cached, list) and len(cached) == len(noti):
            return _espandi(len(nodes), noti, [float(v) if v is not None else None for v in cached])

        ratios = await self._fluvial_by_node(sotto, reference=[reference[i] for i in noti])
        # Una risposta tutta vuota è un degrado, non un dato: metterla in
        # cache terrebbe l'AOI a secco per sei ore dopo un singolo 429.
        if any(r is not None for r in ratios):
            try:
                await cache.set_json(key, ratios, ttl_seconds=_FLUVIAL_TTL_SECONDS)
            except Exception as exc:
                log.warning(
                    "integration.degraded",
                    label="openmeteo.flood.fluvial_cache",
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
        return _espandi(len(nodes), noti, ratios)

    async def _previsione_ewds(
        self, nodes: list[tuple[float, float]]
    ) -> dict[tuple[float, float], float] | None:
        """Il picco per nodo dall'ultima corsa EWDS salvata, se è recente.

        ``None`` ⇒ nessuna corsa recente (o tabella irraggiungibile): si torna
        a Open-Meteo. È la stessa corsa GloFAS 4 che Open-Meteo serve, letta
        sulla stessa cella, quindi il rapporto non cambia significato.
        """
        cfg = get_settings().copernicus
        if self._previsioni is None and not cfg.attivo:
            return None
        leggi: _Previsioni
        if self._previsioni is not None:
            leggi = self._previsioni
        else:
            from limen.data.repos.glofas_repo import picchi

            leggi = picchi
        dal = datetime.now(UTC).date() - timedelta(days=cfg.eta_massima_giorni)
        try:
            return await leggi(nodes, dal=dal)
        except Exception as exc:
            log.warning(
                "integration.degraded",
                label="ewds.glofas.previsione_tabella",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return None

    async def _fluvial_by_node(
        self,
        nodes: list[tuple[float, float]],
        *,
        reference: list[float | None],
    ) -> list[float | None]:
        """Forecast peak discharge over each node's own ordinary high flow.

        Il riferimento è **del nodo**, non dell'AOI, ed è questo che rende il
        numero confrontabile fra corsi d'acqua di taglia diversa. La versione
        precedente rapportava il picco alla media dei 31 giorni precedenti e
        scartava i rigagnoli con una soglia relativa al massimo dell'AOI:
        misurato in Emilia-Romagna, il 10 % del Po vale 186 m³/s e lasciava
        vivi 4 nodi su 105 — Lamone, Senio e Montone, cioè i fiumi esondati
        nel 2023 e nel 2024, classificati come fossi (#108).

        Il filtro non serve più perché la patologia non c'è più. Sui due anni
        2023-2024 la quota di giorni-nodo sopra la soglia di normalità era
        ~40 % in **ogni** classe di portata — fossi e fiumi allo stesso modo —
        col rapporto sulla media mensile; col percentile del nodo scende al
        10-13 % ed è omogenea (Po 2 %).

        ``None`` dove il riferimento manca: "non so quanto è grande questo
        corso d'acqua" non è "il fiume è in secca".
        """
        results = await self.fetch_grid(
            flood_url(),
            nodes,
            {
                "daily": "river_discharge",
                "forecast_days": 7,
                "timezone": "UTC",
            },
            "openmeteo.flood.fluvial_grid",
        )
        if len(results) != len(nodes) or len(reference) != len(nodes):
            return [None] * len(nodes)
        out: list[float | None] = []
        for point, ref in zip(results, reference, strict=True):
            future = _floats((point.get("daily") or {}).get("river_discharge"))
            if ref is None or ref <= 0.0 or not future:
                out.append(None)
                continue
            out.append(max(future) / ref)
        return out

    async def _coastal(self, lon: float, lat: float) -> float | None:
        """Marine wave height normalised; None for inland points (no marine data).

        In cache come :meth:`_fluvial`: l'entroterra è una risposta, un degrado no.
        """
        key = _centroid_key("coastal", lon, lat)
        trovato, valore = await self._dalla_cache(key, "openmeteo.flood.coastal_cache")
        if trovato:
            return valore
        payload = await self._get(
            marine_url(),
            {
                "latitude": lat,
                "longitude": lon,
                "hourly": "wave_height",
                "forecast_days": 3,
                "timezone": "UTC",
            },
            "openmeteo.flood.coastal",
        )
        if payload is None:
            return None
        valore = _onde_norm(payload)
        await self._in_cache(
            key, valore, ttl=_COASTAL_TTL_SECONDS, label="openmeteo.flood.coastal_cache"
        )
        return valore
