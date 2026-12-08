"""Le correzioni dei fatti sul catalogo della verità (#884, §2-ter). Puro.

Una correzione non riscrive le fonti: è uno strato sopra il catalogo, letto da
``event_corrections`` (migrazione 128) e applicato da
:func:`limen.core.truth_quality.build_catalogue` dopo i doppioni e prima degli
episodi. Per ogni ``(pericolo, evento, campo)`` vale l'ultima correzione; un
ritorno indietro è una correzione nuova verso il valore di prima.

L'identità di un evento è ``<fonte>:<chiave>`` della segnalazione tenuta da
:func:`limen.core.catalogo_verita.deduplica`: la stessa coppia con cui
``truth_quality.origins`` ritrova la segnalazione dietro un evento.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, get_args

from limen.core.catalogo_verita import Configurazione, Evento, episodi, periodo_di
from limen.core.models.hazard import HazardType

CorrectionField = Literal["occurred_at", "istat_code", "duplicate_of", "independent"]
FIELDS: tuple[CorrectionField, ...] = get_args(CorrectionField)

CorrectionValue = datetime | str | bool | None

#: Prima di così una data è un errore di battitura, non un evento del catalogo.
_EARLIEST = datetime(1900, 1, 1, tzinfo=UTC)
#: Un evento «domani» è un fuso sbagliato da poco; oltre, una data sbagliata.
_FUTURE_SLACK = timedelta(days=1)

_TRUE = frozenset({"true", "1", "si", "sì", "yes"})
_FALSE = frozenset({"false", "0", "no"})
_NONE = frozenset({"", "null", "none"})


class CorrectionRejectedError(ValueError):
    """Campo, valore o evento che la correzione non può toccare."""


EventKey = tuple[HazardType, str]


@dataclass(frozen=True, slots=True)
class Correction:
    """Una riga del registro, già col valore nel suo tipo."""

    hazard: HazardType
    event_id: str
    field: CorrectionField
    value: CorrectionValue
    #: Per ``istat_code``: la regione (``aoi_id``) del comune nuovo, presa da ``comuni``.
    region: str | None = None


def event_id(e: Evento) -> str:
    return f"{e.fonte}:{e.chiave}"


def latest(corrections: Iterable[Correction]) -> dict[tuple[HazardType, str, str], Correction]:
    """L'ultima correzione per ``(pericolo, evento, campo)``; le righe arrivano in ordine."""
    out: dict[tuple[HazardType, str, str], Correction] = {}
    for c in corrections:
        out[(c.hazard, c.event_id, c.field)] = c
    return out


def _duplicates(last: Mapping[tuple[HazardType, str, str], Correction]) -> dict[EventKey, str]:
    return {
        (h, i): c.value
        for (h, i, f), c in last.items()
        if f == "duplicate_of" and isinstance(c.value, str)
    }


def _root(key: EventKey, dup: Mapping[EventKey, str], known: Iterable[EventKey]) -> EventKey | None:
    """L'evento in cui ``key`` finisce seguendo i ``duplicate_of``; ``None`` se manca o gira."""
    present = set(known)
    seen: set[EventKey] = set()
    while key in dup:
        if key in seen:
            return None
        seen.add(key)
        key = (key[0], dup[key])
    return key if key in present else None


def apply_corrections(
    events: Sequence[Evento], corrections: Sequence[Correction]
) -> tuple[list[Evento], frozenset[EventKey]]:
    """Gli eventi corretti e quelli che fanno episodio da soli.

    Data e comune si sostituiscono; un doppione si fonde nel suo evento come in
    :func:`~limen.core.catalogo_verita.fondi` (fonti unite, segnalazioni
    sommate, si tiene l'evento di destinazione) e, se la destinazione non c'è
    più, si toglie. Una correzione su un evento che non c'è non fa nulla."""
    last = latest(corrections)
    if not last:
        return list(events), frozenset()
    by_key: dict[EventKey, Evento] = {}
    for e in events:
        key = (e.hazard, event_id(e))
        t = last.get((*key, "occurred_at"))
        if t is not None and isinstance(t.value, datetime):
            e = replace(e, quando=t.value)
        c = last.get((*key, "istat_code"))
        if c is not None and isinstance(c.value, str) and c.region is not None:
            e = replace(e, istat=c.value, regione=c.region)
        by_key[key] = e

    dup = _duplicates(last)
    merged: dict[EventKey, list[Evento]] = defaultdict(list)
    for key, e in by_key.items():
        if key in dup:
            root = _root(key, dup, by_key)
            if root is not None:
                merged[root].append(e)
    out: list[Evento] = []
    for key, e in by_key.items():
        if key in dup:
            continue
        extra = merged.get(key)
        if extra:
            fonti = set(e.fonti).union(*(x.fonti for x in extra))
            e = replace(
                e,
                fonti=tuple(sorted(fonti)),
                segnalazioni=e.segnalazioni + sum(x.segnalazioni for x in extra),
            )
        out.append(e)
    out.sort(key=lambda e: (e.hazard.value, e.quando, e.istat))
    alone = frozenset(
        (h, i)
        for (h, i, f), c in last.items()
        if f == "independent" and c.value is True and (h, i) in by_key and (h, i) not in dup
    )
    return out, alone


