"""Le correzioni dei fatti sul catalogo della verità (#884, §2-ter). Puro.

Una correzione non riscrive le fonti: è uno strato sopra il catalogo, letto da
``event_corrections`` (migrazione 128) e applicato da
:func:`limen.core.truth_quality.build_catalogue`. Per ogni ``(pericolo,
evento, campo)`` vale l'ultima correzione; un ritorno indietro è una
correzione nuova verso il valore di prima.

L'identità di un evento è ``<fonte>:<chiave>`` di una sua segnalazione: quella
tenuta da :func:`~limen.core.catalogo_verita.fondi` (la stessa coppia con cui
``truth_quality.origins`` la ritrova) o una qualunque del suo gruppo di
doppioni. Così una correzione resta attaccata al suo evento anche quando una
fonte nuova cambia la segnalazione tenuta.

I campi:

* ``occurred_at``, ``istat_code``: il momento e il comune dell'evento;
* ``duplicate_of``: l'evento si fonde in un altro, come due doppioni;
* ``independent``: la fonte dell'evento è (vero) o non è (falso) indipendente
  dalla taratura del motore; lo legge il filtro ``LIMEN_TRUTH_INDEPENDENT_ONLY``.

Una correzione che non trova più il suo evento non sparisce in silenzio:
:class:`CorrectionReport` la dice ``filtered`` (l'evento c'è, ma un filtro lo
ha tolto) o ``orphaned`` (non c'è più).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from dataclasses import field as dc_field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, get_args

from limen.core.catalogo_verita import (
    Configurazione,
    Evento,
    Segnalazione,
    deduplica,
    fondi,
    gruppi_doppioni,
)
from limen.core.models.hazard import HazardType

if TYPE_CHECKING:
    from limen.core.truth_quality import TruthQuality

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

#: Fonti la cui chiave è ``<riferimento>:<istat>``: una verifica di cronaca
#: (``verifiche_eventi.comuni``) o un'attivazione EMS su più comuni. Gli altri
#: comuni dello stesso riferimento sono quelli in cui l'evento può spostarsi.
_MULTI_COMUNE_SOURCES = frozenset({"cronaca", "ems"})

AI_PREFIX = "ai:"

#: La precisione di luogo di un evento spostato da una correzione di comune: di
#: lui si sa il comune, non il punto (la cella scelta è la più vicina al punto
#: della fonte, che stava in un altro comune). È il codice che ITALICA scrive
#: per un evento localizzato al comune; vale nella vista corretta, mai sulla riga.
RELOCATED_GEOGRAPHIC_ACCURACY = "P10"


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
    #: Per ``istat_code``: la regione (``aoi_id``) del comune nuovo, presa da
    #: ``comuni``; ``None`` se il comune non c'è più.
    region: str | None = None
    #: L'``id`` della riga del registro (``None`` per una correzione non ancora scritta).
    id: int | None = None


@dataclass(frozen=True, slots=True)
class CorrectionReport:
    """Che fine hanno fatto le correzioni in vigore, per id del registro.

    Ogni correzione in vigore (l'ultima per pericolo, segnalazione e campo)
    sta in uno e un solo gruppo: la somma è il registro in vigore."""

    applied: tuple[int, ...] = ()
    #: L'evento c'è nelle fonti, ma un filtro (indipendenza o qualità) lo ha tolto.
    filtered: tuple[int, ...] = ()
    #: L'evento (o la destinazione del doppione, o il comune) non c'è più.
    orphaned: tuple[int, ...] = ()
    #: Un'altra segnalazione dello stesso evento ha una correzione più recente
    #: sullo stesso campo: vince quella.
    superseded: tuple[int, ...] = ()
    #: Valida, ma non cambia niente: ``independent`` col filtro spento, un
    #: doppione di un evento del suo stesso gruppo, data o comune di un evento
    #: fuso in un altro.
    no_effect: tuple[int, ...] = ()
    #: Per evento del catalogo, le correzioni applicate che lo toccano: servono
    #: a spostarle in ``filtered`` se il filtro di qualità lo toglie.
    by_event: dict[EventKey, tuple[int, ...]] = dc_field(
        default_factory=dict, compare=False, repr=False
    )

    def as_dict(self, invalid: Iterable[int] = ()) -> dict[str, list[int]]:
        return {
            "corrections_applied": list(self.applied),
            "corrections_filtered": list(self.filtered),
            "corrections_orphaned": list(self.orphaned),
            "corrections_superseded": list(self.superseded),
            "corrections_no_effect": list(self.no_effect),
            "corrections_invalid": list(invalid),
        }

    def dropped(self, events: Iterable[EventKey]) -> CorrectionReport:
        """Le correzioni applicate a eventi tolti dopo (filtro di qualità) diventano filtrate."""
        moved = {i for k in events for i in self.by_event.get(k, ())}
        if not moved:
            return self
        return replace(
            self,
            applied=tuple(i for i in self.applied if i not in moved),
            filtered=tuple(sorted({*self.filtered, *moved})),
        )


def event_id(e: Evento) -> str:
    return f"{e.fonte}:{e.chiave}"


def report_id(r: Segnalazione) -> str:
    return f"{r.fonte}:{r.chiave}"


def effective(corrections: Iterable[Correction]) -> list[Correction]:
    """L'ultima correzione per ``(pericolo, evento, campo)``, nell'ordine del registro."""
    rows = list(corrections)
    last: dict[tuple[HazardType, str, str], int] = {}
    for i, c in enumerate(rows):
        last[(c.hazard, c.event_id, c.field)] = i
    return [rows[i] for i in sorted(last.values())]


def corrections_digest(corrections: Iterable[Correction]) -> str:
    """SHA-256 delle correzioni in vigore, in JSON canonico."""
    body = json.dumps(
        [[c.hazard.value, c.event_id, c.field, to_json(c.value)] for c in effective(corrections)],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class _Groups:
    """I gruppi di doppioni: l'evento di ognuno e ogni segnalazione → il suo evento."""

    events: dict[EventKey, Evento]
    members: dict[EventKey, EventKey]
    reports: dict[EventKey, list[Segnalazione]]


def _groups(reports: Iterable[Segnalazione], cfg: Configurazione) -> _Groups:
    events: dict[EventKey, Evento] = {}
    members: dict[EventKey, EventKey] = {}
    grouped: dict[EventKey, list[Segnalazione]] = {}
    for g in gruppi_doppioni(reports, cfg):
        e = fondi(g, cfg)
        key = (e.hazard, event_id(e))
        events[key] = e
        grouped[key] = g
        for r in g:
            members[(r.hazard, report_id(r))] = key
    return _Groups(events, members, grouped)


def _resolve(
    corrections: Iterable[Correction], members: Mapping[EventKey, EventKey]
) -> dict[tuple[EventKey, str], Correction]:
    """Le correzioni in vigore per ``(evento, campo)``; vince l'ultima, da qualunque membro."""
    out: dict[tuple[EventKey, str], Correction] = {}
    for c in effective(corrections):
        key = members.get((c.hazard, c.event_id))
        if key is not None:
            out[(key, c.field)] = c
    return out


def independence_overrides(
    reports: Sequence[Segnalazione], cfg: Configurazione, corrections: Sequence[Correction]
) -> dict[EventKey, bool]:
    """L'indipendenza forzata, per ogni segnalazione del gruppo di un evento corretto.

    Le chiavi sono ``(pericolo, <fonte>:<chiave>)`` delle segnalazioni. Il
    gruppo è quello delle fonti intere, senza filtri: è lì che la correzione è
    stata validata."""
    if not any(c.field == "independent" for c in corrections):
        return {}
    groups = _groups(reports, cfg)
    by_event = {
        key: c.value
        for (key, f), c in _resolve(corrections, groups.members).items()
        if f == "independent" and isinstance(c.value, bool)
    }
    return {m: by_event[k] for m, k in groups.members.items() if k in by_event}


def _root(key: EventKey, dup: Mapping[EventKey, EventKey]) -> EventKey | None:
    """L'evento in cui ``key`` finisce seguendo i doppioni; ``None`` se gira in tondo."""
    seen: set[EventKey] = set()
    while key in dup:
        if key in seen:
            return None
        seen.add(key)
        key = dup[key]
    return key


def corrected_events(
    kept: Sequence[Segnalazione],
    everything: Sequence[Segnalazione],
    cfg: Configurazione,
    corrections: Sequence[Correction],
    *,
    independence_filter: bool = False,
) -> tuple[list[Evento], CorrectionReport]:
    """Gli eventi dalle segnalazioni ``kept``, con le correzioni, e che fine hanno fatto.

    ``everything`` sono le segnalazioni prima dei filtri: distinguono una
    correzione su un evento filtrato da una orfana. Senza correzioni è
    esattamente :func:`~limen.core.catalogo_verita.deduplica`.

    Data e comune si sostituiscono; un doppione si fonde nel suo evento come in
    :func:`~limen.core.catalogo_verita.fondi` (fonti unite, segnalazioni
    sommate, si tiene l'evento di destinazione). Un doppione la cui
    destinazione manca, o che gira in tondo, **resta** com'è: un evento vero
    non si perde per una correzione rimasta senza appoggio. ``independent``
    agisce prima, sulle segnalazioni (``truth_quality.independent_reports``):
    qui si conta soltanto, applicata se ``independence_filter`` è acceso."""
    if not corrections:
        return deduplica(kept, cfg), CorrectionReport()
    groups = _groups(kept, cfg)
    known = {(r.hazard, report_id(r)) for r in everything}
    in_force = effective(corrections)
    full = _groups(everything, cfg) if any(c.field == "independent" for c in in_force) else None
    applied: list[int] = []
    filtered: list[int] = []
    orphaned: list[int] = []
    superseded: list[int] = []
    no_effect: list[int] = []

    def _miss(c: Correction, ident: str) -> None:
        if c.id is not None:
            (filtered if (c.hazard, ident) in known else orphaned).append(c.id)

    def _put(table: dict[tuple[EventKey, str], Correction], k: EventKey, c: Correction) -> None:
        previous = table.get((k, c.field))
        if previous is not None and previous.id is not None:
            superseded.append(previous.id)
        table[(k, c.field)] = c

    resolved: dict[tuple[EventKey, str], Correction] = {}
    independent: dict[tuple[EventKey, str], Correction] = {}
    for c in in_force:
        if c.field == "independent":
            full_key = full.members.get((c.hazard, c.event_id)) if full is not None else None
            if full_key is None:
                if c.id is not None:
                    orphaned.append(c.id)
            else:
                _put(independent, full_key, c)
            continue
        key = groups.members.get((c.hazard, c.event_id))
        if key is None:
            _miss(c, c.event_id)
            continue
        if c.field == "istat_code" and c.region is None:
            if c.id is not None:
                orphaned.append(c.id)
            continue
        if (
            c.field == "duplicate_of"
            and isinstance(c.value, str)
            and (c.hazard, c.value) not in groups.members
        ):
            _miss(c, c.value)
            continue
        _put(resolved, key, c)

    dup: dict[EventKey, EventKey] = {}
    for (key, f), c in list(resolved.items()):
        if f == "duplicate_of" and isinstance(c.value, str):
            target = groups.members[(c.hazard, c.value)]
            if target == key:
                resolved.pop((key, f))
                if c.id is not None:
                    no_effect.append(c.id)
            else:
                dup[key] = target
    roots = {key: _root(key, dup) for key in dup}
    for key, root in roots.items():
        if root is None:
            c = resolved.pop((key, "duplicate_of"))
            if c.id is not None:
                orphaned.append(c.id)

    def _final(key: EventKey) -> EventKey:
        root = roots.get(key)
        return key if root is None else root

    by_event: dict[EventKey, list[int]] = {}
    for (key, f), c in resolved.items():
        if c.id is None:
            continue
        if f in ("occurred_at", "istat_code") and roots.get(key) is not None:
            no_effect.append(c.id)
            continue
        applied.append(c.id)
        by_event.setdefault(_final(key), []).append(c.id)
    for (full_key, _f), c in independent.items():
        if c.id is None:
            continue
        if not independence_filter:
            no_effect.append(c.id)
            continue
        applied.append(c.id)
        members = full.reports[full_key] if full is not None else []
        here = next(
            (
                groups.members[(r.hazard, report_id(r))]
                for r in members
                if (r.hazard, report_id(r)) in groups.members
            ),
            None,
        )
        if here is not None:
            by_event.setdefault(_final(here), []).append(c.id)

    by_key: dict[EventKey, Evento] = {}
    for key, e in groups.events.items():
        t = resolved.get((key, "occurred_at"))
        if t is not None and isinstance(t.value, datetime):
            e = replace(e, quando=t.value)
        ic = resolved.get((key, "istat_code"))
        if ic is not None and isinstance(ic.value, str) and ic.region is not None:
            e = replace(
                e,
                istat=ic.value,
                regione=ic.region,
                precisione_luogo=RELOCATED_GEOGRAPHIC_ACCURACY,
            )
        by_key[key] = e

    merged: dict[EventKey, list[Evento]] = {}
    for key, root in roots.items():
        if root is not None:
            merged.setdefault(root, []).append(by_key[key])
    out: list[Evento] = []
    for key, e in by_key.items():
        if roots.get(key) is not None:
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
    return out, CorrectionReport(
        applied=tuple(sorted(applied)),
        filtered=tuple(sorted(filtered)),
        orphaned=tuple(sorted(orphaned)),
        superseded=tuple(sorted(superseded)),
        no_effect=tuple(sorted(no_effect)),
        by_event={k: tuple(v) for k, v in by_event.items()},
    )


# --- le stesse correzioni, sulle righe delle fonti --------------------------


@dataclass(frozen=True, slots=True)
class ReportOverlay:
    """Cosa le correzioni fanno a una segnalazione, attraverso il suo evento.

    Per chi misura sulle righe delle fonti (una frana nella sua cella) e non
    sugli eventi del catalogo: ``limen backtest``, le etichette del feature
    store. ``merged``: l'evento è doppione di un altro e non conta da sé."""

    occurred_at: datetime | None = None
    istat: str | None = None
    region: str | None = None
    merged: bool = False


def report_overlays(
    reports: Sequence[Segnalazione],
    cfg: Configurazione,
    corrections: Sequence[Correction],
    hazard: HazardType,
    *,
    external: Collection[str] = (),
) -> dict[str, ReportOverlay]:
    """Per ``<fonte>:<chiave>``, l'effetto delle correzioni in vigore sulle
    segnalazioni di ``hazard`` il cui evento ne ha almeno una.

    ``external``: gli id ``<fonte>:<chiave>`` di ``hazard`` che stanno in un
    altro registro (una frana di ITALICA per una verifica di cronaca). Un
    doppione dichiarato verso uno di loro si fonde come verso una segnalazione
    di ``reports``: la correzione l'ha scritta qualcuno, ed è nel registro.

    Le stesse regole di :func:`corrected_events`: l'ultima correzione per
    evento e campo, da qualunque segnalazione del gruppo; ogni segnalazione del
    gruppo prende data e comune corretti dell'evento; un doppione con la
    destinazione presente (e senza giri in tondo) si fonde, e allora data e
    comune non contano; un comune senza regione è orfano. Non c'è la
    deduplica automatica del catalogo né ``independent``: chi legge le righe
    tiene il proprio insieme di verità, e senza correzioni non cambia niente."""
    in_force = [c for c in corrections if c.hazard is hazard and c.field != "independent"]
    if not in_force:
        return {}
    groups = _groups([r for r in reports if r.hazard is hazard], cfg)
    resolved = _resolve(in_force, groups.members)
    dup: dict[EventKey, EventKey] = {}
    outside: set[EventKey] = set()
    for (key, f), c in resolved.items():
        if f == "duplicate_of" and isinstance(c.value, str):
            target = groups.members.get((hazard, c.value))
            if target is not None and target != key:
                dup[key] = target
            elif target is None and c.value in external:
                outside.add(key)
    out: dict[str, ReportOverlay] = {}
    for key, members in groups.reports.items():
        if key in outside or (key in dup and _root(key, dup) is not None):
            overlay = ReportOverlay(merged=True)
        else:
            t = resolved.get((key, "occurred_at"))
            ic = resolved.get((key, "istat_code"))
            when = t.value if t is not None and isinstance(t.value, datetime) else None
            istat: str | None = None
            region: str | None = None
            if ic is not None and isinstance(ic.value, str) and ic.region is not None:
                istat, region = ic.value, ic.region
            if when is None and istat is None:
                continue
            overlay = ReportOverlay(occurred_at=when, istat=istat, region=region)
        for r in members:
            out[report_id(r)] = overlay
    return out


@dataclass(frozen=True, slots=True)
class EventCell:
    """Un evento di una fonte nella sua cella della griglia."""

    event_id: str
    cell_id: str
    aoi_id: str
    occurred_at: datetime
    temporal_accuracy: str | None = None
    #: Il centroide della cella, per chi ne ha bisogno (il blocco spaziale).
    lon: float | None = None
    lat: float | None = None


@dataclass(frozen=True, slots=True)
class CellPlace:
    """La cella in cui finisce un evento col comune corretto."""

    cell_id: str
    aoi_id: str
    lon: float | None = None
    lat: float | None = None


def overlay_event_cells(
    rows: Iterable[EventCell],
    overlays: Mapping[str, ReportOverlay],
    relocated: Mapping[str, CellPlace],
) -> list[EventCell]:
    """Le righe evento-cella con le correzioni, per id dell'evento.

    Un doppione esce; una data corretta sostituisce quella della fonte; un
    evento con il comune corretto lascia le sue celle per la sola cella di
    ``relocated`` (la cella del comune nuovo più vicina al punto della fonte),
    o esce se il comune nuovo non ha celle. Le righe senza correzioni passano
    tali e quali, nell'ordine dato."""
    out: list[EventCell] = []
    moved_done: set[str] = set()
    for row in rows:
        ov = overlays.get(row.event_id)
        if ov is None:
            out.append(row)
            continue
        if ov.merged:
            continue
        if ov.istat is not None:
            if row.event_id in moved_done:
                continue
            moved_done.add(row.event_id)
            target = relocated.get(row.event_id)
            if target is None:
                continue
            row = replace(
                row,
                cell_id=target.cell_id,
                aoi_id=target.aoi_id,
                lon=target.lon,
                lat=target.lat,
            )
        if ov.occurred_at is not None:
            row = replace(row, occurred_at=ov.occurred_at)
        out.append(row)
    return out


# --- le stesse correzioni, sulle righe del registro delle verifiche ---------

#: Le fonti con cui il catalogo della verità legge una verifica
#: (``catalogo_verita_repo``): una frana dalla sua riga di ``landslide_events``
#: (``stampa:<slug>``), gli altri pericoli per comune (``<slug>:<istat>``).
VERIFICATION_LANDSLIDE_SOURCE = "stampa"
VERIFICATION_PRESS_SOURCE = "cronaca"


def verification_reports(
    slug: str,
    hazard: HazardType,
    evento_at: datetime,
    comuni: Sequence[str],
    precisione_ora: str | None,
) -> list[Segnalazione]:
    """Le segnalazioni di una verifica con l'identità del catalogo della verità.

    Una frana è un evento solo (``stampa:stampa:<slug>``), nel suo primo
    comune; gli altri pericoli hanno una segnalazione per comune. La regione
    non serve qui: la porta la correzione di comune."""
    if hazard is HazardType.LANDSLIDE:
        places: Sequence[str] = comuni[:1]
        source = VERIFICATION_LANDSLIDE_SOURCE
        keys = [f"{VERIFICATION_LANDSLIDE_SOURCE}:{slug}"]
    else:
        places = list(dict.fromkeys(comuni))
        source, keys = VERIFICATION_PRESS_SOURCE, [f"{slug}:{istat}" for istat in places]
    return [
        Segnalazione(hazard, source, key, evento_at, istat, "", precisione_ora, None)
        for key, istat in zip(keys, places, strict=True)
    ]


@dataclass(frozen=True, slots=True)
class VerificationRef:
    """Quello che serve di una verifica per leggerne le correzioni."""

    slug: str
    hazard: HazardType
    evento_at: datetime
    comuni: tuple[str, ...]
    precisione_ora: str | None


@dataclass(frozen=True, slots=True)
class VerificationOverlay:
    """Cosa le correzioni fanno a una verifica.

    ``merged``: doppione di un altro evento, non conta da sé. Altrimenti la
    data corretta (``None`` = invariata) e i comuni corretti (``None`` =
    invariati). Una verifica con data o comuni corretti ha una misura
    congelata che non descrive più l'evento: chi conta la tiene fuori."""

    merged: bool = False
    occurred_at: datetime | None = None
    comuni: tuple[str, ...] | None = None


def verification_overlays(
    rows: Iterable[VerificationRef],
    cfg: Configurazione,
    corrections: Sequence[Correction],
    *,
    external: Mapping[HazardType, Collection[str]] | None = None,
) -> dict[str, VerificationOverlay]:
    """Per slug, l'effetto delle correzioni in vigore sulle verifiche che ne hanno.

    Le regole di :func:`report_overlays` sulle segnalazioni di
    :func:`verification_reports` (le stesse di ``limen production-check``):
    una frana col comune corretto sta in quel solo comune; per gli altri
    pericoli il comune di ogni segnalazione è sostituito, e una segnalazione
    doppione esce, anche quando è doppione di un evento di un altro registro
    che c'è ancora (``external``, per pericolo: vedi
    :func:`outside_duplicate_targets`). Senza correzioni il dizionario è vuoto."""
    if not corrections:
        return {}
    by_hazard: dict[HazardType, list[tuple[VerificationRef, list[Segnalazione]]]] = {}
    for r in rows:
        if r.comuni:
            reports = verification_reports(
                r.slug, r.hazard, r.evento_at, r.comuni, r.precisione_ora
            )
            by_hazard.setdefault(r.hazard, []).append((r, reports))
    out: dict[str, VerificationOverlay] = {}
    for hazard, items in by_hazard.items():
        overlays = report_overlays(
            [s for _, reports in items for s in reports],
            cfg,
            corrections,
            hazard,
            external=(external or {}).get(hazard, ()),
        )
        if not overlays:
            continue
        for r, reports in items:
            mine = [(s, overlays.get(report_id(s))) for s in reports]
            if all(ov is None for _, ov in mine):
                continue
            kept = [(s, ov) for s, ov in mine if ov is None or not ov.merged]
            if not kept:
                out[r.slug] = VerificationOverlay(merged=True)
                continue
            when = next((ov.occurred_at for _, ov in kept if ov and ov.occurred_at), None)
            if hazard is HazardType.LANDSLIDE:
                ov0 = kept[0][1]
                places = (ov0.istat,) if ov0 is not None and ov0.istat else r.comuni
            else:
                places = tuple(
                    dict.fromkeys(ov.istat if ov and ov.istat else s.istat for s, ov in kept)
                )
            same = tuple(dict.fromkeys(places)) == tuple(dict.fromkeys(r.comuni))
            if when is None and same:
                continue
            out[r.slug] = VerificationOverlay(
                occurred_at=when, comuni=None if same else tuple(places)
            )
    return out


def outside_duplicate_targets(
    rows: Iterable[VerificationRef], corrections: Sequence[Correction]
) -> dict[HazardType, set[str]]:
    """Per pericolo, le destinazioni dei doppioni di una verifica che non sono
    verifiche: eventi di un altro registro (ITALICA, EMS, EFFIS, catasti).

    Chi legge il registro delle verifiche le cerca nel catalogo e passa a
    :func:`verification_overlays` quelle che ci sono ancora. Vuoto (il caso
    comune) ⇒ non serve leggere altro. Una destinazione che è a sua volta una
    verifica non è «esterna» anche se ``rows`` non la contiene (chi legge un
    sottoinsieme, come ``measure-radar``): fuori da ``rows`` non si misura, e il
    doppione non deve togliere dalla misura l'unica delle due che c'è."""
    mine: dict[HazardType, set[str]] = {}
    for r in rows:
        if r.comuni:
            for s in verification_reports(
                r.slug, r.hazard, r.evento_at, r.comuni, r.precisione_ora
            ):
                mine.setdefault(r.hazard, set()).add(report_id(s))
    out: dict[HazardType, set[str]] = {}
    for c in effective(corrections):
        if (
            c.field == "duplicate_of"
            and isinstance(c.value, str)
            and c.event_id in mine.get(c.hazard, ())
            and c.value not in mine[c.hazard]
            and not _is_verification(c.hazard, c.value)
        ):
            out.setdefault(c.hazard, set()).add(c.value)
    return out


def _is_verification(hazard: HazardType, ident: str) -> bool:
    if hazard is HazardType.LANDSLIDE:
        return ident.startswith(f"{VERIFICATION_LANDSLIDE_SOURCE}:{VERIFICATION_LANDSLIDE_SOURCE}:")
    return ident.startswith(f"{VERIFICATION_PRESS_SOURCE}:")


# --- le stesse correzioni, sui poligoni dei backtest per cella --------------

#: Le fonti a poligono che i backtest per cella leggono con la stessa identità
#: del catalogo: ``flood_events`` (``ems:<attivazione>:<istat>``, un evento per
#: attivazione e comune) e ``catasti_incendi`` (``catasti:<id>``, un poligono per
#: evento). EFFIS no: il catalogo legge ``nrt.ba.poly``, il backtest
#: ``v_fire_perimeters`` (``ms:modis.ba.poly``), e gli id dei due strati non sono
#: la stessa cosa.
POLYGON_SOURCES: Mapping[HazardType, str] = {
    HazardType.FLOOD: "ems",
    HazardType.WILDFIRE: "catasti",
}


def polygon_date_moves(
    reports: Sequence[Segnalazione],
    cfg: Configurazione,
    corrections: Sequence[Correction],
    hazard: HazardType,
) -> dict[str, timedelta]:
    """Per ``<fonte>:<chiave>`` delle segnalazioni a poligono di ``hazard``,
    di quanto la data corretta sposta il loro evento.

    Le regole di :func:`report_overlays`, con una differenza voluta: il
    poligono è una misura (acqua vista dal satellite, un'area bruciata
    rilevata), non una segnalazione. Un doppione **resta** con le sue celle,
    perché un backtest per cella conta una cella una volta sola, alla data più
    vecchia; un comune corretto non sposta il poligono, che sta dove è stato
    misurato. Resta la data: ``chiave`` → spostamento dalla data della fonte."""
    source = POLYGON_SOURCES.get(hazard)
    if source is None:
        return {}
    overlays = report_overlays(reports, cfg, corrections, hazard)
    out: dict[str, timedelta] = {}
    for r in reports:
        if r.hazard is not hazard or r.fonte != source:
            continue
        ov = overlays.get(report_id(r))
        if ov is None or ov.merged or ov.occurred_at is None:
            continue
        if ov.occurred_at != r.quando:
            out[report_id(r)] = ov.occurred_at - r.quando
    return out


def shifted_polygons(
    rows: Iterable[tuple[str, str, datetime]], moves: Mapping[str, timedelta]
) -> dict[str, datetime]:
    """Per id del poligono, la data corretta: ``rows`` sono ``(id del poligono,
    <fonte>:<chiave> della sua segnalazione, data della fonte)``.

    Tutti i poligoni dello stesso evento si spostano dello stesso intervallo:
    i prodotti di monitoraggio di un'attivazione tengono la loro distanza."""
    return {pid: when + moves[rid] for pid, rid, when in rows if rid in moves}


# --- validazione -----------------------------------------------------------


def as_field(name: str) -> CorrectionField:
    for f in FIELDS:
        if f == name:
            return f
    raise CorrectionRejectedError(f"campo non correggibile: {name}")


def parse_value(field: str, raw: Any, *, now: datetime) -> CorrectionValue:
    """Il valore nel tipo del campo: testo da CLI, JSON da MCP o dal registro."""
    name = as_field(field)
    if name == "occurred_at":
        if isinstance(raw, datetime):
            when = raw
        elif isinstance(raw, str):
            try:
                when = datetime.fromisoformat(raw.strip())
            except ValueError as exc:
                raise CorrectionRejectedError(f"data non leggibile: {raw!r}") from exc
        else:
            raise CorrectionRejectedError(f"data non leggibile: {raw!r}")
        if when.tzinfo is None:
            raise CorrectionRejectedError("la data deve avere il fuso (es. +02:00 o Z)")
        if not (_EARLIEST <= when <= now + _FUTURE_SLACK):
            raise CorrectionRejectedError(f"data fuori dal plausibile: {when.isoformat()}")
        return when
    if name == "istat_code":
        if not isinstance(raw, str) or not raw.strip():
            raise CorrectionRejectedError(f"codice ISTAT non valido: {raw!r}")
        return raw.strip()
    if name == "duplicate_of":
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise CorrectionRejectedError(f"duplicate_of vuole <fonte>:<chiave>, non {raw!r}")
        target = raw.strip()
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


@dataclass(frozen=True, slots=True)
class PlannedCorrection:
    """La correzione pronta da scrivere, col valore di prima nella vista corretta."""

    correction: Correction
    old_value: CorrectionValue
    new_value: CorrectionValue
    #: Sposta l'evento (o lo fonde) oltre l'inizio di un periodo sigillato aperto.
    crosses_holdout: bool = False


def _find(groups: _Groups, ident: str, hazard: HazardType | None) -> EventKey:
    found = [
        groups.members[(h, ident)]
        for h in HazardType
        if (h, ident) in groups.members and (hazard is None or h is hazard)
    ]
    if not found:
        raise CorrectionRejectedError(f"evento non nel catalogo: {ident}")
    if len(found) > 1:
        raise CorrectionRejectedError(f"evento in più pericoli, indica quale: {ident}")
    return found[0]


def _ref(r: Segnalazione) -> tuple[HazardType, str, str] | None:
    if r.fonte not in _MULTI_COMUNE_SOURCES or ":" not in r.chiave:
        return None
    return (r.hazard, r.fonte, r.chiave.rsplit(":", 1)[0])


def allowed_comuni(group: Sequence[Segnalazione], reports: Iterable[Segnalazione]) -> set[str]:
    """I comuni dell'evento: quelli del gruppo e, per cronaca ed EMS, quelli dello stesso
    riferimento (i ``comuni`` della verifica, i comuni dell'attivazione)."""
    refs = {ref for r in group if (ref := _ref(r)) is not None}
    out = {r.istat for r in group}
    if refs:
        out |= {r.istat for r in reports if _ref(r) in refs}
    return out


def _side(day: date, start: date | None) -> bool | None:
    return None if start is None else day < start


def plan_correction(
    reports: Sequence[Segnalazione],
    cfg: Configurazione,
    tq: TruthQuality,
    corrections: Sequence[Correction],
    ident: str,
    field: str,
    raw: Any,
    *,
    actor: str,
    region: str | None,
    now: datetime,
    hazard: HazardType | None = None,
    sealed: Mapping[str, date] | None = None,
) -> PlannedCorrection:
    """Valida una correzione contro le fonti, il registro e i periodi sigillati.

    Gli eventi sono quelli dei doppioni sulle fonti intere, senza correzioni:
    l'identità di un evento resta la stessa anche dopo che è stato dichiarato
    doppione, così lo si può separare di nuovo. Il valore di prima è quello
    della vista corretta. ``region`` è la regione del comune per
    ``istat_code`` (``None``: il comune non esiste). ``sealed`` sono gli inizi
    dei periodi sigillati aperti, per pericolo: l'AI (``actor`` ``ai:…``) non
    porta un evento oltre quel confine, e non ne sposta la data più di
    ``cfg.ai_max_shift_hours`` da quella della fonte. Una persona può: resta
    ``crosses_holdout`` perché chi scrive lo registri."""
    from limen.core.truth_quality import independent_event

    name = as_field(field)
    value = parse_value(name, raw, now=now)
    groups = _groups(reports, cfg)
    key = _find(groups, ident, hazard)
    e = groups.events[key]
    current = _resolve(corrections, groups.members)
    is_ai = actor.startswith(AI_PREFIX)
    start = (sealed or {}).get(e.hazard.value)

    def _when(k: EventKey) -> datetime:
        c = current.get((k, "occurred_at"))
        if c is not None and isinstance(c.value, datetime):
            return c.value
        return groups.events[k].quando

    previous = current.get((key, name))
    old: CorrectionValue
    if previous is not None:
        old = previous.value
    elif name == "occurred_at":
        old = e.quando
    elif name == "istat_code":
        old = e.istat
    elif name == "duplicate_of":
        old = None
    else:
        old = independent_event(e, cfg, tq)

    crosses = False
    if name == "occurred_at" and isinstance(value, datetime):
        if is_ai and abs(value - e.quando) > timedelta(hours=cfg.ai_max_shift_hours):
            raise CorrectionRejectedError(
                f"l'AI sposta una data al massimo di {cfg.ai_max_shift_hours:g} h"
                " da quella della fonte: serve una persona"
            )
        crosses = _side(_when(key).date(), start) != _side(value.date(), start)
    if name == "istat_code":
        if region is None:
            raise CorrectionRejectedError(f"comune non noto: {value}")
        allowed = allowed_comuni(groups.reports[key], reports)
        if value not in allowed:
            raise CorrectionRejectedError(
                f"comune {value} fuori dall'evento: ammessi {', '.join(sorted(allowed))}"
            )
    if name == "duplicate_of" and isinstance(value, str):
        target = groups.members.get((e.hazard, value))
        if target is None:
            if any((h, value) in groups.members for h in HazardType):
                raise CorrectionRejectedError("un doppione è dello stesso pericolo")
            raise CorrectionRejectedError(f"evento non nel catalogo: {value}")
        if target == key:
            raise CorrectionRejectedError("un evento non è il doppione di sé stesso")
        dup: dict[EventKey, EventKey | None] = {
            k: groups.members.get((c.hazard, c.value))
            for (k, f), c in current.items()
            if f == "duplicate_of" and isinstance(c.value, str)
        }
        dup[key] = target
        node: EventKey | None = key
        seen: set[EventKey] = set()
        while node is not None and node in dup:
            if node in seen:
                raise CorrectionRejectedError(f"{ident} → {value}: i doppioni girano in tondo")
            seen.add(node)
            node = dup[node]
        if node is None or node not in groups.events:
            raise CorrectionRejectedError(
                f"{ident} → {value}: la catena dei doppioni finisce su un evento che non c'è"
            )
        crosses = _side(_when(key).date(), start) != _side(_when(target).date(), start)
    if crosses and is_ai:
        raise CorrectionRejectedError(
            f"la correzione porta l'evento oltre l'inizio del periodo sigillato ({start}):"
            " serve una persona"
        )
    if old == value:
        raise CorrectionRejectedError(f"{name} vale già {to_json(value)!r}: niente da cambiare")
    correction = Correction(
        hazard=e.hazard,
        event_id=event_id(e),
        field=name,
        value=value,
        region=region if name == "istat_code" else None,
    )
    return PlannedCorrection(
        correction=correction, old_value=old, new_value=value, crosses_holdout=crosses
    )


__all__ = [
    "AI_PREFIX",
    "FIELDS",
    "POLYGON_SOURCES",
    "RELOCATED_GEOGRAPHIC_ACCURACY",
    "VERIFICATION_LANDSLIDE_SOURCE",
    "VERIFICATION_PRESS_SOURCE",
    "CellPlace",
    "Correction",
    "CorrectionField",
    "CorrectionRejectedError",
    "CorrectionReport",
    "CorrectionValue",
    "EventCell",
    "PlannedCorrection",
    "ReportOverlay",
    "VerificationOverlay",
    "VerificationRef",
    "allowed_comuni",
    "as_field",
    "corrected_events",
    "corrections_digest",
    "effective",
    "event_id",
    "independence_overrides",
    "outside_duplicate_targets",
    "overlay_event_cells",
    "parse_value",
    "plan_correction",
    "polygon_date_moves",
    "report_id",
    "report_overlays",
    "shifted_polygons",
    "to_json",
    "verification_overlays",
    "verification_reports",
]
