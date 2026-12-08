"""``limen measure-radar``, parte «rarita» (#643): quanto aggiunge la rarità accesa.

La rarità (``pluvial.observed.rarity``, accesa dal 19/11/2026 con
``flood-v1.4.0``) alza il ramo pluviale dell'alluvione al livello della
pioggia caduta giudicata contro il posto. Restavano da misurare due cose:
quanti comuni-giorno passano a ≥ Moderato solo grazie a lei, e quanti eventi
verificati.

Il carico di #345 (``carico.sql``) legge le corse previsionali (``+24h``,
``+48h``, ``+72h``), e lì la rarità **non agisce per costruzione**: la
pioggia osservata entra solo nello sweep orario, perché a +24 h la finestra
non contiene più le ore misurate dal radar (``main_workflow``) e un
fotogramma lontano dall'istante di valutazione è scartato. La rarità tocca
quindi la mappa del momento e le allerte dello sweep, ed è lì che si misura.

Il punteggio senza rarità si ricompone dai ``factors`` di ogni riga ≥
Moderato dello sweep, con le funzioni del motore. Manca solo l'umidità del
suolo, che non si salva: il ramo in mm si calcola col suolo asciutto e col
suolo saturo, e il conto esce come una forchetta. «Di sicuro» vuol dire che
anche col suolo saturo la riga scende sotto Moderato; «al più» col suolo
asciutto. L'impermeabilizzazione è statica e si legge da
``cell_static_factors``.

Solo misura: legge il database, non scrive niente, non tocca i motori.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from limen.core.logging import get_logger
from limen.core.models.risk import RiskLevel
from limen.core.scoring.base import classify_score
from limen.core.scoring.flood.trigger import pluvial_trigger, rarity_trigger
from limen.core.scoring.regional_thresholds import FloodThresholds
from limen.data.db import acquire

log = get_logger(__name__)

_SOPRA = frozenset({RiskLevel.Moderate, RiskLevel.High, RiskLevel.VeryHigh})
#: Le ore prima dell'evento in cui lo sweep doveva averlo visto.
ORE_PRIMA = 24
#: Due letture del ramo pluviale più vicine di così sono la stessa.
_EPS = 1e-9
#: Un report a mano su settimane di partizioni: come ``ATTESA_CARICO_S``.
_ATTESA_S = 900.0


@dataclass(frozen=True, slots=True)
class Riga:
    """Una riga ≥ Moderato dello sweep orario per l'alluvione, su un comune."""

    istat: str
    giorno: date
    computed_at: datetime
    factors: Mapping[str, Any]
    imperviousness: float | None


@dataclass(frozen=True, slots=True)
class Forchetta:
    """Il punteggio della riga senza rarità: col suolo asciutto e col suolo saturo."""

    asciutto: float
    saturo: float


@dataclass(frozen=True, slots=True)
class Conto:
    """Comuni-giorno ≥ Moderato con la rarità, e quelli che senza scendono."""

    comuni_giorno: int
    scendono_di_sicuro: int
    scendono_al_piu: int
    righe: int
    righe_decise: int


@dataclass(frozen=True, slots=True)
class EsitoEvento:
    slug: str
    at: datetime
    #: Una riga ≥ Moderato nelle ``ORE_PRIMA`` ore prima, con la rarità.
    sopra: bool
    #: Senza rarità, anche col suolo saturo nessuna riga resta ≥ Moderato.
    solo_rarita_di_sicuro: bool
    #: Senza rarità, col suolo asciutto nessuna riga resta ≥ Moderato.
    solo_rarita_al_piu: bool


