"""``limen satellite-images`` — le foto Sentinel di un'area prima e dopo un evento.

Cerca nel catalogo aperto i passaggi più vicini all'evento, chiede al
Copernicus Data Space al massimo quattro immagini (ottica e radar, prima e
dopo) e le salva nell'object store con la loro scheda. L'API e la fotografia
del sito leggono solo ciò che è salvato.

**Non entra nel punteggio, né negli alert.** Una foto già salvata per lo stesso
passaggio non si richiede: rilanciare il comando fra qualche giorno costa solo
le foto che mancavano.

Nello stesso giro cerca l'acqua vista da Copernicus GFM (:mod:`limen.core.satellite_water`):
dati aperti, nessuna unità. Se manca l'una restano le altre.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple

import httpx

from limen.config.settings import get_settings
from limen.core import satellite_images as foto
from limen.core import satellite_water
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data import satellite_images as archivio
from limen.data.db import acquire, connessione_dedicata, lifespan_pool
from limen.data.object_store import ObjectStore, build_object_store
from limen.integrations._http import SharedHttpClient, fetch_with_retry
from limen.integrations.copernicus import cdse_budget, gfm

if TYPE_CHECKING:
    import numpy as np
    from copernicus_ems.sentinelhub import SentinelHub
    from numpy.typing import NDArray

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
        # Il Process API si paga: i suoi tentativi li conta `_Giro._chiedi`.
        max_attempts=1 if request.url.path.endswith("/process") else 4,
    )


def _in_webp(tiff: bytes, qualita: int, copertura_min: float) -> bytes:
    """Il GeoTIFF del Process API come WebP con trasparenza; il grigio diventa RGB."""
    import numpy as np
    from rasterio.io import MemoryFile

    with MemoryFile(tiff) as memoria, memoria.open() as src:
        bande = src.read()
    colori, maschera = bande[:-1], bande[-1:]
    if maschera.astype(bool).mean() < copertura_min:
        raise ValueError("l'immagine non copre l'area")
    if colori.shape[0] == 1:
        colori = np.repeat(colori, 3, axis=0)
    rgba = np.concatenate([colori, maschera]).astype("uint8")
    return _webp(rgba, QUALITY=qualita)


def _webp(rgba: NDArray[np.uint8], **opzioni: Any) -> bytes:
    from rasterio.io import MemoryFile

    with MemoryFile() as memoria:
        with memoria.open(
            driver="WEBP",
            width=rgba.shape[2],
            height=rgba.shape[1],
            count=4,
            dtype="uint8",
            **opzioni,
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
    """Una serie in lavorazione. La scheda si salva dopo ogni foto: ciò che è
    stato pagato resta anche se il giro si ferma a metà."""

    hub: SentinelHub | None
    store: ObjectStore
    cfg: foto.ConfigFoto
    area: foto.Riquadro
    comune: Comune
    hazard: HazardType
    evento: datetime
    adesso: datetime
    gia: dict[tuple[str, str], foto.Foto]
    gia_acqua: foto.Acqua | None = None
    fatte: dict[tuple[str, str], foto.Foto] = field(default_factory=dict)
    vista: foto.Acqua | None = None
    spese: float = field(default=0.0)

    @property
    def id(self) -> str:
        return foto.id_serie(self.evento, self.comune.istat, self.hazard)

    def serie(self) -> foto.Serie:
        """La scheda di adesso: le foto non ancora guardate restano com'erano."""
        immagini = [
            self.fatte.get((k, m))
            or foto.riusabile(self.gia.get((k, m)), self.evento, self._orbita_salvata(k, m))
            or foto.Foto(kind=k, moment=m, missing_reason="failed")
            for k, m in foto.FOTO
        ]
        return foto.Serie(
            id=self.id,
            istat_code=self.comune.istat,
            name=self.comune.nome,
            aoi_id=self.comune.aoi_id,
            hazard=self.hazard,
            event_at=self.evento,
            created_at=self.adesso,
            bounds=self.area.bounds,
            attribution=foto.attribuzione(immagini),
            images=immagini,
            water=self.vista or foto.acqua_riusabile(self.gia_acqua, self.evento),
        )

    def _orbita_salvata(self, tipo: foto.Tipo, momento: foto.Momento) -> int | None:
        """L'orbita che la foto radar non ancora guardata deve avere per stare in coppia."""
        altra = self.fatte.get((tipo, "after" if momento == "before" else "before"))
        if altra is not None and altra.file:
            return altra.relative_orbit
        salvata = self.gia.get((tipo, momento))
        return salvata.relative_orbit if salvata else None

    async def _chiedi(self, r: foto.Richiesta, cosa: str) -> bytes:
        """Una richiesta, ogni tentativo prenotato: una risposta persa può essere costata."""
        from copernicus_ems.errors import EmsError

        assert self.hub is not None
        for ultimo in [False] * (self.cfg.rete.tentativi - 1) + [True]:
            await cdse_budget.prenota(r.pu, f"{self.id}:{cosa}", datetime.now(UTC))
            self.spese += r.pu
            try:
                return await self.hub.process(r.corpo, pu=r.pu)
            except (EmsError, httpx.HTTPError):
                if ultimo:
                    raise
        raise AssertionError("tentativi >= 1")

    async def ottica(self, passaggi: Sequence[foto.Passaggio], momento: foto.Momento) -> None:
        """Il passaggio più vicino con poche nubi **sull'area**."""
        await self._segna("optical", momento, None, self._ottica(passaggi, momento))

    async def _ottica(self, passaggi: Sequence[foto.Passaggio], momento: foto.Momento) -> foto.Foto:
        nuvolose = False
        gia = foto.riusabile(self.gia.get(("optical", momento)), self.evento, None)
        for p in foto.candidati(passaggi, self.evento, momento)[: self.cfg.nubi.sonde_max]:
            if gia is not None and gia.acquired_at == p.quando:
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

    async def radar(self, p: foto.Passaggio | None, momento: foto.Momento) -> None:
        await self._segna("radar", momento, p, self._radar(p, momento))

    async def _radar(self, p: foto.Passaggio | None, momento: foto.Momento) -> foto.Foto:
        if p is None:
            return self._assente("radar", momento, nuvolose=False)
        gia = foto.riusabile(self.gia.get(("radar", momento)), self.evento, p.orbita)
        if gia is not None and gia.acquired_at == p.quando:
            return gia
        return await self._scarica("radar", momento, p, None)

    async def _segna(
        self,
        tipo: foto.Tipo,
        momento: foto.Momento,
        p: foto.Passaggio | None,
        lavoro: Awaitable[foto.Foto],
    ) -> None:
        """Attende una foto e salva la scheda; se non riesce tiene quella di prima, se vale."""
        from copernicus_ems.errors import EmsError
        from rasterio.errors import RasterioError

        try:
            fatta = await lavoro
        except (
            EmsError,
            httpx.HTTPError,
            RasterioError,
            ValueError,
            cdse_budget.OltreTettoError,
        ) as exc:
            log.warning(
                "integration.degraded", source="cdse", image=f"{tipo}_{momento}", error=str(exc)
            )
            gia = foto.riusabile(
                self.gia.get((tipo, momento)), self.evento, p.orbita if p else None
            )
            fatta = gia or foto.Foto(kind=tipo, moment=momento, missing_reason="failed")
        self.fatte[(tipo, momento)] = fatta
        await archivio.salva(self.store, self.serie())

    async def acqua(self) -> None:
        """L'acqua vista da GFM; senza una mappa nuova tiene quella di prima, se vale."""
        from rasterio.errors import RasterioError

        try:
            async with asyncio.timeout(self.cfg.acqua.durata_max_minuti * 60):
                vista = await self._acqua()
        except (httpx.HTTPError, RasterioError, ValueError, TimeoutError) as exc:
            log.warning(
                "integration.degraded", source="gfm", error=str(exc), error_type=type(exc).__name__
            )
            vista = foto.Acqua(status="failed")
        # Un catalogo per un momento vuoto non cancella ciò che si è già visto.
        gia = None if vista.file else foto.acqua_riusabile(self.gia_acqua, self.evento)
        self.vista = gia or vista
        await archivio.salva(self.store, self.serie())

    async def _acqua(self) -> foto.Acqua:
        cfg = self.cfg.acqua
        lato = round(self.cfg.area.lato_km * 1000 / cfg.risoluzione_m)
        fine = self.evento + timedelta(days=self.cfg.ricerca.dopo_giorni)
        scene = await gfm.cerca(self.area, self.evento, min(fine, self.adesso), cfg)
        for passaggio in satellite_water.passaggi(scene, cfg.passaggio_minuti):
            piene = [await gfm.leggi(s.piena, self.area, lato) for s in passaggio]
            if all((p == satellite_water.VUOTO).all() for p in piene):
                continue
            escluse = [await gfm.leggi(s.esclusione, self.area, lato) for s in passaggio]
            if satellite_water.quota_ripresa(escluse) < self.cfg.ricerca.copertura_min:
                continue
            utili = [
                (s, p, e)
                for s, p, e in zip(passaggio, piene, escluse, strict=True)
                if (e != satellite_water.VUOTO).any()
            ]
            classi = satellite_water.unisci(
                [
                    satellite_water.classifica(p, e, await gfm.leggi(s.acqua, self.area, lato))
                    for s, p, e in utili
                ]
            )
            quando = utili[0][0].quando
            nome = foto.nome_file("water", "after", quando)
            immagine = _webp(satellite_water.colora(classi, cfg), LOSSLESS=True)
            await archivio.salva_foto(self.store, self.id, nome, immagine)
            return satellite_water.scheda(classi, nome, quando, self.evento, self.cfg)
        return foto.Acqua(status="not_yet" if self.adesso < fine else "no_pass")

    def _assente(self, tipo: foto.Tipo, momento: foto.Momento, *, nuvolose: bool) -> foto.Foto:
        motivo = foto.motivo_assenza(momento, self.evento, self.adesso, self.cfg, nuvolose=nuvolose)
        return foto.Foto(kind=tipo, moment=momento, missing_reason=motivo)

    async def _scarica(
        self, tipo: foto.Tipo, momento: foto.Momento, p: foto.Passaggio, nubi: float | None
    ) -> foto.Foto:
        richiesta = foto.richiesta_ottica if tipo == "optical" else foto.richiesta_radar
        tiff = await self._chiedi(richiesta(self.area, p, self.cfg), f"{tipo}_{momento}")
        dati = _in_webp(tiff, self.cfg.resa.qualita_webp, self.cfg.ricerca.copertura_min)
        nome = foto.nome_file(tipo, momento, p.quando)
        await archivio.salva_foto(self.store, self.id, nome, dati)
        return foto.Foto(
            kind=tipo,
            moment=momento,
            file=nome,
            satellite=p.satellite,
            acquired_at=p.quando,
            cloud_pct=None if nubi is None else round(nubi, 1),
            relative_orbit=p.orbita,
            hours_from_event=foto.ore_dall_evento(p.quando, self.evento),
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
    area = foto.riquadro(comune.lon, comune.lat, cfg.area.lato_km)
    await archivio.prova_scrittura(store)
    prima = await archivio.leggi(store, foto.id_serie(evento, istat, hazard))
    giro = _Giro(
        hub=None,
        store=store,
        cfg=cfg,
        area=area,
        comune=comune,
        hazard=hazard,
        evento=evento,
        adesso=adesso,
        gia={(f.kind, f.moment): f for f in prima.images} if prima else {},
        gia_acqua=prima.water if prima else None,
    )
    # Per prima: non costa niente e non chiede chiavi, quindi resta anche se le foto non partono.
    await giro.acqua()

    credenziali = Credentials.from_env()
    await cdse_budget.controlla(foto.costo_massimo(area, cfg), adesso)
    dal = evento - timedelta(days=cfg.ricerca.prima_giorni)
    al = min(evento + timedelta(days=cfg.ricerca.dopo_giorni), adesso)
    async with open_client(timeout=60, send=_send) as catalogo:
        scene = {
            c: await fetch_scenes(catalogo, area.geojson, dal, al, collections=(c,))
            for c in (SENTINEL_2_L2A, SENTINEL_1_GRD)
        }
    passaggi = {c: foto.passaggi(s, area, cfg.ricerca.copertura_min) for c, s in scene.items()}

    async with SentinelHub(credenziali, send=_send) as hub:
        giro.hub = hub
        radar_prima, radar_dopo = foto.coppia_radar(passaggi[SENTINEL_1_GRD], evento)
        await giro.ottica(passaggi[SENTINEL_2_L2A], "before")
        await giro.ottica(passaggi[SENTINEL_2_L2A], "after")
        await giro.radar(radar_prima, "before")
        await giro.radar(radar_dopo, "after")
    serie = giro.serie()
    await archivio.togli_superate(store, serie)
    tolte = await archivio.sfoltisci(store, cfg.conserva_serie)
    return {
        "serie": serie.id,
        "foto": sum(1 for f in serie.images if f.file),
        "mancanti": {
            f"{f.kind}_{f.moment}": f.missing_reason for f in serie.images if f.missing_reason
        },
        "acqua": serie.water.status if serie.water else None,
        "unita": round(giro.spese, 1),
        "serie_tolte": len(tolte),
    }


@asynccontextmanager
async def _da_solo() -> AsyncIterator[None]:
    """Una richiesta di foto alla volta, da MCP o da riga di comando."""
    async with connessione_dedicata() as conn:
        if not await conn.fetchval(
            "SELECT pg_try_advisory_lock(hashtext('limen-satellite-images'))"
        ):
            raise RichiestaNonValidaError("un'altra richiesta di foto è in corso")
        yield


async def run(istat: str, hazard: str, when: str) -> int:
    """0 = serie salvata, anche incompleta; 1 = non riuscita; 2 = richiesta o tetto."""
    from copernicus_ems.errors import EmsError

    adesso = datetime.now(UTC)
    try:
        pericolo, evento = interpreta(istat, hazard, when, adesso)
        tempo = foto.carica_config().rete.durata_max_minuti * 60
        async with lifespan_pool(), _da_solo(), asyncio.timeout(tempo):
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
