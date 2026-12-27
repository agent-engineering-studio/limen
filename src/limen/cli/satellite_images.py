"""``limen satellite-images`` — le foto Sentinel di un'area prima e dopo un evento.

Cerca nel catalogo aperto i passaggi più vicini all'evento, chiede al
Copernicus Data Space al massimo quattro immagini (ottica e radar, prima e
dopo) e le salva nell'object store con la loro scheda. L'API e la fotografia
del sito leggono solo ciò che è salvato.

**Non entra nel punteggio, né negli alert.** Una foto già salvata per lo stesso
passaggio non si richiede: rilanciare il comando fra qualche giorno costa solo
le foto che mancavano.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple

import httpx

from limen.config.settings import get_settings
from limen.core import satellite_images as foto
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data import satellite_images as archivio
from limen.data.db import acquire, lifespan_pool
from limen.data.object_store import ObjectStore, build_object_store
from limen.integrations._http import SharedHttpClient, fetch_with_retry
from limen.integrations.copernicus import cdse_budget

if TYPE_CHECKING:
    from copernicus_ems.sentinelhub import SentinelHub

log = get_logger(__name__)

_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
_ISTAT = re.compile(r"^\d{6}$")


class RichiestaNonValidaError(ValueError):
    """Comune, pericolo o ora non fotografabili: si dice prima di spendere."""


class Comune(NamedTuple):
    istat: str
    nome: str
    aoi_id: str
    lon: float
    lat: float


def interpreta(istat: str, hazard: str, when: str, adesso: datetime) -> tuple[HazardType, datetime]:
    """Pericolo e ora dell'evento, o :class:`RichiestaNonValidaError`."""
    if not _ISTAT.match(istat):
        raise RichiestaNonValidaError("il codice ISTAT del comune ha 6 cifre")
    try:
        pericolo = HazardType(hazard)
    except ValueError as exc:
        raise RichiestaNonValidaError(f"pericolo sconosciuto: {hazard}") from exc
    try:
        evento = datetime.fromisoformat(when)
    except ValueError as exc:
        raise RichiestaNonValidaError(f"data non leggibile: {when}") from exc
    if motivo := foto.controlla_evento(evento, adesso, foto.carica_config()):
        raise RichiestaNonValidaError(motivo)
    return pericolo, evento.astimezone(UTC)


async def _comune(istat: str) -> Comune:
    async with acquire() as conn:
        riga = await conn.fetchrow(
            "SELECT istat_code, name, aoi_id, ST_X(centroid) AS lon, ST_Y(centroid) AS lat "
            "FROM comuni WHERE istat_code = $1",
            istat,
        )
    if riga is None:
        raise RichiestaNonValidaError(f"comune sconosciuto: {istat}")
    return Comune(riga["istat_code"], riga["name"], riga["aoi_id"], riga["lon"], riga["lat"])


async def _send(request: httpx.Request) -> httpx.Response:
    return await fetch_with_retry(
        request.method,
        str(request.url),
        headers=request.headers,
        content=request.content,
        timeout=_TIMEOUT,
    )


def _in_webp(tiff: bytes, qualita: int) -> bytes:
    """Il GeoTIFF del Process API come WebP con trasparenza; il grigio diventa RGB."""
    import numpy as np
    from rasterio.io import MemoryFile

    with MemoryFile(tiff) as memoria, memoria.open() as src:
        bande = src.read()
    colori, maschera = bande[:-1], bande[-1:]
    if not maschera.any():
        raise ValueError("immagine vuota")
    if colori.shape[0] == 1:
        colori = np.repeat(colori, 3, axis=0)
    rgba = np.concatenate([colori, maschera]).astype("uint8")
    with MemoryFile() as memoria:
        with memoria.open(
            driver="WEBP",
            width=rgba.shape[2],
            height=rgba.shape[1],
            count=4,
            dtype="uint8",
            QUALITY=qualita,
        ) as dst:
            dst.write(rgba)
        return bytes(memoria.read())


