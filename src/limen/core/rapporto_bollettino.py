"""Quanti eventi veri hanno visto Limen e il bollettino DPC il giorno prima (#1054).

Puro: niente rete e niente database. Le regole sono fissate nel piano della
#1054, prima di avere un evento da contare; campione minimo, repliche e seme
sono quelli di ``config/benchmark.yaml``, l'episodio quello di
``config/catalogo_verita.yaml``.

Due unità diverse, da non confondere:

* l'**evento**: colto se almeno uno dei suoi comuni era in avviso;
* la **zona-giorno**: una zona di allerta DPC in un giorno, in avviso per Limen
  se lo è almeno un suo comune. Serve ai falsi allarmi, uguali per i due.

Una zona ha decine di comuni, quindi per Limen è in avviso più spesso di un
comune solo: il tasso di base da mettere accanto alla quota di eventi colti è
quello dei **comuni-giorno**.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import TYPE_CHECKING, Any

from shapely import STRtree, points

from limen.core import benchmark as bm
from limen.core import catalogo_verita as cv
from limen.core.confronto_bollettino import ROMA, PrevisioneComune, giorno_italiano, livello
from limen.core.models.hazard import HazardType

if TYPE_CHECKING:
    from dpc_radar.bulletins import Bulletin

NON_CONFRONTABILE = "non confrontabile"
CASI = ("entrambi", "solo Limen", "solo bollettino", "nessuno")


#: Il fact check cerca gli eventi degli ultimi tre giorni: prima di allora un giorno
#: non è completo, e un suo avviso sembrerebbe un falso allarme.
GIORNI_DI_RACCOLTA = 3


@dataclass(frozen=True, slots=True)
class EventoConfrontato:
    """Un evento del registro con l'uscita di ``confronta`` e il suo episodio."""

    slug: str
    hazard: HazardType
    quando: datetime
    luogo: str
    precisione_ora: str | None
    episodio: str
    esito: dict[str, Any]

    @property
    def limen(self) -> bool | None:
        avviso: bool | None = self.esito["limen"]["avviso"]
        return avviso

    @property
    def bollettino(self) -> bool | None:
        avviso: bool | None = self.esito["bollettino"]["avviso"]
        return avviso

    @property
    def confrontabile(self) -> bool:
        """Solo se **ogni** comune dell'evento ha una risposta, da tutte e due le fonti.

        Un evento misurato a metà si saprebbe giudicare solo quando qualcuno
        avvisa: tenerlo in quel caso e scartarlo negli altri gonfierebbe i colti.
        Per gli incendi il bollettino non esiste e basta Limen.
        """
        limen = self.esito["limen"]["comuni"]
        if not limen or any(r["avviso"] is None for r in limen):
            return False
        if self.hazard is HazardType.WILDFIRE:
            return True
        zone = self.esito["bollettino"].get("zone")
        return bool(zone) and all(z["avviso"] is not None for z in zone)

    @property
    def temporali(self) -> int | None:
        """Il livello più alto per rischio temporali: si registra, non conta come avviso."""
        livelli = [
            z["temporali"]
            for z in self.esito["bollettino"].get("zone", [])
            if z["temporali"] is not None
        ]
        return max(livelli) if livelli else None

    @property
    def caso(self) -> str:
        if self.hazard is HazardType.WILDFIRE and self.limen is not None:
            return "visto da Limen" if self.limen else "mancato da Limen"
        return str(self.esito["caso"])

    def ore_limen(self) -> float | None:
        """Ore fra la previsione e l'evento; ``None`` se l'ora dell'evento non è nota."""
        scritte = [
            datetime.fromisoformat(r["calcolata"])
            for r in self.esito["limen"]["comuni"]
            if r["avviso"] and r["calcolata"]
        ]
        return self._ore(min(scritte)) if self.limen and scritte else None

    def ore_bollettino(self) -> float | None:
        if not self.bollettino:
            return None
        return self._ore(datetime.fromisoformat(self.esito["bollettino"]["emesso"]))

    def _ore(self, da: datetime) -> float | None:
        # T2 e T3 sono la mezza giornata e la giornata, con un'ora di convenzione.
        if self.precisione_ora != "T1":
            return None
        return (self.quando - da).total_seconds() / 3600


