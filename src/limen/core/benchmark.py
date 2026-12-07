"""Il protocollo del benchmark champion-challenger (#826). Puro: niente DB, niente rete.

Un motore è una **serie comune-giorno**: per ogni comune, il punteggio
massimo di ogni giorno (ora italiana), ``None`` dove non è stato misurato.
La verità sono gli eventi del catalogo della #825, con il loro episodio e il
loro periodo.

Il protocollo:

1. la soglia a carico fisso si sceglie sui **soli** giorni di calibrazione
   (``strict_cutoff``: accende al più ``floor(carico * n)`` comuni-giorno, con
   ``n`` quelli misurati; i non misurati sono contati a parte);
2. si applica invariata ai giorni di prova: recall, carico, falsi allarmi,
   precisione, PR-AUC, anticipo;
3. gli intervalli sono un bootstrap a cluster per episodio, con seme fisso;
   il confronto fra due motori è **appaiato** (gli stessi ricampionamenti).

Non misurato non è zero: un comune-giorno senza punteggio esce dal carico, e
un evento senza nessun giorno misurato nella sua finestra è «non
verificabile», né colto né mancato.
"""

from __future__ import annotations

import csv
import gzip
import io
import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from limen_core.verification import BudgetCutoff, strict_cutoff
from pydantic import BaseModel, ConfigDict, Field

#: Per comune (ISTAT), per giorno: il punteggio massimo, ``None`` se non misurato.
Serie = Mapping[str, Mapping[date, float | None]]
Esito = Literal["colto", "mancato", "non_verificabile"]


class Protocollo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    carico_massimo: float = Field(gt=0.0, lt=1.0)
    finestra_giorni: int = Field(ge=0)
    obiettivo: float = Field(gt=0.0, le=1.0)
    anticipi_giorni: tuple[int, ...]
    margine_non_regressione: float = Field(ge=0.0)
    repliche: int = Field(ge=100)
    livello: float = Field(gt=0.5, lt=1.0)
    seme: int
    # Il gate dello sfidante (#873): quanto campione serve per dire qualcosa,
    # quanto deve guadagnare, quanto può perdere in una regione.
    min_events: int = Field(ge=1)
    min_episodes: int = Field(ge=1)
    min_improvement: float = Field(ge=0.0)
    min_subgroup_events: int = Field(ge=1)
    subgroup_margin: float = Field(ge=0.0)


def leggi_protocollo(testo: str) -> Protocollo:
    return Protocollo.model_validate(yaml.safe_load(testo))


@cache
def protocollo() -> Protocollo:
    testo = resources.files("limen.config").joinpath("benchmark.yaml").read_text("utf-8")
    return leggi_protocollo(testo)


@dataclass(frozen=True, slots=True)
class EventoVero:
    istat: str
    giorno: date
    episodio: str
    regione: str
    stagione: str


@dataclass(frozen=True, slots=True)
class EsitoEvento:
    evento: EventoVero
    esito: Esito
    #: Giorni fra la prima allerta nella finestra e il giorno dell'evento.
    anticipo: int | None = None
    #: Almeno un giorno misurato in D-finestra … D-1: l'anticipo si poteva vedere.
    anticipo_misurabile: bool = True

    @property
    def certo(self) -> bool:
        """Colto con un'allerta di un giorno prima di D: anticipo dimostrato.

        L'evento ha solo il giorno, non l'ora (limen-core#63): un'allerta del
        giorno D può essere arrivata dopo l'evento. È colto, ma *incerto*."""
        return self.esito == "colto" and self.anticipo is not None and self.anticipo >= 1


@dataclass(frozen=True, slots=True)
class Intervallo:
    stima: float | None
    basso: float | None
    alto: float | None


