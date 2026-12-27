"""Le foto Sentinel prima e dopo un evento: che cosa chiedere, senza rete.

Area, scelta del passaggio, richieste al Process API, costo in unità e scheda
della serie. Le foto si guardano e basta: niente di qui arriva a un punteggio.
Un'immagine che manca ha sempre un motivo, perché «non fotografato» non è
«non è successo niente».
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import TYPE_CHECKING, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from limen.core.models.hazard import HazardType

if TYPE_CHECKING:
    from copernicus_ems.scenes import Scene

Tipo = Literal["optical", "radar"]
Momento = Literal["before", "after"]
Motivo = Literal["cloudy", "no_pass", "not_yet", "failed"]
EsitoAcqua = Literal["observed", "not_observable", "no_pass", "not_yet", "failed"]

#: L'ordine in cui l'API elenca le quattro foto di una serie.
FOTO: tuple[tuple[Tipo, Momento], ...] = (
    ("optical", "before"),
    ("optical", "after"),
    ("radar", "before"),
    ("radar", "after"),
)
FILE = re.compile(r"^((optical|radar)_(before|after)|water_after)_\d{8}T\d{6}\.webp$")
#: La proiezione in cui la mappa disegna le immagini.
CRS_MAPPA = "EPSG:3857"
ID_SERIE = re.compile(r"^\d{8}-\d{6}-(landslide|flood|wildfire)$")

_RAGGIO = 6378137.0
#: Le classi SCL di Sentinel-2 che nascondono il suolo: nubi medie, alte, cirri.
_SCL_NUBI = (8, 9, 10)
_CRS = "http://www.opengis.net/def/crs/EPSG/0/3857"


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Area(_Rigido):
    lato_km: float = Field(gt=0, le=20)
    risoluzione_m: float = Field(ge=10)


class Ricerca(_Rigido):
    dal: date
    prima_giorni: int = Field(gt=0)
    dopo_giorni: int = Field(gt=0)
    copertura_min: float = Field(gt=0, le=1)
    margine_minuti: float = Field(gt=0, le=50)


class Nubi(_Rigido):
    max_pct: float = Field(ge=0, le=100)
    sonda_m: float = Field(ge=20)
    sonde_max: int = Field(gt=0)


class Rete(_Rigido):
    tentativi: int = Field(ge=1)
    durata_max_minuti: float = Field(gt=0)


class Resa(_Rigido):
    guadagno_ottico: float = Field(gt=0)
    gamma_ottico: float = Field(ge=1)
    radar_db: tuple[float, float]
    qualita_webp: int = Field(ge=1, le=100)


class Colore(_Rigido):
    colore: str = Field(pattern=r"^#[0-9a-f]{6}$")
    opacita: float = Field(gt=0, le=1)

    @property
    def rgba(self) -> tuple[int, int, int, int]:
        r, g, b = bytes.fromhex(self.colore[1:])
        return r, g, b, round(255 * self.opacita)


class ColoriAcqua(_Rigido):
    allagato: Colore
    abituale: Colore
    non_osservabile: Colore
    asciutto: Colore


class AcquaVista(_Rigido):
    catalogo: str = Field(pattern=r"^https://")
    archivio: str = Field(pattern=r"^https://.+/$")
    raccolta: str
    per_pagina: int = Field(gt=0, le=1000)
    pagine_max: int = Field(gt=0)
    risoluzione_m: float = Field(ge=20)
    osservabile_min: float = Field(gt=0, le=1)
    passaggio_minuti: float = Field(gt=0, le=45)
    durata_max_minuti: float = Field(gt=0)
    colori: ColoriAcqua


class Pubblico(_Rigido):
    serie: int = Field(ge=0)
    peso_mb: float = Field(ge=0)


class ConfigFoto(_Rigido):
    area: Area
    ricerca: Ricerca
    nubi: Nubi
    rete: Rete
    resa: Resa
    acqua: AcquaVista
    conserva_serie: int = Field(gt=0)
    pubblico: Pubblico


@cache
def carica_config() -> ConfigFoto:
    testo = resources.files("limen.config").joinpath("satellite_images.yaml").read_text("utf-8")
    return ConfigFoto.model_validate(yaml.safe_load(testo))


class Foto(BaseModel):
    """Una delle quattro foto: il file, oppure perché non c'è."""

    model_config = ConfigDict(extra="forbid")

    kind: Tipo
    moment: Momento
    file: str | None = None
    satellite: str | None = None
    acquired_at: datetime | None = None
    cloud_pct: float | None = None
    relative_orbit: int | None = None
    hours_from_event: float | None = None
    missing_reason: Motivo | None = None