@dataclass(frozen=True, slots=True)
class ZonaGiorno:
    hazard: HazardType
    giorno: date
    zona: str
    comuni: int
    #: Comuni della zona in avviso per Limen; ``None`` se non tutti hanno una
    #: previsione valida. Contare le zone misurate a metà solo quando avvisano
    #: gonfierebbe gli avvisi.
    comuni_in_avviso: int | None
    #: Livello del bollettino, ``None`` per gli incendi.
    livello: int | None
    evento: bool
    #: Il nome di una zona da solo non basta («Centro-Settentrionale»).
    regione: str = ""
    #: Il posto della zona nel suo bollettino, e quello delle zone che la toccano.
    indice: int = 0
    vicine: frozenset[int] = frozenset()
    istat: frozenset[str] = frozenset()

    @property
    def luogo(self) -> str:
        return f"{self.zona} ({self.regione})" if self.regione else self.zona

    @property
    def limen(self) -> bool | None:
        return None if self.comuni_in_avviso is None else self.comuni_in_avviso > 0

    @property
    def bollettino(self) -> bool | None:
        return None if self.livello is None else self.livello > 0

    @property
    def confrontabile(self) -> bool:
        return self.limen is not None and (
            self.bollettino is not None or self.hazard is HazardType.WILDFIRE
        )


def zone_giorno(
    hazard: HazardType,
    giorno: date,
    previsioni: Sequence[PrevisioneComune],
    bollettino: Bulletin,
    colpiti: set[str],
) -> list[ZonaGiorno]:
    """Le zone di allerta di ``giorno``; ``colpiti``: i comuni con un evento quel giorno."""
    inizio = datetime.combine(giorno, time(), tzinfo=ROMA)
    zone = [z for z in bollettino.zones if z.valid == giorno]
    if not zone or bollettino.issued >= inizio:
        return []
    con_punto = [p for p in previsioni if p.lon is not None and p.lat is not None]
    dentro: dict[int, list[PrevisioneComune]] = defaultdict(list)
    albero = STRtree([z.geometry for z in zone])
    vicine: dict[int, set[int]] = defaultdict(set)
    for i, j in zip(*albero.query(albero.geometries, "intersects").tolist(), strict=True):
        if i != j:
            vicine[i].add(j)
    coppie = albero.query(points([(p.lon, p.lat) for p in con_punto]), predicate="covered_by")
    prima_zona: dict[int, int] = {}
    for i, j in zip(*coppie.tolist(), strict=True):
        prima_zona[i] = min(j, prima_zona.get(i, j))
    for i, j in prima_zona.items():
        dentro[j].append(con_punto[i])
    out: list[ZonaGiorno] = []
    for j, z in enumerate(zone):
        comuni = dentro[j]
        misurata = bool(comuni) and all(
            p.avviso is not None and p.calcolata is not None and p.calcolata < inizio
            for p in comuni
        )
        out.append(
            ZonaGiorno(
                hazard=hazard,
                giorno=giorno,
                zona=z.name,
                comuni=len(comuni),
                comuni_in_avviso=sum(bool(p.avviso) for p in comuni) if misurata else None,
                livello=livello(hazard, z),
                evento=any(p.istat in colpiti for p in comuni),
                regione=Counter(p.regione or "" for p in comuni).most_common(1)[0][0]
                if comuni
                else "",
                indice=j,
                vicine=frozenset(vicine[j]),
                istat=frozenset(p.istat for p in comuni),
            )
        )
    return out


def assegna_episodi(
    eventi: Iterable[tuple[str, HazardType, datetime, str, str]], cfg: cv.Configurazione
) -> dict[str, str]:
    """Da (slug, pericolo, quando, istat, regione) all'episodio, con la regola del catalogo."""
    return {
        e.chiave: e.episodio
        for e in cv.episodi(
            [
                cv.Evento(
                    hazard=hazard,
                    quando=quando,
                    istat=istat,
                    regione=regione,
                    precisione_ora=None,
                    precisione_luogo=None,
                    fonte="cronaca",
                    chiave=slug,
                    fonti=("cronaca",),
                    segnalazioni=1,
                )
                for slug, hazard, quando, istat, regione in eventi
            ],
            cfg,
        )
    }


@dataclass(frozen=True, slots=True)
class Avvisi:
    """Gli avvisi di una fonte sulle zone-giorno confrontabili."""

    zone: int
    senza_evento: int
    #: Quota dei comuni-giorno in avviso: il tasso di base dei colti.
    quota_comuni: float | None

    @property
    def falsi(self) -> float | None:
        """Quota di avvisi senza un evento noto; ``None`` senza avvisi."""
        return self.senza_evento / self.zone if self.zone else None