def senza_rarita(
    factors: Mapping[str, Any], imperviousness: float | None, t: FloodThresholds
) -> Forchetta | None:
    """Il punteggio senza la rarità, o ``None`` se la rarità non ha deciso il ramo pluviale.

    Il motore fa ``pluvial = min(max(mm, rarità) x post_fire, 1)``: la rarità
    decide solo se da sola rende almeno il ramo salvato, e allora il ramo in
    mm stava sotto di lei. Il resto del punteggio (suscettibilità, fiume,
    ``floor``) è quello del motore, letto dalla riga.
    """
    oss = t.pluvial.observed
    rarita = oss.rarity if oss is not None else None
    anni = factors.get("rain_observed_years")
    if rarita is None or anni is None:
        return None
    r = rarity_trigger(float(anni), rarita)
    post_fire = float(factors.get("post_fire_multiplier") or 1.0)
    pluvial = float(factors["pluvial"])
    if r <= 0.0 or min(r * post_fire, 1.0) < pluvial - _EPS:
        return None

    soglia, saturazione = factors.get("rain_threshold_mm"), factors.get("rain_saturation_mm")
    soglie = (
        (float(soglia), float(saturazione))
        if soglia is not None and saturazione is not None
        else None
    )
    rain = factors.get("rain_mm")

    def punteggio(suolo: float) -> float:
        mm = pluvial_trigger(
            None if rain is None else float(rain),
            soil_moisture=suolo,
            imperviousness=imperviousness,
            pluvial=t.pluvial,
            imperviousness_cfg=t.imperviousness,
            soglie=soglie,
        )
        nuovo = min(min(mm, r) * post_fire, 1.0)
        susc = float(factors["susceptibility"])
        susc_pioggia = factors.get("pluvial_susceptibility")
        susc_p = susc if susc_pioggia is None else float(susc_pioggia)
        floor = t.susceptibility.floor
        da_fiume = 0.0 if susc < floor else susc * float(factors["fluvial"])
        da_pioggia = 0.0 if susc_p < floor else susc_p * nuovo
        return min(max(da_fiume, da_pioggia), 1.0)

    # Suolo saturo: con wet_soil 0 il motore lo dà già per saturo.
    return Forchetta(asciutto=punteggio(0.0), saturo=punteggio(t.pluvial.wet_soil))


def _sopra(score: float, t: FloodThresholds) -> bool:
    return classify_score(score, t.classes) in _SOPRA


def _resta_sopra(righe: Iterable[Riga], t: FloodThresholds) -> tuple[bool, bool]:
    """Senza rarità: una riga resta ≥ Moderato col suolo saturo? E col suolo asciutto?"""
    saturo = asciutto = False
    for r in righe:
        f = senza_rarita(r.factors, r.imperviousness, t)
        if f is None:
            return True, True
        saturo = saturo or _sopra(f.saturo, t)
        asciutto = asciutto or _sopra(f.asciutto, t)
    return saturo, asciutto


def conta(righe: list[Riga], t: FloodThresholds) -> Conto:
    """I comuni-giorno ≥ Moderato dello sweep, e quelli che senza la rarità scendono."""
    per_cg: dict[tuple[str, date], list[Riga]] = defaultdict(list)
    for r in righe:
        per_cg[(r.istat, r.giorno)].append(r)
    di_sicuro = al_piu = 0
    for gruppo in per_cg.values():
        saturo, asciutto = _resta_sopra(gruppo, t)
        di_sicuro += not saturo
        al_piu += not asciutto
    return Conto(
        comuni_giorno=len(per_cg),
        scendono_di_sicuro=di_sicuro,
        scendono_al_piu=al_piu,
        righe=len(righe),
        righe_decise=sum(senza_rarita(r.factors, r.imperviousness, t) is not None for r in righe),
    )


def esito_evento(
    slug: str, at: datetime, comuni: Iterable[str], righe: list[Riga], t: FloodThresholds
) -> EsitoEvento:
    """L'evento visto dallo sweep nelle ``ORE_PRIMA`` ore prima, con e senza la rarità."""
    dentro = set(comuni)
    prima = [
        r
        for r in righe
        if r.istat in dentro and at - timedelta(hours=ORE_PRIMA) <= r.computed_at <= at
    ]
    if not prima:
        return EsitoEvento(slug, at, False, False, False)
    saturo, asciutto = _resta_sopra(prima, t)
    return EsitoEvento(slug, at, True, not saturo, not asciutto)


async def righe_sweep(dal: date, al: date) -> list[Riga]:
    """Le righe ≥ Moderato dello sweep orario per l'alluvione, una per comune della cella."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT cc.istat_code,
                   (ra.computed_at AT TIME ZONE 'Europe/Rome')::date AS giorno,
                   ra.computed_at, ra.factors::text AS factors, csf.imperviousness_norm
            FROM risk_assessments ra
            JOIN cell_comune_tutte cc ON cc.cell_id = ra.cell_id
            LEFT JOIN cell_static_factors csf ON csf.cell_id = ra.cell_id
            WHERE ra.hazard_type = 'flood'
              AND ra.horizon NOT LIKE '+%'
              AND ra.class IN ('Moderate', 'High', 'VeryHigh')
              AND ra.measured IS NOT FALSE
              AND ra.computed_at >= $1 AND ra.computed_at < $2
            """,
            datetime.combine(dal, time(), UTC) - timedelta(hours=ORE_PRIMA),
            datetime.combine(al + timedelta(days=1), time(), UTC),
            timeout=_ATTESA_S,
        )
    return [
        Riga(
            r["istat_code"],
            r["giorno"],
            r["computed_at"],
            json.loads(r["factors"]),
            None if r["imperviousness_norm"] is None else float(r["imperviousness_norm"]),
        )
        for r in rows
    ]