class Acqua(BaseModel):
    """L'acqua vista da GFM dopo l'evento, oppure perché non si sa."""

    model_config = ConfigDict(extra="forbid")

    status: EsitoAcqua
    file: str | None = None
    satellite: str | None = None
    acquired_at: datetime | None = None
    hours_from_event: float | None = None
    flood_km2: float | None = None
    permanent_km2: float | None = None
    observable_pct: float | None = None
    attribution: str | None = None


class Serie(BaseModel):
    """La scheda di una serie: la risposta dell'API, un elemento per evento."""

    model_config = ConfigDict(extra="forbid")

    id: str
    istat_code: str
    name: str
    aoi_id: str
    hazard: HazardType
    event_at: datetime
    created_at: datetime
    bounds: tuple[float, float, float, float]
    attribution: str
    images: list[Foto]
    #: ``None``: serie salvata prima che si cercasse l'acqua.
    water: Acqua | None = None

    def file_salvati(self) -> list[str]:
        nomi = [f.file for f in self.images] + [self.water.file if self.water else None]
        return [n for n in nomi if n]


def id_serie(evento: datetime, istat: str, hazard: HazardType) -> str:
    """Un comune, un pericolo, un giorno: rifarla aggiorna la stessa serie."""
    return f"{evento.astimezone(UTC):%Y%m%d}-{istat}-{hazard.value}"


def controlla_evento(evento: datetime, adesso: datetime, cfg: ConfigFoto) -> str | None:
    """Perché l'evento non si può fotografare, o ``None``."""
    if evento.tzinfo is None:
        return "l'ora dell'evento deve avere il fuso, per esempio +01:00"
    if evento > adesso:
        return "l'evento è nel futuro"
    if evento.date() < cfg.ricerca.dal:
        return f"l'evento è prima del {cfg.ricerca.dal}: l'archivio non lo copre"
    return None


@dataclass(frozen=True, slots=True)
class Riquadro:
    """L'area in Web Mercator, la proiezione in cui la mappa disegna l'immagine."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        o, s = _lonlat(self.x0, self.y0)
        e, n = _lonlat(self.x1, self.y1)
        return (round(o, 6), round(s, 6), round(e, 6), round(n, 6))

    @property
    def geojson(self) -> dict[str, Any]:
        o, s, e, n = self.bounds
        return {"type": "Polygon", "coordinates": [[[o, s], [e, s], [e, n], [o, n], [o, s]]]}


def _lonlat(x: float, y: float) -> tuple[float, float]:
    return (
        math.degrees(x / _RAGGIO),
        math.degrees(2 * math.atan(math.exp(y / _RAGGIO)) - math.pi / 2),
    )


def riquadro(lon: float, lat: float, lato_km: float) -> Riquadro:
    """Il quadrato di ``lato_km`` sul terreno: Web Mercator allunga di 1/cos(lat)."""
    x = math.radians(lon) * _RAGGIO
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * _RAGGIO
    mezzo = lato_km * 500 / math.cos(math.radians(lat))
    return Riquadro(x - mezzo, y - mezzo, x + mezzo, y + mezzo)


@dataclass(frozen=True, slots=True)
class Passaggio:
    """Le scene di uno stesso passaggio che insieme coprono l'area."""

    satellite: str
    quando: datetime
    orbita: int | None


def passaggi(scene: Sequence[Scene], area: Riquadro, copertura_min: float) -> list[Passaggio]:
    """I passaggi che coprono l'area, in ordine di tempo."""
    from shapely.geometry import box, shape
    from shapely.ops import unary_union

    gruppi: dict[str, dict[str, Scene]] = {}
    for s in scene:
        gruppi.setdefault(s.datatake_id or s.id, {})[s.id] = s
    quadro = box(*area.bounds)
    fuori: list[Passaggio] = []
    for gruppo in gruppi.values():
        scene_passaggio = sorted(gruppo.values(), key=lambda s: s.time)
        impronta = unary_union([shape(s.geometry).buffer(0) for s in scene_passaggio])
        if impronta.intersection(quadro).area / quadro.area < copertura_min:
            continue
        prima = scene_passaggio[0]
        fuori.append(Passaggio(nome_satellite(prima.platform), prima.time, prima.relative_orbit))
    return sorted(fuori, key=lambda p: p.quando)