@dataclass(frozen=True, slots=True)
class Valutazione:
    soglia: float
    esiti: tuple[EsitoEvento, ...]
    comuni_giorno: int
    in_allerta: int
    falsi_allarmi: int
    pr_auc: float | None
    #: Eventi di prova in comuni o giorni che le serie non coprono (fuori dalle AOI
    #: o dalle finestre del backtest): né colti, né mancati, né non verificabili.
    fuori_serie: int = 0

    @property
    def colti(self) -> int:
        return sum(e.esito == "colto" for e in self.esiti)

    @property
    def colti_certi(self) -> int:
        return sum(e.certo for e in self.esiti)

    @property
    def verificabili_certi(self) -> int:
        """Il denominatore della recall con anticipo dimostrato."""
        return sum(_verificabile(e, True) for e in self.esiti)

    @property
    def colti_incerti(self) -> int:
        """Colti solo dal giorno D: forse dopo l'evento, mai contati come anticipo."""
        return self.colti - self.colti_certi

    @property
    def verificabili(self) -> int:
        return sum(e.esito != "non_verificabile" for e in self.esiti)

    @property
    def recall(self) -> float | None:
        return self.colti / self.verificabili if self.verificabili else None

    @property
    def carico(self) -> float | None:
        return self.in_allerta / self.comuni_giorno if self.comuni_giorno else None

    @property
    def far(self) -> float | None:
        return self.falsi_allarmi / self.in_allerta if self.in_allerta else None

    def colti_con_anticipo(self, giorni: int) -> int:
        return sum(
            e.esito == "colto" and e.anticipo is not None and e.anticipo >= giorni
            for e in self.esiti
        )


_ROMA = ZoneInfo("Europe/Rome")
_COLONNE = ("hazard", "motore", "istat", "giorno", "punteggio")


def serie_da_orario(orario: Mapping[str, Sequence[float]], ore: Sequence[datetime]) -> Serie:
    """Da punteggio orario per comune a massimo per giorno (ora italiana).

    Restano solo i giorni interi (dalle 0 alle 23 locali): una finestra allineata
    alla mezzanotte UTC taglia il primo e l'ultimo giorno italiano, che
    conterebbero nel carico come giorni pieni e, fra due finestre adiacenti,
    darebbero due massimi diversi per lo stesso comune-giorno.

    Un'ora NaN non è misurata e non entra nel massimo; un giorno senza ore
    misurate è ``None``, fuori dal carico (#894)."""
    giorni: dict[date, list[int]] = defaultdict(list)
    ore_locali: dict[date, set[int]] = defaultdict(set)
    for h, t in enumerate(ore):
        locale = t.astimezone(_ROMA)
        giorni[locale.date()].append(h)
        ore_locali[locale.date()].add(locale.hour)
    giorni = {g: idx for g, idx in giorni.items() if {0, 23} <= ore_locali[g]}
    return {
        c: {
            g: max((v for h in idx if not math.isnan(v := valori[h])), default=None)
            for g, idx in giorni.items()
        }
        for c, valori in orario.items()
    }


def serie_csv_gz(hazard: str, motore: str, serie: Serie) -> bytes:
    """La serie in CSV compresso, ordinata e senza data nel gzip: stessi dati, stessi byte."""
    testo = io.StringIO()
    w = csv.writer(testo, lineterminator="\n")
    w.writerow(_COLONNE)
    for c in sorted(serie):
        for g in sorted(serie[c]):
            v = serie[c][g]
            w.writerow((hazard, motore, c, g.isoformat(), "" if v is None else f"{v:.6f}"))
    return gzip.compress(testo.getvalue().encode("utf-8"), mtime=0)


def leggi_serie_csv_gz(dati: bytes) -> dict[tuple[str, str], dict[str, dict[date, float | None]]]:
    """Le serie di un file, per (pericolo, motore)."""
    out: dict[tuple[str, str], dict[str, dict[date, float | None]]] = defaultdict(dict)
    righe = csv.DictReader(io.StringIO(gzip.decompress(dati).decode("utf-8")))
    if tuple(righe.fieldnames or ()) != _COLONNE:
        raise ValueError(f"colonne attese {_COLONNE}, trovate {righe.fieldnames}")
    for r in righe:
        per_comune = out[(r["hazard"], r["motore"])].setdefault(r["istat"], {})
        per_comune[date.fromisoformat(r["giorno"])] = (
            float(r["punteggio"]) if r["punteggio"] else None
        )
    return dict(out)


def giorno_italiano(t: datetime) -> date:
    return t.astimezone(_ROMA).date()


def giorni_misurati(serie: Serie, giorni: Iterable[date]) -> list[float]:
    scelti = set(giorni)
    return [
        v
        for per_giorno in serie.values()
        for g, v in per_giorno.items()
        if g in scelti and v is not None
    ]