def _quota_nubi(tiff: bytes, copertura_min: float) -> float | None:
    """Percentuale di nubi sull'area; ``None`` se l'immagine non la copre."""
    from rasterio.io import MemoryFile

    with MemoryFile(tiff) as memoria, memoria.open() as src:
        nubi, valida = src.read()
    viste = valida.astype(bool)
    if viste.mean() < copertura_min:
        return None
    return 100.0 * float(nubi[viste].mean())


@dataclass(slots=True)
class _Giro:
    """Una serie in lavorazione: che cosa c'era già e che cosa si chiede."""

    hub: SentinelHub
    store: ObjectStore
    cfg: foto.ConfigFoto
    area: foto.Riquadro
    evento: datetime
    adesso: datetime
    serie: str
    gia: dict[tuple[str, str], foto.Foto]
    spese: float = field(default=0.0)

    async def _chiedi(self, r: foto.Richiesta, cosa: str) -> bytes:
        await cdse_budget.prenota(r.pu, f"{self.serie}:{cosa}", datetime.now(UTC))
        self.spese += r.pu
        return await self.hub.process(r.corpo, pu=r.pu)

    async def ottica(self, passaggi: Sequence[foto.Passaggio], momento: foto.Momento) -> foto.Foto:
        """Il passaggio più vicino con poche nubi **sull'area**."""
        nuvolose = False
        gia = self.gia.get(("optical", momento))
        for p in foto.candidati(passaggi, self.evento, momento)[: self.cfg.nubi.sonde_max]:
            if gia is not None and gia.file and gia.acquired_at == p.quando:
                return gia
            sonda = foto.richiesta_nubi(self.area, p, self.cfg)
            nubi = _quota_nubi(
                await self._chiedi(sonda, f"nubi:{p.quando.isoformat()}"),
                self.cfg.ricerca.copertura_min,
            )
            if nubi is None:
                # Il catalogo la elenca ma l'archivio non la dà: non è una nube.
                log.warning("satellite_images.vuota", passaggio=p.quando.isoformat())
                continue
            if nubi > self.cfg.nubi.max_pct:
                nuvolose = True
                continue
            return await self._scarica("optical", momento, p, nubi)
        return self._assente("optical", momento, nuvolose=nuvolose)

    async def radar(self, p: foto.Passaggio | None, momento: foto.Momento) -> foto.Foto:
        if p is None:
            return self._assente("radar", momento, nuvolose=False)
        gia = self.gia.get(("radar", momento))
        if gia is not None and gia.file and gia.acquired_at == p.quando:
            return gia
        return await self._scarica("radar", momento, p, None)

    def _assente(self, tipo: foto.Tipo, momento: foto.Momento, *, nuvolose: bool) -> foto.Foto:
        motivo = foto.motivo_assenza(momento, self.evento, self.adesso, self.cfg, nuvolose=nuvolose)
        return foto.Foto(kind=tipo, moment=momento, missing_reason=motivo)

    async def _scarica(
        self, tipo: foto.Tipo, momento: foto.Momento, p: foto.Passaggio, nubi: float | None
    ) -> foto.Foto:
        from copernicus_ems.errors import EmsError
        from rasterio.errors import RasterioError

        richiesta = foto.richiesta_ottica if tipo == "optical" else foto.richiesta_radar
        nome = f"{tipo}_{momento}.webp"
        try:
            tiff = await self._chiedi(richiesta(self.area, p, self.cfg), f"{tipo}_{momento}")
            dati = _in_webp(tiff, self.cfg.resa.qualita_webp)
        except (EmsError, httpx.HTTPError, RasterioError, ValueError) as exc:
            log.warning("integration.degraded", source="cdse", image=nome, error=str(exc))
            gia = self.gia.get((tipo, momento))
            if gia is not None and gia.file:
                return gia
            return foto.Foto(kind=tipo, moment=momento, missing_reason="failed")
        await archivio.salva_foto(self.store, self.serie, nome, dati)
        return foto.Foto(
            kind=tipo,
            moment=momento,
            file=nome,
            satellite=p.satellite,
            acquired_at=p.quando,
            cloud_pct=None if nubi is None else round(nubi, 1),
            hours_from_event=round((p.quando - self.evento).total_seconds() / 3600, 1),
        )