def nome_satellite(piattaforma: str) -> str:
    """``sentinel-2a`` → ``Sentinel-2A``."""
    testa, _, coda = piattaforma.strip().partition("-")
    return f"{testa.capitalize()}-{coda.upper()}" if coda else testa.capitalize()


def candidati(p: Sequence[Passaggio], evento: datetime, momento: Momento) -> list[Passaggio]:
    """I passaggi prima o dopo l'evento, dal più vicino."""
    if momento == "before":
        return sorted((x for x in p if x.quando < evento), key=lambda x: x.quando, reverse=True)
    return sorted((x for x in p if x.quando >= evento), key=lambda x: x.quando)


def coppia_radar(
    p: Sequence[Passaggio], evento: datetime
) -> tuple[Passaggio | None, Passaggio | None]:
    """Prima e dopo dalla stessa orbita: da orbite diverse cambiano le ombre, non il suolo."""
    prima, dopo = candidati(p, evento, "before"), candidati(p, evento, "after")
    for d in dopo:
        stessa = next((x for x in prima if x.orbita is not None and x.orbita == d.orbita), None)
        if stessa is not None:
            return stessa, d
    # Senza una coppia: il «dopo» da solo se c'è, altrimenti l'ultimo «prima».
    return (None, dopo[0]) if dopo else (prima[0] if prima else None, None)


def nome_file(tipo: Tipo | Literal["water"], momento: Momento, quando: datetime) -> str:
    """Un file per passaggio: una scheda vecchia non punta mai a un'immagine nuova."""
    return f"{tipo}_{momento}_{quando.astimezone(UTC):%Y%m%dT%H%M%S}.webp"


def ore_dall_evento(quando: datetime, evento: datetime) -> float:
    return round((quando - evento).total_seconds() / 3600, 1)


def riusabile(gia: Foto | None, evento: datetime, orbita: int | None) -> Foto | None:
    """La foto già salvata, se vale ancora: dalla parte giusta dell'evento (l'ora può
    essere stata corretta) e, per il radar, dell'orbita scelta per la coppia."""
    if gia is None or gia.file is None or gia.acquired_at is None:
        return None
    if (gia.acquired_at < evento) != (gia.moment == "before"):
        return None
    if gia.kind == "radar" and gia.relative_orbit != orbita:
        return None
    return gia.model_copy(update={"hours_from_event": ore_dall_evento(gia.acquired_at, evento)})


def acqua_riusabile(gia: Acqua | None, evento: datetime) -> Acqua | None:
    """L'acqua già salvata, se resta dopo l'evento anche con l'ora corretta."""
    if gia is None or gia.file is None or gia.acquired_at is None or gia.acquired_at < evento:
        return None
    return gia.model_copy(update={"hours_from_event": ore_dall_evento(gia.acquired_at, evento)})


def motivo_assenza(
    momento: Momento, evento: datetime, adesso: datetime, cfg: ConfigFoto, *, nuvolose: bool
) -> Motivo:
    """Perché una foto manca: può ancora arrivare, era nuvoloso, o nessun passaggio."""
    if momento == "after" and adesso < evento + timedelta(days=cfg.ricerca.dopo_giorni):
        return "not_yet"
    return "cloudy" if nuvolose else "no_pass"


@dataclass(frozen=True, slots=True)
class Richiesta:
    """Il corpo per il Process API e quanto costa."""

    corpo: dict[str, Any]
    pu: float


def _richiesta(
    area: Riquadro,
    metri: float,
    cfg: ConfigFoto,
    quando: datetime,
    dato: dict[str, Any],
    evalscript: str,
    *,
    bande: int,
    orto: bool,
) -> Richiesta:
    from copernicus_ems.sentinelhub import estimate_pu, pass_window

    pixel = round(cfg.area.lato_km * 1000 / metri)
    dal, al = pass_window(quando, minutes=cfg.ricerca.margine_minuti)
    filtro = {
        **dato.get("dataFilter", {}),
        "timeRange": {"from": _iso(dal), "to": _iso(al)},
    }
    return Richiesta(
        corpo={
            "input": {
                "bounds": {
                    "bbox": [area.x0, area.y0, area.x1, area.y1],
                    "properties": {"crs": _CRS},
                },
                "data": [{**dato, "dataFilter": filtro}],
            },
            "output": {
                "width": pixel,
                "height": pixel,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}],
            },
            "evalscript": evalscript,
        },
        pu=estimate_pu(pixel, pixel, bands=bande, float32=False, orthorectify=orto),
    )