@dataclass(frozen=True, slots=True)
class Riepilogo:
    hazard: HazardType
    eventi: int
    confrontabili: int
    episodi: int
    sufficiente: bool
    casi: dict[str, int]
    #: Perché gli altri non si confrontano; un evento può avere due motivi.
    motivi: dict[str, int]
    limen: bm.Intervallo
    bollettino: bm.Intervallo | None
    #: Limen - bollettino, sugli stessi eventi.
    differenza: bm.Intervallo | None
    ore_limen: float | None
    ore_bollettino: float | None
    #: Eventi con l'ora nota su cui si calcolano le mediane: gli stessi per i due.
    con_ora: int
    comuni_per_evento: float | None
    #: «Solo Limen» in cui il bollettino dava almeno giallo per temporali.
    solo_limen_con_temporali: int
    zone_giorno: int
    zone_confrontabili: int
    zone_con_evento: int
    avvisi_limen: Avvisi
    avvisi_bollettino: Avvisi | None


def _motivi(e: EventoConfrontato) -> list[str]:
    if e.confrontabile:
        return []
    stati = {r["stato"] for r in e.esito["limen"]["comuni"] if r["avviso"] is None}
    out = [f"Limen: {'non misurato' if s == 'valida' else s}" for s in sorted(stati)]
    dpc = e.esito["bollettino"]
    if dpc["stato"] == "non disponibile":
        out.append("bollettino: non disponibile")
    elif any(z["avviso"] is None for z in dpc.get("zone", [])):
        out.append("bollettino: comune fuori dalle zone")
    return out


def _esiti(
    eventi: Iterable[EventoConfrontato], visto: Callable[[EventoConfrontato], bool | None]
) -> list[bm.EsitoEvento]:
    # Lo slug al posto del comune: è la chiave dell'appaiamento, e un evento
    # può avere più comuni.
    return [
        bm.EsitoEvento(
            bm.EventoVero(e.slug, giorno_italiano(e.quando), e.episodio, "", ""),
            "colto" if visto(e) else "mancato",
        )
        for e in eventi
    ]


def _avvisi(zone: Sequence[ZonaGiorno], fonte: Callable[[ZonaGiorno], int]) -> Avvisi:
    """``fonte``: quanti comuni della zona sono in avviso."""
    accese = [z for z in zone if fonte(z)]
    comuni = sum(z.comuni for z in zone)
    return Avvisi(
        zone=len(accese),
        senza_evento=sum(not z.evento for z in accese),
        quota_comuni=sum(fonte(z) for z in zone) / comuni if comuni else None,
    )


def riepiloga(
    hazard: HazardType,
    eventi: Iterable[EventoConfrontato],
    zone: Iterable[ZonaGiorno],
    p: bm.Protocollo,
) -> Riepilogo:
    miei = [e for e in eventi if e.hazard is hazard]
    buoni = [e for e in miei if e.confrontabile]
    mie_zone = [z for z in zone if z.hazard is hazard]
    zone_buone = [z for z in mie_zone if z.confrontabile]
    incendi = hazard is HazardType.WILDFIRE
    esiti_limen = _esiti(buoni, lambda e: e.limen)
    esiti_dpc = _esiti(buoni, lambda e: e.bollettino)
    episodi = len({e.episodio for e in buoni})
    # Le due mediane sugli stessi eventi, o non si possono mettere accanto.
    visti = [
        e for e in buoni if e.limen and (incendi or e.bollettino) and e.ore_limen() is not None
    ]
    ore_limen = [o for e in visti if (o := e.ore_limen()) is not None]
    ore_dpc = [o for e in visti if (o := e.ore_bollettino()) is not None]
    return Riepilogo(
        hazard=hazard,
        eventi=len(miei),
        confrontabili=len(buoni),
        episodi=episodi,
        sufficiente=len(buoni) >= p.min_events and episodi >= p.min_episodes,
        casi=dict(Counter(e.caso for e in buoni)),
        motivi=dict(sorted(Counter(m for e in miei for m in _motivi(e)).items())),
        limen=bm.recall_a_cluster(esiti_limen, p),
        bollettino=None if incendi else bm.recall_a_cluster(esiti_dpc, p),
        differenza=None
        if incendi
        else bm.differenza_appaiata(esiti_dpc, esiti_limen, p, certi=False),
        ore_limen=statistics.median(ore_limen) if ore_limen else None,
        ore_bollettino=statistics.median(ore_dpc) if ore_dpc else None,
        con_ora=len(visti),
        comuni_per_evento=statistics.mean(len(e.esito["limen"]["comuni"]) for e in buoni)
        if buoni
        else None,
        solo_limen_con_temporali=sum(e.caso == "solo Limen" and bool(e.temporali) for e in buoni),
        zone_giorno=len(mie_zone),
        zone_confrontabili=len(zone_buone),
        zone_con_evento=sum(z.evento for z in zone_buone),
        avvisi_limen=_avvisi(zone_buone, lambda z: z.comuni_in_avviso or 0),
        avvisi_bollettino=None
        if incendi
        else _avvisi(zone_buone, lambda z: z.comuni if z.bollettino else 0),
    )