def catalogue_episodes(
    events: Iterable[Evento], alone: frozenset[EventKey], cfg: Configurazione
) -> list[Evento]:
    """:func:`~limen.core.catalogo_verita.episodi`, con gli eventi ``alone`` in un episodio loro."""
    if not alone:
        return episodi(events, cfg)
    normal: list[Evento] = []
    single: list[Evento] = []
    for e in events:
        if (e.hazard, event_id(e)) in alone:
            day = e.quando.date()
            single.append(
                replace(
                    e,
                    episodio=f"{e.hazard.value}:{e.regione}:{e.quando:%Y-%m-%dT%H}:{event_id(e)}",
                    periodo=periodo_di(e.hazard, day, day, cfg),
                )
            )
        else:
            normal.append(e)
    out = episodi(normal, cfg) + single
    out.sort(key=lambda e: (e.hazard.value, e.quando, e.istat))
    return out


# --- validazione -----------------------------------------------------------


def as_field(name: str) -> CorrectionField:
    for f in FIELDS:
        if f == name:
            return f
    raise CorrectionRejectedError(f"campo non correggibile: {name}")


def parse_value(field: str, raw: Any, *, now: datetime) -> CorrectionValue:
    """Il valore nel tipo del campo; testo da CLI o JSON da MCP."""
    field = as_field(field)
    if field == "occurred_at":
        if isinstance(raw, datetime):
            when = raw
        else:
            try:
                when = datetime.fromisoformat(str(raw).strip())
            except ValueError as exc:
                raise CorrectionRejectedError(f"data non leggibile: {raw!r}") from exc
        if when.tzinfo is None:
            raise CorrectionRejectedError("la data deve avere il fuso (es. +02:00 o Z)")
        if not (_EARLIEST <= when <= now + _FUTURE_SLACK):
            raise CorrectionRejectedError(f"data fuori dal plausibile: {when.isoformat()}")
        return when
    if field == "istat_code":
        code = str(raw).strip() if raw is not None else ""
        if not code:
            raise CorrectionRejectedError("codice ISTAT vuoto")
        return code
    if field == "duplicate_of":
        if raw is None:
            return None
        target = str(raw).strip()
        return None if target.lower() in _NONE else target
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise CorrectionRejectedError(f"independent vuole vero o falso, non {raw!r}")


def to_json(value: CorrectionValue) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def from_json(field: str, value: Any) -> CorrectionValue:
    if field == "occurred_at" and isinstance(value, str):
        return datetime.fromisoformat(value)
    if isinstance(value, bool | str) or value is None:
        return value
    raise CorrectionRejectedError(f"{field}: valore nel registro non leggibile: {value!r}")


def _base_value(e: Evento, field: str) -> CorrectionValue:
    if field == "occurred_at":
        return e.quando
    if field == "istat_code":
        return e.istat
    if field == "duplicate_of":
        return None
    return False


@dataclass(frozen=True, slots=True)
class PlannedCorrection:
    """La correzione pronta da scrivere, col valore di prima nella vista corretta."""

    correction: Correction
    old_value: CorrectionValue
    new_value: CorrectionValue


def find_event(events: Sequence[Evento], ident: str) -> Evento:
    found = [e for e in events if event_id(e) == ident]
    if not found:
        raise CorrectionRejectedError(f"evento non nel catalogo: {ident}")
    if len(found) > 1:
        raise CorrectionRejectedError(f"evento ambiguo fra pericoli: {ident}")
    return found[0]


def plan_correction(
    events: Sequence[Evento],
    corrections: Sequence[Correction],
    ident: str,
    field: str,
    raw: Any,
    *,
    region: str | None,
    now: datetime,
) -> PlannedCorrection:
    """Valida una correzione contro il catalogo (prima delle correzioni) e il registro.

    ``events`` sono gli eventi dopo i doppioni e senza correzioni: l'identità
    di un evento resta la stessa anche dopo che è stato dichiarato doppione,
    così lo si può separare di nuovo. ``region`` è la regione del comune per
    ``istat_code`` (``None``: il comune non esiste)."""
    name = as_field(field)
    value = parse_value(name, raw, now=now)
    e = find_event(events, ident)
    last = latest(corrections)
    previous = last.get((e.hazard, ident, field))
    old = previous.value if previous is not None else _base_value(e, field)
    if field == "istat_code" and region is None:
        raise CorrectionRejectedError(f"comune non noto: {value}")
    if field == "duplicate_of" and isinstance(value, str):
        if value == ident:
            raise CorrectionRejectedError("un evento non è il doppione di sé stesso")
        target = find_event(events, value)
        if target.hazard is not e.hazard:
            raise CorrectionRejectedError("un doppione è dello stesso pericolo")
        dup = _duplicates(last)
        dup[(e.hazard, ident)] = value
        if _root((e.hazard, ident), dup, [(e.hazard, event_id(x)) for x in events]) is None:
            raise CorrectionRejectedError(f"{ident} → {value}: i doppioni girano in tondo")
    if old == value:
        raise CorrectionRejectedError(f"{field} vale già {to_json(value)!r}: niente da cambiare")
    correction = Correction(
        hazard=e.hazard,
        event_id=ident,
        field=name,
        value=value,
        region=region if field == "istat_code" else None,
    )
    return PlannedCorrection(correction=correction, old_value=old, new_value=value)


__all__ = [
    "FIELDS",
    "Correction",
    "CorrectionField",
    "CorrectionRejectedError",
    "CorrectionValue",
    "PlannedCorrection",
    "apply_corrections",
    "as_field",
    "catalogue_episodes",
    "event_id",
    "find_event",
    "from_json",
    "latest",
    "parse_value",
    "plan_correction",
    "to_json",
]
