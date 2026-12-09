"""Il carico per pericolo: ``carico.sql`` sul database (#345).

La quota di comuni-giorno con una previsione ≥ Moderato, da leggere accanto
alla quota di eventi colti di ``limen verifications-report``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from importlib import resources

from limen.api.jobs.ids import JOB_FORECAST_HISTORY
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos.anticipo_repo import ATTESA_S

#: Il carico legge tutto lo storico previsionale (9,5 milioni di righe al
#: 20/11/2026): 157 s a database scarico, oltre i 180 s di ``ATTESA_S`` con un
#: backtest che gira. È un report a mano, non la mappa.
ATTESA_CARICO_S = 900.0


@dataclass(frozen=True, slots=True)
class Carico:
    hazard: HazardType
    #: Comuni-giorno con almeno una cella prevista ≥ Moderato.
    comuni_giorno_sopra: int
    comuni: int
    #: Giorni che una corsa previsionale ha guardato.
    giorni: int
    dal_giorno: date
    al_giorno: date
    #: Gli stessi col solo orizzonte +24 h, sui giorni che quell'orizzonte
    #: ha guardato: il metro del backtest.
    comuni_giorno_sopra_24h: int = 0
    giorni_24h: int = 0
    #: I giorni valutati, uno per uno (#891: la copertura del controllo).
    elenco_giorni: tuple[date, ...] = ()
    elenco_giorni_24h: tuple[date, ...] = ()

    @property
    def quota(self) -> float | None:
        """``None`` senza comuni-giorno valutati: non misurato non è zero."""
        totale = self.comuni * self.giorni
        return self.comuni_giorno_sopra / totale if totale else None

    @property
    def quota_24h(self) -> float | None:
        totale = self.comuni * self.giorni_24h
        return self.comuni_giorno_sopra_24h / totale if totale else None


@cache
def _sql(nome: str = "carico.sql") -> str:
    return resources.files(__package__).joinpath(nome).read_text(encoding="utf-8")


async def misura(
    *, dal: datetime | None, al: datetime | None, escluse: Sequence[int] = ()
) -> dict[HazardType, Carico]:
    """Un pericolo senza giorni valutati nella finestra non c'è nel risultato.

    ``escluse``: id di ``job_runs`` delle corse previsionali da togliere (#891),
    per tutti i pericoli."""
    async with acquire() as conn:
        rows = await conn.fetch(
            _sql(), dal, al, JOB_FORECAST_HISTORY, list(escluse), timeout=ATTESA_CARICO_S
        )
    return {
        HazardType(r["hazard"]): Carico(
            hazard=HazardType(r["hazard"]),
            comuni_giorno_sopra=int(r["comuni_giorno_sopra"]),
            comuni=int(r["comuni"]),
            giorni=int(r["giorni"]),
            dal_giorno=r["dal_giorno"],
            al_giorno=r["al_giorno"],
            comuni_giorno_sopra_24h=int(r["comuni_giorno_sopra_24h"]),
            giorni_24h=int(r["giorni_24h"]),
            elenco_giorni=tuple(r["elenco_giorni"] or ()),
            elenco_giorni_24h=tuple(r["elenco_giorni_24h"] or ()),
        )
        for r in rows
    }


@dataclass(frozen=True, slots=True)
class CaricoGiorni:
    """Il carico di un pericolo giorno per giorno (``carico_giorni.sql``, #978).

    ``sopra[orizzonte][giorno]`` sono i comuni previsti ≥ Moderato quel giorno;
    le chiavi sono **solo** i giorni valutati. Orizzonte 0 = una corsa qualunque."""

    comuni: int
    sopra: dict[int, dict[date, int]]


async def per_giorno(
    hazard: HazardType, *, dal: datetime | None, al: datetime | None, escluse: Sequence[int] = ()
) -> CaricoGiorni:
    """Il carico di ``hazard`` per orizzonte e giorno valutato, senza le corse ``escluse``."""
    async with acquire() as conn:
        rows = await conn.fetch(
            _sql("carico_giorni.sql"),
            dal,
            al,
            JOB_FORECAST_HISTORY,
            list(escluse),
            hazard.value,
            timeout=ATTESA_CARICO_S,
        )
        comuni = await conn.fetchval("SELECT count(DISTINCT istat_code) FROM cell_comune_tutte")
    sopra: dict[int, dict[date, int]] = defaultdict(dict)
    for r in rows:
        sopra[int(r["orizzonte"])][r["giorno"]] = int(r["sopra"])
    return CaricoGiorni(comuni=int(comuni or 0), sopra=dict(sopra))


async def forecast_runs(
    hazard: HazardType,
    *,
    dal: datetime,
    al: datetime,
    caine_norm: float | None,
    soil_factor: float | None,
) -> list[tuple[int, datetime, datetime | None, str, int, int]]:
    """Le corse di ``limen-forecast-history`` che guardano la finestra (#891).

    ``(id, inizio, fine, stato, righe, righe neutre)`` per la riga della corsa
    (``scope`` NULL), con le righe previsionali del pericolo scritte fra inizio
    e fine. Neutre: ``measured`` NULL con la pioggia e il suolo al loro valore
    neutro; senza i due valori (un pericolo senza regola) sono 0."""
    async with acquire() as conn:
        rows = await conn.fetch(
            _sql("corse_previsionali.sql"),
            hazard.value,
            dal,
            al,
            JOB_FORECAST_HISTORY,
            caine_norm,
            soil_factor,
            timeout=ATTESA_CARICO_S,
        )
    return [
        (
            int(r["id"]),
            r["started_at"],
            r["finished_at"],
            str(r["status"]),
            int(r["righe"]),
            int(r["neutre"]),
        )
        for r in rows
    ]


async def centroidi() -> list[tuple[str, float, float]]:
    """``(cella, lon, lat)`` di ogni cella della griglia."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, ST_X(centroid) AS lon, ST_Y(centroid) AS lat FROM grid_cells",
            timeout=ATTESA_S,
        )
    return [(r["id"], float(r["lon"]), float(r["lat"])) for r in rows]


async def classi_previste(
    giorno: date, prima_di: datetime, pericoli: list[HazardType]
) -> dict[str, dict[HazardType, list[str]]] | None:
    """Le classi ≥ Moderato previste per ``giorno`` dalle corse partite prima di ``prima_di``.

    ``cella → pericolo → classi``; una cella assente era prevista sotto
    Moderato. ``None`` se in quelle 72 ore nessuna corsa previsionale è
    riuscita, o se un pericolo ha solo righe non misurate (senza pioggia,
    #345): senza previsione il giorno non è calmo, è non valutato.
    """
    async with acquire() as conn:
        corse = await conn.fetchval(
            "SELECT count(*) FROM job_runs WHERE job_id = $1 AND status = 'ok' "
            "AND started_at >= $2 AND started_at < $3",
            JOB_FORECAST_HISTORY,
            datetime.combine(giorno - timedelta(days=3), time(), UTC),
            prima_di,
            timeout=ATTESA_S,
        )
        if not corse:
            return None
        rows = await conn.fetch(
            _sql("classi_previste.sql"),
            giorno,
            prima_di,
            [p.value for p in pericoli],
            timeout=ATTESA_S,
        )
    ciechi = {r["hazard"] for r in rows if not r["misurata"]} - {
        r["hazard"] for r in rows if r["misurata"]
    }
    if ciechi:
        return None
    out: dict[str, dict[HazardType, list[str]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r["misurata"]:
            out[r["cell_id"]][HazardType(r["hazard"])].append(r["class"])
    return out