def soglia_calibrata(
    serie: Serie, calibrazione: Iterable[date], carico: float
) -> BudgetCutoff | None:
    """La soglia che accende al più ``floor(carico * n)`` comuni-giorno di calibrazione.

    ``n`` sono i comuni-giorno misurati; quelli senza punteggio restano fuori
    dal denominatore e si contano in ``excluded``. Era ``cutoff_at_most``, che
    arrotonda il budget e con ``carico * n`` dalla parte frazionaria ≥ ½
    accendeva un comune-giorno in più del carico dichiarato (limen-core#62).

    ``None`` quando la serie non ha giorni di calibrazione misurati: la
    soglia allora **non si calcola**, mai sui giorni di prova (sarebbe leakage).
    """
    scelti = set(calibrazione)
    righe = [[v for g, v in pg.items() if g in scelti] for pg in serie.values()]
    budget = strict_cutoff(righe, carico, unit="comune-giorno")
    return budget if budget.n else None


def valuta(
    serie: Serie,
    eventi: Sequence[EventoVero],
    soglia: float,
    prova: Iterable[date],
    finestra_giorni: int,
    tutti: Sequence[EventoVero] | None = None,
) -> Valutazione:
    """``eventi`` sono quelli che contano (gli episodi di prova); ``tutti`` (di
    default gli stessi) dicono se un'allerta è stata seguita da un evento, così
    che un evento di un episodio escluso non faccia di un'allerta un falso allarme."""
    giorni = set(prova)
    # Le allerte su tutti i giorni delle serie: la finestra di un evento dei
    # primi giorni di prova può cadere in calibrazione. Il carico conta solo la prova.
    sopra = {
        c: {g for g, v in pg.items() if v is not None and v >= soglia} for c, pg in serie.items()
    }
    accesi = {c: {g for g in gg if g in giorni} for c, gg in sopra.items()}
    esiti: list[EsitoEvento] = []
    fuori = 0
    for ev in eventi:
        if ev.istat not in serie or ev.giorno not in serie[ev.istat]:
            fuori += 1
            continue
        if ev.giorno not in giorni:
            continue
        finestra = [ev.giorno - timedelta(days=k) for k in range(finestra_giorni + 1)]
        misurati = [g for g in finestra if serie[ev.istat].get(g) is not None]
        if not misurati:
            esiti.append(EsitoEvento(ev, "non_verificabile"))
            continue
        allerte = [g for g in misurati if g in sopra[ev.istat]]
        prima = any(g != ev.giorno for g in misurati)
        if allerte:
            esiti.append(EsitoEvento(ev, "colto", (ev.giorno - min(allerte)).days, prima))
        else:
            esiti.append(EsitoEvento(ev, "mancato", anticipo_misurabile=prima))

    giorni_evento: dict[str, set[date]] = defaultdict(set)
    for ev in tutti if tutti is not None else eventi:
        giorni_evento[ev.istat].add(ev.giorno)

    def seguito(c: str, g: date) -> bool:
        return any(g + timedelta(days=k) in giorni_evento[c] for k in range(finestra_giorni + 1))

    etichette: list[bool] = []
    punteggi: list[float] = []
    for c, pg in serie.items():
        for g, v in pg.items():
            if g in giorni and v is not None:
                etichette.append(seguito(c, g))
                punteggi.append(v)
    in_allerta = sum(len(a) for a in accesi.values())
    falsi = sum(not seguito(c, g) for c, gg in accesi.items() for g in gg)
    return Valutazione(
        soglia=soglia,
        esiti=tuple(esiti),
        comuni_giorno=len(punteggi),
        in_allerta=in_allerta,
        falsi_allarmi=falsi,
        pr_auc=pr_auc(etichette, punteggi),
        fuori_serie=fuori,
    )


def pr_auc(etichette: Sequence[bool], punteggi: Sequence[float]) -> float | None:
    """L'average precision: la precisione media ai ranghi dei positivi.

    I comuni-giorno a pari punteggio entrano insieme, come li accende una soglia."""
    positivi = sum(etichette)
    if not positivi:
        return None
    per_valore: dict[float, list[int]] = defaultdict(lambda: [0, 0])
    for e, v in zip(etichette, punteggi, strict=True):
        per_valore[v][0] += 1
        per_valore[v][1] += int(e)
    ap = 0.0
    visti = veri = 0
    for v in sorted(per_valore, reverse=True):
        n, p = per_valore[v]
        visti += n
        veri += p
        ap += (p / positivi) * (veri / visti)
    return ap