def _iso(quando: datetime) -> str:
    return quando.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _script(ingressi: str, uscite: int, valore: str) -> str:
    return (
        "//VERSION=3\n"
        f"function setup(){{return{{input:[{ingressi}],"
        f'output:{{bands:{uscite},sampleType:"UINT8"}}}}}}\n'
        f"function evaluatePixel(s){{{valore}}}\n"
    )


def richiesta_ottica(area: Riquadro, p: Passaggio, cfg: ConfigFoto) -> Richiesta:
    """Colori naturali, più la maschera di dove l'immagine esiste."""
    g, esponente = cfg.resa.guadagno_ottico, 1 / cfg.resa.gamma_ottico
    script = _script(
        '"B04","B03","B02","dataMask"',
        4,
        f"const c=v=>255*Math.pow(Math.min(1,Math.max(0,{g}*v)),{esponente:.4f});"
        "return[c(s.B04),c(s.B03),c(s.B02),255*s.dataMask]",
    )
    return _richiesta(
        area,
        cfg.area.risoluzione_m,
        cfg,
        p.quando,
        {"type": "sentinel-2-l2a"},
        script,
        bande=3,
        orto=False,
    )


def richiesta_radar(area: Riquadro, p: Passaggio, cfg: ConfigFoto) -> Richiesta:
    """Retrodiffusione VV in decibel, dal nero al bianco: l'acqua ferma è scura."""
    basso, alto = cfg.resa.radar_db
    script = _script(
        '"VV","dataMask"',
        2,
        f"const d=10*Math.log10(Math.max(s.VV,1e-6));"
        f"return[255*Math.min(1,Math.max(0,(d-({basso}))/({alto - basso}))),255*s.dataMask]",
    )
    return _richiesta(
        area,
        cfg.area.risoluzione_m,
        cfg,
        p.quando,
        {
            "type": "sentinel-1-grd",
            "dataFilter": {"acquisitionMode": "IW", "polarization": "DV"},
            "processing": {
                "backCoeff": "GAMMA0_ELLIPSOID",
                "orthorectify": "true",
                "demInstance": "COPERNICUS_30",
            },
        },
        script,
        bande=1,
        orto=True,
    )


def richiesta_nubi(area: Riquadro, p: Passaggio, cfg: ConfigFoto) -> Richiesta:
    """1 dove una nube nasconde il suolo; la seconda banda dice dove c'è l'immagine."""
    nube = "||".join(f"s.SCL==={c}" for c in _SCL_NUBI)
    return _richiesta(
        area,
        cfg.nubi.sonda_m,
        cfg,
        p.quando,
        {"type": "sentinel-2-l2a"},
        _script('"SCL","dataMask"', 2, f"return[({nube})?1:0,s.dataMask]"),
        bande=1,
        orto=False,
    )


def costo_massimo(area: Riquadro, cfg: ConfigFoto) -> float:
    """Le unità di una serie intera, tutte le prove delle nubi comprese."""
    p = Passaggio("", datetime(2020, 1, 1, tzinfo=UTC), None)
    foto = richiesta_ottica(area, p, cfg).pu + richiesta_radar(area, p, cfg).pu
    return 2 * (foto + cfg.nubi.sonde_max * richiesta_nubi(area, p, cfg).pu)


def attribuzione(foto: Sequence[Foto]) -> str:
    """La frase della licenza Sentinel, con gli anni delle immagini."""
    from copernicus_ems.sentinelhub import SENTINEL_CREDIT

    anni = sorted({f.acquired_at.year for f in foto if f.acquired_at is not None})
    return " ".join([SENTINEL_CREDIT, ", ".join(map(str, anni))]).strip()


def scegli_pubbliche(serie: Sequence[Serie], pesi: dict[str, int], limite: Pubblico) -> list[Serie]:
    """Le serie più recenti con almeno un'immagine, finché stanno nel numero e nel peso."""
    scelte: list[Serie] = []
    resto = limite.peso_mb * 1_000_000
    for s in sorted(serie, key=lambda s: s.event_at, reverse=True):
        peso = pesi.get(s.id, 0)
        if len(scelte) >= limite.serie:
            break
        if not s.file_salvati() or peso > resto:
            continue
        scelte.append(s)
        resto -= peso
    return scelte