async def esegui(
    istat: str, hazard: HazardType, evento: datetime, store: ObjectStore, *, adesso: datetime
) -> dict[str, Any]:
    """Cerca, scarica e salva una serie; il pool è già aperto."""
    from copernicus_ems.client import open_client
    from copernicus_ems.scenes import SENTINEL_1_GRD, SENTINEL_2_L2A, fetch_scenes
    from copernicus_ems.sentinelhub import Credentials, SentinelHub

    cfg = foto.carica_config()
    comune = await _comune(istat)
    credenziali = Credentials.from_env()
    area = foto.riquadro(comune.lon, comune.lat, cfg.area.lato_km)
    serie_id = foto.id_serie(evento, istat, hazard)
    await cdse_budget.controlla(foto.costo_massimo(area, cfg), adesso)

    dal = evento - timedelta(days=cfg.ricerca.prima_giorni)
    al = min(evento + timedelta(days=cfg.ricerca.dopo_giorni), adesso)
    async with open_client(timeout=60, send=_send) as catalogo:
        scene = {
            c: await fetch_scenes(catalogo, area.geojson, dal, al, collections=(c,))
            for c in (SENTINEL_2_L2A, SENTINEL_1_GRD)
        }
    passaggi = {c: foto.passaggi(s, area, cfg.ricerca.copertura_min) for c, s in scene.items()}

    prima = await archivio.leggi(store, serie_id)
    async with SentinelHub(credenziali, send=_send) as hub:
        giro = _Giro(
            hub=hub,
            store=store,
            cfg=cfg,
            area=area,
            evento=evento,
            adesso=adesso,
            serie=serie_id,
            gia={(f.kind, f.moment): f for f in prima.images} if prima else {},
        )
        radar_prima, radar_dopo = foto.coppia_radar(passaggi[SENTINEL_1_GRD], evento)
        immagini = [
            await giro.ottica(passaggi[SENTINEL_2_L2A], "before"),
            await giro.ottica(passaggi[SENTINEL_2_L2A], "after"),
            await giro.radar(radar_prima, "before"),
            await giro.radar(radar_dopo, "after"),
        ]
    serie = foto.Serie(
        id=serie_id,
        istat_code=comune.istat,
        name=comune.nome,
        aoi_id=comune.aoi_id,
        hazard=hazard,
        event_at=evento,
        created_at=adesso,
        bounds=area.bounds,
        attribution=foto.attribuzione(immagini),
        images=immagini,
    )
    await archivio.salva(store, serie)
    tolte = await archivio.sfoltisci(store, cfg.conserva_serie)
    return {
        "serie": serie_id,
        "foto": sum(1 for f in immagini if f.file),
        "mancanti": {
            f"{f.kind}_{f.moment}": f.missing_reason for f in immagini if f.missing_reason
        },
        "unita": round(giro.spese, 1),
        "serie_tolte": len(tolte),
    }


async def run(istat: str, hazard: str, when: str) -> int:
    """0 = serie salvata, anche incompleta; 1 = non riuscita; 2 = richiesta o tetto."""
    from copernicus_ems.errors import EmsError

    adesso = datetime.now(UTC)
    try:
        pericolo, evento = interpreta(istat, hazard, when, adesso)
        async with lifespan_pool():
            store = build_object_store(get_settings().object_store)
            esito = await esegui(istat, pericolo, evento, store, adesso=adesso)
    except (RichiestaNonValidaError, cdse_budget.OltreTettoError) as exc:
        log.error("satellite_images.rifiutata", motivo=str(exc))
        return 2
    except (EmsError, httpx.HTTPError, OSError) as exc:
        log.error("satellite_images.fallita", error=str(exc), error_type=type(exc).__name__)
        return 1
    finally:
        await SharedHttpClient.aclose()
    log.info("satellite_images.fatta", **esito)
    return 0