async def eventi_alluvione(dal: date, al: date) -> list[tuple[str, datetime, list[str]]]:
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT slug, evento_at, comuni FROM verifiche_eventi
            WHERE hazard_type = 'flood' AND evento_at >= $1 AND evento_at < $2
            ORDER BY evento_at
            """,
            datetime.combine(dal, time(), UTC),
            datetime.combine(al + timedelta(days=1), time(), UTC),
        )
    return [(r["slug"], r["evento_at"], list(r["comuni"])) for r in rows]


async def misura(dal: date, al: date, t: FloodThresholds) -> tuple[Conto, list[EsitoEvento], int]:
    """Tutta la parte «rarita»; serve il database."""
    righe = await righe_sweep(dal, al)
    async with acquire() as conn:
        comuni = int(
            await conn.fetchval("SELECT count(DISTINCT istat_code) FROM cell_comune_tutte")
        )
    nel_periodo = [r for r in righe if dal <= r.giorno <= al]
    esiti = [esito_evento(s, at, c, righe, t) for s, at, c in await eventi_alluvione(dal, al)]
    conto = conta(nel_periodo, t)
    log.info(
        "misura_radar.rarita",
        righe=conto.righe,
        decise=conto.righe_decise,
        comuni_giorno=conto.comuni_giorno,
        eventi=len(esiti),
    )
    return conto, esiti, comuni


def _quota(a: int, b: int) -> str:
    return "—" if b == 0 else f"{100 * a / b:.2f} %"


def righe_rarita(
    conto: Conto, esiti: list[EsitoEvento], comuni: int, dal: date, al: date, accesa: bool
) -> list[str]:
    giorni = (al - dal).days + 1
    totale = comuni * giorni
    righe = [
        "## La rarità accesa: quanto aggiunge (#643, #345)",
        "",
    ]
    if not accesa:
        righe += [
            "`pluvial.observed.rarity` è spenta in `flood.yaml`: niente da misurare.",
            "",
        ]
    righe += [
        "Il carico di `limen verifications-report` legge le corse previsionali, dove la rarità "
        "**non agisce per costruzione** (la pioggia osservata entra solo nello sweep orario). "
        "Qui si conta lo sweep orario dell'alluvione: righe ≥ Moderato, punteggio senza "
        "rarità ricomposto dai `factors` con le funzioni del motore. L'umidità del suolo non "
        "si salva: «di sicuro» è col suolo saturo, «al più» col suolo asciutto. Le righe "
        "dello sweep si scrivono solo quando cambiano, quindi un comune-giorno è contato se "
        "almeno una riga scritta quel giorno era ≥ Moderato.",
        "",
        f"Dal {dal:%d/%m/%Y} al {al:%d/%m/%Y}, {giorni} giorni e {comuni} comuni "
        f"({totale} comuni-giorno). Righe ≥ Moderato: {conto.righe}, quelle in cui la "
        f"rarità ha deciso il ramo pluviale: {conto.righe_decise}.",
        "",
        "| | comuni-giorno | quota |",
        "|---|---|---|",
        f"| ≥ Moderato con la rarità | {conto.comuni_giorno} | "
        f"{_quota(conto.comuni_giorno, totale)} |",
        f"| sotto Moderato senza, di sicuro | {conto.scendono_di_sicuro} | "
        f"{_quota(conto.scendono_di_sicuro, totale)} |",
        f"| sotto Moderato senza, al più | {conto.scendono_al_piu} | "
        f"{_quota(conto.scendono_al_piu, totale)} |",
        "",
        f"### Eventi verificati (alluvione), lo sweep nelle {ORE_PRIMA} ore prima",
        "",
    ]
    if not esiti:
        return [*righe, "Nessun evento verificato nel periodo.", ""]
    sopra = [e for e in esiti if e.sopra]
    righe += [
        f"Visti ≥ Moderato: **{len(sopra)} su {len(esiti)}**; solo grazie alla rarità: "
        f"di sicuro {sum(e.solo_rarita_di_sicuro for e in esiti)}, al più "
        f"{sum(e.solo_rarita_al_piu for e in esiti)}.",
        "",
        "| evento | ora UTC | ≥ Moderato | solo grazie alla rarità |",
        "|---|---|---|---|",
    ]
    for e in esiti:
        solo = (
            "sì"
            if e.solo_rarita_di_sicuro
            else "forse"
            if e.solo_rarita_al_piu
            else "no"
            if e.sopra
            else "—"
        )
        righe.append(
            f"| {e.slug} | {e.at.astimezone(UTC):%d/%m %H:%M} | {'sì' if e.sopra else 'no'} "
            f"| {solo} |"
        )
    return [*righe, ""]