def _quantili(valori: list[float], livello: float) -> tuple[float | None, float | None]:
    if not valori:
        return None, None
    valori = sorted(valori)
    a = (1.0 - livello) / 2.0

    def q(p: float) -> float:
        i = min(len(valori) - 1, max(0, math.floor(p * len(valori))))
        return valori[i]

    return q(a), q(1.0 - a)


def _per_episodio(esiti: Iterable[EsitoEvento], certi: bool) -> dict[str, tuple[int, int]]:
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for e in esiti:
        # Con i soli colti certi, il denominatore sono gli eventi con un giorno
        # misurato prima di D: gli altri non potevano dimostrare anticipo.
        if not _verificabile(e, certi):
            continue
        out[e.evento.episodio][0] += _colto(e, certi)
        out[e.evento.episodio][1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}


def _verificabile(e: EsitoEvento, certi: bool) -> bool:
    return e.esito != "non_verificabile" and (e.anticipo_misurabile or not certi)


def _colto(e: EsitoEvento, certi: bool) -> bool:
    return e.certo if certi else e.esito == "colto"


def recall_a_cluster(
    esiti: Iterable[EsitoEvento], p: Protocollo, *, certi: bool = False
) -> Intervallo:
    """Recall con l'intervallo bootstrap per episodio (seme fisso).

    ``certi`` conta solo i colti con anticipo dimostrato (:attr:`EsitoEvento.certo`)."""
    episodi = _per_episodio(esiti, certi)
    chiavi = sorted(episodi)
    if not chiavi:
        return Intervallo(None, None, None)
    stima = sum(c for c, _ in episodi.values()) / sum(n for _, n in episodi.values())
    rng = random.Random(p.seme)
    campioni = []
    for _ in range(p.repliche):
        scelti = [episodi[rng.choice(chiavi)] for _ in chiavi]
        campioni.append(sum(c for c, _ in scelti) / sum(n for _, n in scelti))
    basso, alto = _quantili(campioni, p.livello)
    return Intervallo(stima, basso, alto)


def _chiave(e: EsitoEvento) -> tuple[str, date, str]:
    return (e.evento.istat, e.evento.giorno, e.evento.episodio)


def _paired_keys(
    champion: Iterable[EsitoEvento], challenger: Iterable[EsitoEvento]
) -> set[tuple[str, date, str]]:
    """Gli eventi con anticipo giudicabile per entrambi: il campione del confronto."""
    a = {_chiave(e) for e in champion if _verificabile(e, True)}
    return a & {_chiave(e) for e in challenger if _verificabile(e, True)}


def differenza_appaiata(
    champion: Iterable[EsitoEvento],
    sfidante: Iterable[EsitoEvento],
    p: Protocollo,
    *,
    certi: bool = True,
) -> Intervallo:
    """Recall sfidante - champion sugli eventi verificabili per entrambi, ricampionando
    gli stessi episodi per i due motori.

    Di default sui colti con anticipo dimostrato, come l'obiettivo: uno sfidante
    che guadagna solo colti del giorno D non deve passare per non peggiore."""

    a = {_chiave(e): e for e in champion if _verificabile(e, certi)}
    b = {_chiave(e): e for e in sfidante if _verificabile(e, certi)}
    comuni = sorted(a.keys() & b.keys())
    per_ep: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for k in comuni:
        r = per_ep[k[2]]
        r[0] += _colto(a[k], certi)
        r[1] += _colto(b[k], certi)
        r[2] += 1
    chiavi = sorted(per_ep)
    if not chiavi:
        return Intervallo(None, None, None)

    def diff(righe: Iterable[list[int]]) -> float:
        righe = list(righe)
        n = sum(r[2] for r in righe)
        return (sum(r[1] for r in righe) - sum(r[0] for r in righe)) / n

    rng = random.Random(p.seme)
    campioni = [diff(per_ep[rng.choice(chiavi)] for _ in chiavi) for _ in range(p.repliche)]
    basso, alto = _quantili(campioni, p.livello)
    return Intervallo(diff(per_ep.values()), basso, alto)


