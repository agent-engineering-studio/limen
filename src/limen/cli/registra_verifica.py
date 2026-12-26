"""``limen record-verification FILE...`` — un evento verificato entra nel registro.

Il fact check (skill ``limen-fact-check``) decide se un evento è successo e
quanto prima Limen lo aveva visto; questo comando ne salva il risultato,
qualunque sia l'esito, in ``verifiche_eventi`` (migrazione 074), con la misura
di anticipo.sql congelata prima che la retention di ``risk_assessments`` la
cancelli. Una frana va anche in ``landslide_events`` con ``source = 'stampa'``:
il backtest la legge accanto a ITALICA.

Un'alluvione dalla stampa resta solo nel registro: ``flood_events`` vuole il
perimetro osservato, e un comune preso per area allagata è l'errore che la
migrazione 040 documenta.

Idempotente: la chiave è lo slug, rieseguire riscrive la stessa riga.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely.geometry import Point

from limen.core import casi_evento
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.verifiche.esito import esito
from limen.data.db import lifespan_pool
from limen.data.migrate import run_migrations
from limen.data.repos import anticipo_repo, verifiche_eventi_repo
from limen.data.repos.candidati_eventi_repo import conta_testate
from limen.data.repos.landslide_events_repo import LandslideEvent
from limen.data.repos.landslide_events_repo import upsert_many as landslide_upsert
from limen.data.repos.verifiche_eventi_repo import VerificaEvento

log = get_logger(__name__)

SORGENTE_STAMPA = "stampa"


class _Evento(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quando: datetime
    precisione_ora: Literal["T1", "T2", "T3"]
    luogo: str = Field(min_length=1)
    regione: str | None = None
    comuni: list[str] = Field(min_length=1)
    lon: float | None = Field(default=None, ge=-180, le=180)
    lat: float | None = Field(default=None, ge=-90, le=90)
    precisione_luogo: Literal["P0", "P1", "P10", "P100"] | None = None

    @model_validator(mode="after")
    def _punto_intero(self) -> Self:
        if self.quando.tzinfo is None:
            raise ValueError("evento.quando senza fuso: l'ora italiana va dichiarata")
        if (self.lon is None) != (self.lat is None):
            raise ValueError("evento.lon e evento.lat vanno insieme")
        if self.lon is not None and self.precisione_luogo is None:
            raise ValueError("un punto dalla notizia vuole la sua precisione_luogo")
        return self


class _Registro(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=1)
    pericolo: HazardType
    esito: Literal["anticipata", "contemporanea", "mancata", "non_verificabile"]
    motivo: str | None = None
    evento: _Evento
    fonti: list[dict[str, Any]] = Field(min_length=1)
    misura: dict[str, Any]


def leggi(path: Path) -> VerificaEvento:
    """Valida il file del fact check e lo traduce nella riga del registro."""
    return _verifica(_Registro.model_validate_json(path.read_text(encoding="utf-8")))


def _verifica(r: _Registro) -> VerificaEvento:
    e = r.evento
    return VerificaEvento(
        slug=r.slug,
        hazard=r.pericolo,
        esito=r.esito,
        motivo=r.motivo,
        evento_at=e.quando,
        precisione_ora=e.precisione_ora,
        luogo=e.luogo,
        regione=e.regione,
        comuni=tuple(e.comuni),
        punto=Point(e.lon, e.lat) if e.lon is not None and e.lat is not None else None,
        precisione_luogo=e.precisione_luogo,
        fonti=tuple(r.fonti),
        misura=r.misura,
    )


def frana_da_verifica(
    v: VerificaEvento, punto: Point, precisione: str, *, sorgente: str = SORGENTE_STAMPA
) -> LandslideEvent:
    return LandslideEvent(
        id=f"{sorgente}:{v.slug}",
        source=sorgente,
        event_time=v.evento_at,
        geom=punto,
        temporal_accuracy=v.precisione_ora,
        geographic_accuracy=precisione,
        region=v.regione,
        municipality=v.luogo,
        attributes={
            "slug": v.slug,
            "comuni": list(v.comuni),
            "fonti": [f.get("url") for f in v.fonti if f.get("url")],
        },
    )


def _con_esito_della_regola(v: VerificaEvento) -> VerificaEvento:
    deciso, motivo = esito(v.misura)
    if deciso != v.esito:
        log.warning("registra_verifica.esito_corretto", slug=v.slug, era=v.esito, esito=deciso)
    return replace(v, esito=deciso, motivo=motivo)


async def registra(verifiche: list[VerificaEvento], *, solo_nuovi: bool) -> dict[str, str]:
    """Scrive le verifiche; per slug, ``registrata`` o lo slug dell'evento già presente."""
    esiti: dict[str, str] = {}
    frane: list[LandslideEvent] = []
    for v in verifiche:
        gia: str | None = None
        if solo_nuovi:
            gia, luogo = await verifiche_eventi_repo.inserisci_nuovo(v)
        else:
            luogo = await verifiche_eventi_repo.upsert(v)
        if gia is not None:
            log.info("registra_verifica.gia_registrata", slug=v.slug, come=gia)
            esiti[v.slug] = gia
            continue
        esiti[v.slug] = "registrata"
        log.info("registra_verifica.registrata", slug=v.slug, esito=v.esito)
        if v.hazard is not HazardType.LANDSLIDE:
            continue
        if luogo is None:
            log.warning("registra_verifica.frana_senza_punto", slug=v.slug)
            continue
        frane.append(frana_da_verifica(v, *luogo))
    await landslide_upsert(frane)
    return esiti


