"""Il kit di conformità del contratto meteo (#854).

Un fornitore entra in Limen solo se :func:`run_contract` non trova violazioni
(``limen.integrations.weather_contract``). Il kit non sa niente del filo: il
test di ogni fornitore scrive un :class:`ProviderHarness` che traduce la
verità canonica (:data:`CANONICAL`, :data:`ALL_MISSING`) nel formato della
sua fonte, con un trasporto finto, e costruisce il fornitore vero sopra.

La verità è scritta nelle unità e nella convenzione del contratto: un
fornitore che converte male, sposta l'ora o riempie di zeri un buco non
restituisce la verità, e il kit dice quale regola ha rotto.

Non è un modulo di test (niente prefisso ``test_``): lo importano i test.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

import structlog

from limen.integrations.weather import WeatherSource
from limen.integrations.weather_contract import (
    ContractViolation,
    check_provenance,
    check_sample,
)

#: I campi orari del contratto, confrontati uno per uno.
FIELDS = ("precipitation_mm", "temperature_c", "relative_humidity_pct", "wind_speed_kmh")

NODES: tuple[tuple[float, float], ...] = ((16.0, 40.0), (16.25, 40.5))
BBOX = (15.5, 39.5, 16.5, 40.5)
AOI_ID = "it-contract"
AS_OF = date(2026, 12, 1)
_TOLERANCE = 1e-6
DEGRADED = "integration.degraded"


@contextmanager
def degraded_events() -> Iterator[list[str]]:
    """Gli eventi loggati nel blocco, anche dai logger già in cache.

    ``capture_logs`` riconfigura structlog, ma un logger di modulo usato prima
    (``cache_logger_on_first_use``) tiene i processori vecchi e scrive sul suo
    ``PrintLogger``: si ascolta anche lì, sulla riga già resa.
    """
    seen: list[str] = []
    cls = structlog.PrintLogger
    original = cls.msg
    names = [n for n, v in vars(cls).items() if v is original]

    def spy(self: structlog.PrintLogger, message: str) -> None:
        seen.append(str(message))
        original(self, message)

    for name in names:
        setattr(cls, name, spy)
    try:
        with structlog.testing.capture_logs() as logs:
            yield seen
    finally:
        for name in names:
            setattr(cls, name, original)
        seen.extend(str(e.get("event")) for e in logs)


@dataclass(frozen=True, slots=True)
class TruthHour:
    """Un'ora come il contratto la vuole: ``end`` è la fine dell'ora, in UTC."""

    end: datetime
    precipitation_mm: float | None
    temperature_c: float | None
    relative_humidity_pct: float | None
    wind_speed_kmh: float | None


@dataclass(frozen=True, slots=True)
class Truth:
    name: str
    hours: tuple[TruthHour, ...]
    #: La pioggia giornaliera dei giorni fino ad :data:`AS_OF` compreso.
    daily_rain_mm: tuple[float | None, ...]

    @property
    def window(self) -> tuple[datetime, datetime]:
        return self.hours[0].end, self.hours[-1].end

    @property
    def antecedent_mm(self) -> float | None:
        """La somma dei giorni noti; ``None`` se nessuno è noto (mai ``0``)."""
        known = [v for v in self.daily_rain_mm if v is not None]
        return sum(known) if known else None


def _hour(h: int, *values: float | None) -> TruthHour:
    return TruthHour(datetime(2026, 12, 1, h, tzinfo=UTC), *values)


#: Uno zero vero (ora 1), ore bucate intere (3) e in parte (5, 6).
CANONICAL = Truth(
    name="canonical",
    hours=(
        _hour(1, 0.0, 8.5, 91.0, 12.6),
        _hour(2, 1.2, 9.0, 88.0, 14.4),
        _hour(3, None, None, None, None),
        _hour(4, 3.4, 10.1, 80.0, 18.0),
        _hour(5, 0.6, None, 77.0, 21.6),
        _hour(6, None, 11.0, 70.0, 7.2),
    ),
    daily_rain_mm=(5.0, None, 2.5),
)

#: La fonte risponde, ma senza un solo valore: niente di questo è «asciutto».
ALL_MISSING = Truth(
    name="all_missing",
    hours=tuple(_hour(h, None, None, None, None) for h in range(1, 7)),
    daily_rain_mm=(None, None, None),
)

TRUTHS = (CANONICAL, ALL_MISSING)


class ProviderHarness(Protocol):
    """Come il test di un fornitore lo mette davanti al kit."""

    def healthy(self, truth: Truth) -> WeatherSource:
        """Il fornitore su una fonte finta che serve ``truth`` nel suo formato."""
        ...

    def down(self) -> WeatherSource:
        """Il fornitore su una fonte che non risponde (errore di trasporto)."""
        ...


def _compare(
    samples: Sequence[Any], truth: Truth, fields: Sequence[str], *, where: str
) -> list[ContractViolation]:
    out: list[ContractViolation] = []
    for i, s in enumerate(samples):
        out.extend(check_sample(s, where=f"{where}[{i}]"))
    got = [s.timestamp for s in samples]
    want = [h.end for h in truth.hours]
    if got != want:
        shifted = [t - timedelta(hours=1) for t in want]
        why = "etichettate all'inizio dell'ora" if got == shifted else "ore diverse"
        out.append(ContractViolation("time_convention", f"{where}: {why}: {got} vs {want}"))
        return out
    for s, h in zip(samples, truth.hours, strict=True):
        for name in fields:
            value, expected = getattr(s, name), getattr(h, name)
            label = f"{where} {h.end:%H}h {name}"
            if expected is None:
                if value == 0:
                    out.append(ContractViolation("missing_as_zero", f"{label}: 0 per un mancante"))
                elif value is not None:
                    out.append(ContractViolation("invented_value", f"{label}: {value}"))
            elif value is None:
                out.append(ContractViolation("dropped_value", f"{label}: atteso {expected}"))
            elif abs(value - expected) > _TOLERANCE:
                out.append(ContractViolation("units", f"{label}: {value} invece di {expected}"))
    return out


async def _read[T](
    call: Callable[[], Awaitable[T]], *, where: str, out: list[ContractViolation]
) -> tuple[bool, T | None]:
    try:
        return True, await call()
    except Exception as exc:
        out.append(ContractViolation("raised_on_read", f"{where}: {type(exc).__name__}: {exc}"))
        return False, None


async def _check_healthy(source: WeatherSource, truth: Truth) -> list[ContractViolation]:
    out: list[ContractViolation] = []
    for endpoint in ("forecast", "archive"):
        out.extend(check_provenance(source.provenance(endpoint=endpoint), endpoint=endpoint))
    start, end = truth.window
    tag = truth.name

    ok, snap = await _read(
        lambda: source.centroid_snapshot(
            aoi_id=AOI_ID, bbox=BBOX, window_start=start, window_end=end
        ),
        where=f"{tag}.centroid_snapshot",
        out=out,
    )
    if ok and snap is None:
        out.append(ContractViolation("missing_series", f"{tag}.centroid_snapshot: None"))
    elif snap is not None:
        out.extend(_compare(snap.samples, truth, FIELDS, where=f"{tag}.centroid_snapshot"))

    for archive in (False, True):
        for read, fields in (
            (source.rain_grid, ("precipitation_mm",)),
            (source.fire_weather_grid, FIELDS),
        ):
            where = f"{tag}.{read.__name__}(archive={archive})"
            ok, grid = await _read(
                lambda read=read, archive=archive: read(
                    nodes=list(NODES), window_start=start, window_end=end, archive=archive
                ),
                where=where,
                out=out,
            )
            if not ok or grid is None:
                continue
            if len(grid) != len(NODES):
                out.append(ContractViolation("shape", f"{where}: {len(grid)} serie per 2 nodi"))
                continue
            for n, series in enumerate(grid):
                out.extend(_compare(series, truth, fields, where=f"{where}[node {n}]"))

    where = f"{tag}.antecedent_rain"
    ok, api = await _read(
        lambda: source.antecedent_rain(
            aoi_id=AOI_ID, bbox=BBOX, as_of=AS_OF, days=len(truth.daily_rain_mm)
        ),
        where=where,
        out=out,
    )
    expected = truth.antecedent_mm
    if ok:
        if expected is None and api == 0:
            out.append(ContractViolation("missing_as_zero", f"{where}: 0 senza un giorno noto"))
        elif expected is None and api is not None:
            out.append(ContractViolation("invented_value", f"{where}: {api}"))
        elif expected is not None and api is None:
            out.append(ContractViolation("dropped_value", f"{where}: atteso {expected}"))
        elif expected is not None and api is not None and abs(api - expected) > _TOLERANCE:
            out.append(ContractViolation("units", f"{where}: {api} invece di {expected}"))
    return out


async def _check_down(source: WeatherSource) -> list[ContractViolation]:
    out: list[ContractViolation] = []
    start, end = CANONICAL.window
    reads: list[tuple[str, Callable[[], Awaitable[Any]], Callable[[Any], bool]]] = [
        (
            "centroid_snapshot",
            lambda: source.centroid_snapshot(
                aoi_id=AOI_ID, bbox=BBOX, window_start=start, window_end=end
            ),
            lambda v: v is None,
        ),
        (
            "antecedent_rain",
            lambda: source.antecedent_rain(aoi_id=AOI_ID, bbox=BBOX, as_of=AS_OF, days=3),
            lambda v: v is None,
        ),
        (
            "rain_grid",
            lambda: source.rain_grid(nodes=list(NODES), window_start=start, window_end=end),
            lambda v: v == [[] for _ in NODES],
        ),
        (
            "fire_weather_grid",
            lambda: source.fire_weather_grid(nodes=list(NODES), window_start=start, window_end=end),
            lambda v: v == [[] for _ in NODES],
        ),
    ]
    for name, call, is_neutral in reads:
        where = f"down.{name}"
        with degraded_events() as logs:
            ok, value = await _read(call, where=where, out=out)
        if not ok:
            continue
        if not is_neutral(value):
            out.append(ContractViolation("not_neutral", f"{where}: {value!r}"))
        if not any(DEGRADED in line for line in logs):
            out.append(
                ContractViolation("no_degraded_log", f"{where}: nessun integration.degraded")
            )
    return out


async def run_contract(harness: ProviderHarness) -> list[ContractViolation]:
    """Tutte le violazioni del contratto, in ordine; vuota se il fornitore è conforme."""
    out: list[ContractViolation] = []
    for truth in TRUTHS:
        out.extend(await _check_healthy(harness.healthy(truth), truth))
    out.extend(await _check_down(harness.down()))
    return out


def codes(violations: Sequence[ContractViolation]) -> set[str]:
    return {v.code for v in violations}


__all__ = [
    "ALL_MISSING",
    "AS_OF",
    "CANONICAL",
    "NODES",
    "TRUTHS",
    "ProviderHarness",
    "Truth",
    "TruthHour",
    "codes",
    "run_contract",
]