def per_gruppo(
    esiti: Iterable[EsitoEvento],
    gruppo: Literal["regione", "stagione"],
    *,
    certi: bool = False,
) -> dict[str, tuple[int, int]]:
    """Colti e verificabili per regione o stagione (``certi``: con anticipo dimostrato)."""
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for e in esiti:
        if not _verificabile(e, certi):
            continue
        k = getattr(e.evento, gruppo)
        out[k][0] += _colto(e, certi)
        out[k][1] += 1
    return {k: (v[0], v[1]) for k, v in sorted(out.items())}


@dataclass(frozen=True, slots=True)
class Lettura:
    """Un motore letto col protocollo: alla soglia calibrata e alla soglia pubblica."""

    motore: str
    soglia_calibrata: float | None
    #: Il budget della soglia calibrata: denominatore, accesi, non misurati.
    budget: BudgetCutoff | None
    a_carico: Valutazione | None
    pubblica: Valutazione
    recall_a_carico: Intervallo
    recall_pubblica: Intervallo
    #: La recall con anticipo dimostrato: quella che si legge contro l'obiettivo.
    recall_certa_a_carico: Intervallo
    recall_certa_pubblica: Intervallo
    #: Carico che la soglia calibrata ha avuto in calibrazione.
    carico_in_calibrazione: float | None = None
    note: tuple[str, ...] = field(default=())


def leggi(
    motore: str,
    serie: Serie,
    eventi: Sequence[EventoVero],
    calibrazione: Sequence[date],
    prova: Sequence[date],
    soglia_pubblica: float,
    p: Protocollo,
    tutti: Sequence[EventoVero] | None = None,
) -> Lettura:
    note: list[str] = []
    budget = soglia_calibrata(serie, calibrazione, p.carico_massimo)
    soglia = None if budget is None else budget.cutoff
    a_carico = None
    carico_cal = None
    if budget is None or soglia is None:
        note.append(
            "nessun giorno di calibrazione nella serie: la soglia a carico fisso non si "
            "calcola (sceglierla sui giorni di prova sarebbe leakage)"
        )
    else:
        carico_cal = budget.fired_share
        a_carico = valuta(serie, eventi, soglia, prova, p.finestra_giorni, tutti)
    pubblica = valuta(serie, eventi, soglia_pubblica, prova, p.finestra_giorni, tutti)
    return Lettura(
        motore=motore,
        soglia_calibrata=soglia,
        budget=budget,
        a_carico=a_carico,
        pubblica=pubblica,
        recall_a_carico=(
            recall_a_cluster(a_carico.esiti, p) if a_carico else Intervallo(None, None, None)
        ),
        recall_pubblica=recall_a_cluster(pubblica.esiti, p),
        recall_certa_a_carico=(
            recall_a_cluster(a_carico.esiti, p, certi=True)
            if a_carico
            else Intervallo(None, None, None)
        ),
        recall_certa_pubblica=recall_a_cluster(pubblica.esiti, p, certi=True),
        carico_in_calibrazione=carico_cal,
        note=tuple(note),
    )


def non_regredisce(diff: Intervallo, carico: float | None, p: Protocollo) -> bool | None:
    """Il margine dichiarato prima del test; ``None`` quando non si può dire."""
    if diff.basso is None or carico is None:
        return None
    return diff.basso >= -p.margine_non_regressione and carico <= p.carico_massimo + 1e-9


GateOutcome = Literal["GO", "NO_GO", "INDETERMINATE"]


@dataclass(frozen=True, slots=True)
class GateVerdict:
    """Se uno sfidante può prendere il posto del champion, controllo per controllo (#873).

    Ogni controllo è ``True``, ``False`` o ``None`` (non misurabile), come
    ``limen_core.backtest.Eligibility``: un controllo senza risposta non è
    superato. Un ``False`` è NO_GO; senza ``False`` ma con un ``None`` è
    INDETERMINATE; GO solo se tutti sono ``True``."""

    checks: Mapping[str, bool | None]

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(k for k, v in self.checks.items() if v is not True)

    @property
    def outcome(self) -> GateOutcome:
        if any(v is False for v in self.checks.values()):
            return "NO_GO"
        return "INDETERMINATE" if self.reasons else "GO"