async def run(paths: list[str], *, solo_nuovi: bool = False) -> int:
    """Con ``solo_nuovi`` (attività non sorvegliata) non applica migrazioni, non
    riscrive un evento già registrato e l'esito lo decide la regola in codice."""
    verifiche: list[VerificaEvento] = []
    for p in paths:
        try:
            v = leggi(Path(p))
            verifiche.append(_con_esito_della_regola(v) if solo_nuovi else v)
        except (OSError, KeyError, ValueError) as exc:
            log.error("registra_verifica.file_non_valido", path=p, error=str(exc))
            return 2

    async with lifespan_pool():
        if not solo_nuovi:
            await run_migrations()
        esiti = await registra(verifiche, solo_nuovi=solo_nuovi)
        totali = await verifiche_eventi_repo.count_by_esito()
    registrate = sum(1 for e in esiti.values() if e == "registrata")
    log.info("registra_verifica.done", registrate=registrate, **totali)
    return 0


class EventoRifiutatoError(ValueError):
    """I fatti dati non bastano a registrare un evento."""


def controlla_fonti(fonti: list[dict[str, Any]]) -> None:
    """Due testate indipendenti, o una fonte dichiarata ``istituzionale``.

    Il conto è quello della raccolta automatica: un articolo ricopiato vale uno.
    """
    for f in fonti:
        if any(not str(f.get(c) or "").strip() for c in ("testata", "titolo")):
            raise EventoRifiutatoError("ogni fonte vuole testata, titolo e url")
        url = urlsplit(str(f.get("url") or ""))
        if url.scheme not in ("http", "https") or not url.hostname:
            raise EventoRifiutatoError("ogni fonte vuole il suo url http(s)")
    if not any(f.get("istituzionale") is True for f in fonti) and conta_testate(tuple(fonti)) < 2:
        raise EventoRifiutatoError("servono due testate indipendenti, o una fonte istituzionale")


async def registra_evento(
    *, slug: str, pericolo: str, evento: dict[str, Any], fonti: list[dict[str, Any]]
) -> dict[str, Any]:
    """Registra un evento verificato partendo dai soli fatti (MCP, #1058).

    La misura di Limen, il confronto con il bollettino e l'esito li calcola Limen:
    chi chiama non può darli. Un evento già registrato non si riscrive.
    """
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise EventoRifiutatoError("slug: minuscole, cifre e trattini")
    controlla_fonti(fonti)
    try:
        hazard, fatti = HazardType(pericolo), _Evento.model_validate(evento)
    except ValueError as exc:
        raise EventoRifiutatoError(str(exc)) from exc
    if fatti.quando > datetime.now(UTC):
        raise EventoRifiutatoError("l'evento è nel futuro")
    if ignoti := set(fatti.comuni) - await verifiche_eventi_repo.comuni_noti(fatti.comuni):
        raise EventoRifiutatoError(f"comuni sconosciuti: {', '.join(sorted(ignoti))}")
    misura = await anticipo_repo.misura(
        comuni=fatti.comuni,
        hazard=hazard,
        evento_at=fatti.quando,
        tolleranza_ore=anticipo_repo.tolleranza_per(fatti.precisione_ora),
    )
    misura["confronto"] = await casi_evento.caso(hazard, fatti.quando, fatti.comuni)
    deciso, motivo = esito(misura)
    v = _verifica(
        _Registro(
            slug=slug,
            pericolo=hazard,
            esito=deciso,
            motivo=motivo,
            evento=fatti,
            fonti=fonti,
            misura=misura,
        )
    )
    come = (await registra([v], solo_nuovi=True))[slug]
    if come != "registrata":
        return {"registrato": False, "gia_presente": come}
    return {
        "registrato": True,
        "slug": slug,
        "esito": deciso,
        "motivo": motivo,
        "caso": misura["confronto"]["caso"],
        "mancano": misura["confronto"]["mancano"],
    }