def gate(champion: Lettura, challenger: Lettura, diff: Intervallo, p: Protocollo) -> GateVerdict:
    """Il gate deterministico, fissato prima di misurare, sulla lettura a carico fisso.

    - ``calibrated_cutoff``: la soglia viene dai giorni di calibrazione;
    - ``test_load``: in prova accende al più ``carico_massimo`` dei comuni-giorno;
    - ``sample``: almeno ``min_events`` eventi con anticipo giudicabile *per
      entrambi* (gli stessi della differenza appaiata) da ``min_episodes``
      episodi. Sotto la soglia è ``None``: un campione piccolo non boccia lo
      sfidante, dice che non si può ancora decidere (INDETERMINATE);
    - ``non_regression``: il limite basso della differenza appaiata (anticipo
      dimostrato) è ≥ -``margine_non_regressione``;
    - ``improvement``: la differenza stimata è ≥ ``min_improvement``;
    - ``subgroups``: in nessuna regione con almeno ``min_subgroup_events``
      eventi per entrambi lo sfidante perde più di ``subgroup_margin``.
    """
    a, c = champion.a_carico, challenger.a_carico
    checks: dict[str, bool | None] = {
        "calibrated_cutoff": None if c is None else challenger.budget is not None,
        "test_load": None if c is None or c.carico is None else c.carico <= p.carico_massimo + 1e-9,
    }
    if a is None or c is None:
        checks["sample"] = None
    else:
        paired = _paired_keys(a.esiti, c.esiti)
        enough = len(paired) >= p.min_events and len({k[2] for k in paired}) >= p.min_episodes
        checks["sample"] = True if enough else None
    checks["non_regression"] = (
        None if diff.basso is None else diff.basso >= -p.margine_non_regressione
    )
    checks["improvement"] = None if diff.stima is None else diff.stima >= p.min_improvement
    if a is None or c is None:
        checks["subgroups"] = None
    else:
        base = per_gruppo(a.esiti, "regione", certi=True)
        new = per_gruppo(c.esiti, "regione", certi=True)
        worse = [
            r
            for r in base.keys() & new.keys()
            if min(base[r][1], new[r][1]) >= p.min_subgroup_events
            and new[r][0] / new[r][1] < base[r][0] / base[r][1] - p.subgroup_margin
        ]
        checks["subgroups"] = not worse
    return GateVerdict(checks)


def metriche(v: Valutazione | None, p: Protocollo) -> dict[str, object] | None:
    if v is None:
        return None
    return {
        "soglia": None if math.isinf(v.soglia) else v.soglia,
        "eventi": len(v.esiti),
        "verificabili": v.verificabili,
        "colti": v.colti,
        "colti_certi": v.colti_certi,
        "colti_incerti": v.colti_incerti,
        "verificabili_con_anticipo": v.verificabili_certi,
        "recall": v.recall,
        "carico": v.carico,
        "far": v.far,
        "precisione": None if v.far is None else 1.0 - v.far,
        "pr_auc": v.pr_auc,
        "comuni_giorno": v.comuni_giorno,
        "fuori_serie": v.fuori_serie,
        "recall_con_anticipo_1g": (
            v.colti_con_anticipo(1) / v.verificabili if v.verificabili else None
        ),
        "colti_con_anticipo": {str(k): v.colti_con_anticipo(k) for k in p.anticipi_giorni},
    }


def intervallo(i: Intervallo) -> dict[str, float | None]:
    return asdict(i)


__all__ = [
    "EsitoEvento",
    "EventoVero",
    "GateOutcome",
    "GateVerdict",
    "Intervallo",
    "Lettura",
    "Protocollo",
    "Serie",
    "Valutazione",
    "differenza_appaiata",
    "gate",
    "giorni_misurati",
    "giorno_italiano",
    "intervallo",
    "leggi",
    "leggi_protocollo",
    "leggi_serie_csv_gz",
    "metriche",
    "non_regredisce",
    "per_gruppo",
    "pr_auc",
    "protocollo",
    "recall_a_cluster",
    "serie_csv_gz",
    "serie_da_orario",
    "soglia_calibrata",
    "valuta",
]
