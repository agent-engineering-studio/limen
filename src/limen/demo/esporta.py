"""``limen export-demo``: la fotografia dei dati per la demo statica.

Le risposte sono quelle delle app di Limen, chiamate nello stesso processo; i
campi li decide :mod:`limen.demo.contratto`. L'esportazione legge soltanto, e
o esce intera o non esce: si scrive in ``data.tmp`` e si rinomina alla fine.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import shutil
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from limen import __version__
from limen.cli.provenienza import commit
from limen.config.catalogo_dati import catalogo_per
from limen.config.settings import get_settings
from limen.core.eventi import attribuzione
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.satellite_images import Serie, carica_config, scegli_pubbliche
from limen.data.db import acquire
from limen.demo.contratto import (
    Contratto,
    Da,
    Voce,
    carica_contratto,
    chiave,
    file_cella,
    filtra,
    nome_file,
)
from limen.demo.risposte import (
    cerca_vietato,
    compatto,
    esempio_migliore,
    espandi,
    estrai,
    istante,
    parametro,
    riempi,
    scheda_ridotta,
)

log = get_logger(__name__)

ScriviTile = Callable[[Path, Sequence[str], tuple[int, int]], Awaitable[list[Path]]]

FORMATO = 1
INSIEME = 8

_REGIONI = "SELECT id FROM aoi WHERE kind = 'region' ORDER BY id"

_AGGIORNAMENTI = """
SELECT g.aoi_id, 'adesso' AS quale, lr.hazard_type::text AS hazard,
       max(lr.computed_at) AS quando
FROM latest_risk lr JOIN grid_cells g ON g.id = lr.cell_id
WHERE g.aoi_id = ANY($1::text[])
GROUP BY 1, 3
UNION ALL
SELECT g.aoi_id, 'previsione', lf.hazard_type::text, max(lf.run_at)
FROM latest_forecast lf JOIN grid_cells g ON g.id = lf.cell_id
WHERE g.aoi_id = ANY($1::text[])
GROUP BY 1, 3
UNION ALL
SELECT aoi_id, 'comuni', hazard_type::text, max(computed_at)
FROM mv_comune_risk
WHERE aoi_id = ANY($1::text[]) AND computed_at IS NOT NULL
GROUP BY 1, 3
UNION ALL
SELECT c.aoi_id, 'allerte', a.hazard_type::text, max(a.computed_at)
FROM comune_alerts a JOIN comuni c USING (istat_code)
WHERE c.aoi_id = ANY($1::text[])
GROUP BY 1, 3
UNION ALL
SELECT c.aoi_id, 'previsione_comuni', f.hazard_type::text, max(f.run_at)
FROM latest_forecast_comune f JOIN comuni c USING (istat_code)
WHERE c.aoi_id = ANY($1::text[])
GROUP BY 1, 3
"""

_PERICOLI = "SELECT hazard::text AS hazard FROM hazards WHERE enabled ORDER BY 1"

#: Senza righe manca il bollettino: le zone senza allerta hanno livello 0.
_BOLLETTINO = "SELECT EXISTS (SELECT 1 FROM v_dpc_allerte_oggi)"

#: Complete le celle da Moderato in su o non misurate, adesso o in una scadenza
#: futura.
_CELLE = """
WITH righe AS (
    SELECT g.aoi_id, lr.cell_id,
           lr.class IN ('Moderate', 'High', 'VeryHigh') OR lr.measured IS FALSE AS completa,
           lr.measured IS FALSE AS non_misurata,
           ST_X(g.centroid) AS lon, ST_Y(g.centroid) AS lat
    FROM latest_risk lr JOIN grid_cells g ON g.id = lr.cell_id
    WHERE g.aoi_id = ANY($1::text[])
    UNION ALL
    SELECT g.aoi_id, lf.cell_id,
           lf.class IN ('Moderate', 'High', 'VeryHigh') OR lf.measured IS FALSE,
           false,
           ST_X(g.centroid), ST_Y(g.centroid)
    FROM latest_forecast lf JOIN grid_cells g ON g.id = lf.cell_id
    WHERE g.aoi_id = ANY($1::text[]) AND lf.target_at > now()
)
SELECT aoi_id, cell_id, COALESCE(bool_or(completa), false) AS completa,
       COALESCE(bool_or(non_misurata), false) AS non_misurata,
       min(lon) AS lon, min(lat) AS lat
FROM righe
GROUP BY 1, 2
ORDER BY 1, 2
"""

_RIGHE_RIDOTTE = """
SELECT lr.cell_id, lr.hazard_type::text AS hazard_type, lr.computed_at, lr.horizon,
       lr.score, lr.class, lr.factors, lr.explanation, lr.pipeline_version, lr.measured
FROM latest_risk lr
WHERE lr.cell_id = ANY($1::text[])
"""

_COMUNI = """
SELECT istat_code, name, aoi_id FROM comuni
WHERE aoi_id = ANY($1::text[])
ORDER BY istat_code
"""


FOTO_SATELLITE = "/api/satellite/images"


class EsportazioneError(RuntimeError):
    """L'esportazione non può uscire così."""


class RispostaInattesaError(EsportazioneError):
    """Un endpoint non ha risposto come il contratto si aspetta."""


class RegioneSenzaValutazioniError(EsportazioneError):
    """Un pericolo attivo non è valutato in una regione chiesta."""


class FotografiaMossaError(EsportazioneError):
    """I dati sono cambiati mentre si esportava."""


class TestoVietatoError(EsportazioneError):
    """Un file contiene un testo che non si pubblica."""


@dataclass(frozen=True, slots=True)
class ContoCelle:
    totale: int
    complete: int
    non_misurate: int


@dataclass(frozen=True, slots=True)
class Manifest:
    formato: int
    generato: str
    istantanea: str
    limen: str
    commit: str | None
    aoi: list[str]
    celle: ContoCelle
    byte_totali: int
    sha256_file_json: str
    zoom_celle: list[int]
    bollettino_dpc: bool
    attribuzioni: list[str]
    #: Per pericolo, la cella misurata col punteggio più alto; senza, manca.
    esempi: dict[str, dict[str, Any]]


class _Uscita:
    """I file sotto ``data.tmp``, con peso e impronta di ciascuno."""

    def __init__(self, radice: Path) -> None:
        self.radice = radice
        self.indice: dict[str, dict[str, Any]] = {}

    def scrivi(self, percorso: str, valore: Any) -> None:
        dati = compatto(valore)
        if percorso.endswith(".gz"):
            # GitHub Pages non comprime ciò che pesa sul tetto del sito, e le
            # schede ripetono in ogni cella gli stessi testi di fonti e licenze.
            dati = gzip.compress(dati, mtime=0)
        file = self.radice / percorso
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(dati)
        self._annota(percorso, dati)

    def scrivi_byte(self, percorso: str, dati: bytes) -> None:
        file = self.radice / percorso
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(dati)
        self._annota(percorso, dati)

    def aggiungi(self, file: Path) -> None:
        percorso = file.resolve().relative_to(self.radice.resolve()).as_posix()
        self._annota(percorso, file.read_bytes())

    def _annota(self, percorso: str, dati: bytes) -> None:
        self.indice[percorso] = {"byte": len(dati), "sha256": hashlib.sha256(dati).hexdigest()}


async def _leggi(client: httpx.AsyncClient, richiesta: str, voce: Voce) -> Any | None:
    """La risposta a ``richiesta``; ``None`` per il 404 di una voce facoltativa."""
    risposta = await client.get(richiesta)
    if risposta.headers.get("X-Limen-Stale") == "true":
        raise RispostaInattesaError(f"{richiesta}: il dato servito non è di adesso (stale)")
    if risposta.status_code == 404 and voce.facoltativa:
        return None
    if not risposta.is_success:
        raise RispostaInattesaError(f"{richiesta}: HTTP {risposta.status_code}")
    return risposta.json()


class _Lettore:
    def __init__(self, contratto: Contratto) -> None:
        self.contratto = contratto

    async def sezione(
        self,
        client: httpx.AsyncClient,
        voci: Sequence[Voce],
        noti: Mapping[str, str],
        lette: dict[str, Any],
    ) -> dict[str, Any]:
        """Le risposte filtrate delle ``voci``, per richiesta.

        ``lette`` raccoglie quelle intere, da cui vengono i parametri ``Da``.
        """
        uscite: dict[str, Any] = {}
        for voce in voci:
            for modello in voce.richieste:
                valori: dict[str, Sequence[str | int]] = {k: (v,) for k, v in noti.items()}
                for nome, valore in voce.parametri.items():
                    if isinstance(valore, Da):
                        da = next(espandi(valore.da, {k: (v,) for k, v in noti.items()}))
                        valori[nome] = [
                            parametro(nome, v) for v in estrai(lette.get(da), valore.percorso)
                        ]
                    else:
                        valori[nome] = valore
                for richiesta in espandi(modello, valori):
                    intera = await _leggi(client, richiesta, voce)
                    if intera is None:
                        continue
                    lette[richiesta] = intera
                    uscite[richiesta] = filtra(intera, *self.contratto.campi(voce), dove=richiesta)
        return uscite


async def _aggiornamenti(aoi: Sequence[str]) -> dict[tuple[str, str, str], datetime]:
    async with acquire() as conn:
        righe = await conn.fetch(_AGGIORNAMENTI, list(aoi))
    return {(r["aoi_id"], r["quale"], r["hazard"]): r["quando"] for r in righe}


def _istantanea(
    aoi: Sequence[str],
    pericoli: Sequence[str],
    aggiornamenti: Mapping[tuple[str, str, str], datetime],
) -> str:
    """Il più vecchio fra gli ultimi aggiornamenti, per regione e pericolo.

    Contano anche la previsione e i comuni: una corsa ferma da giorni non deve
    sembrare di adesso. Un pericolo attivo mai valutato in una regione ferma
    tutto, perché sulla mappa sembrerebbe calma.
    """
    ultimi = [q for (a, _, _), q in aggiornamenti.items() if a in aoi]
    senza = [
        f"{regione} ({pericolo})"
        for regione in aoi
        for pericolo in pericoli
        if (regione, "adesso", pericolo) not in aggiornamenti
    ]
    if senza or not ultimi:
        raise RegioneSenzaValutazioniError(
            "nessuna valutazione per: " + (", ".join(senza) or "nessuna regione nel database")
        )
    return istante(min(ultimi))


async def _celle(
    lettore: _Lettore, client: httpx.AsyncClient, aoi: Sequence[str], uscita: _Uscita
) -> tuple[ContoCelle, dict[str, dict[str, Any]]]:
    async with acquire() as conn:
        righe = await conn.fetch(_CELLE, list(aoi))
    blocchi: dict[str, list[tuple[str, bool]]] = {}
    for r in righe:
        blocchi.setdefault(file_cella(r["cell_id"]), []).append((r["cell_id"], r["completa"]))
    centroidi = {r["cell_id"]: (r["lon"], r["lat"]) for r in righe}
    esempi: dict[str, dict[str, Any]] = {}

    voci = lettore.contratto.per_cella
    ridotte = [v for v in voci if v.ridotta]

    async def completa(cell_id: str) -> dict[str, Any]:
        noti = {"cella": quote(cell_id, safe="")}
        uscite = await lettore.sezione(client, voci, noti, {})
        return {chiave(r): p for r, p in uscite.items()}

    def ridotta(cell_id: str, per_pericolo: Mapping[str, Any]) -> dict[str, Any]:
        risposte: dict[str, Any] = {}
        for voce in ridotte:
            for modello in voce.richieste:
                pericoli = voce.parametri["hazard"]
                assert not isinstance(pericoli, Da), "la scheda ridotta ha pericoli fissi"
                for hazard in pericoli:
                    if (riga := per_pericolo.get(str(hazard))) is None:
                        continue
                    richiesta = riempi(modello, {"cella": cell_id, "hazard": hazard})
                    risposte[chiave(richiesta)] = filtra(
                        scheda_ridotta(riga), *lettore.contratto.campi(voce), dove=richiesta
                    )
        return risposte

    for percorso, celle in sorted(blocchi.items()):
        async with acquire() as conn:
            lette = await conn.fetch(_RIGHE_RIDOTTE, [c for c, piena in celle if not piena])
        per_cella: dict[str, dict[str, Any]] = {}
        for riga in lette:
            per_cella.setdefault(riga["cell_id"], {})[riga["hazard_type"]] = riga
        piene: dict[str, dict[str, Any]] = {}
        for gruppo in batched((c for c, piena in celle if piena), INSIEME):
            piene.update(zip(gruppo, await asyncio.gather(*map(completa, gruppo)), strict=True))
        blocco: dict[str, Any] = {}
        for c, piena in celle:
            risposte = piene[c] if piena else ridotta(c, per_cella.get(c, {}))
            esempio_migliore(esempi, c, centroidi[c], risposte)
            blocco[c] = {"completa": piena, "risposte": risposte}
        uscita.scrivi(percorso, blocco)
    conto = ContoCelle(
        totale=len(righe),
        complete=sum(1 for r in righe if r["completa"]),
        non_misurate=sum(1 for r in righe if r["non_misurata"]),
    )
    return conto, dict(sorted(esempi.items()))


async def _comuni(
    lettore: _Lettore, client: httpx.AsyncClient, aoi: Sequence[str], uscita: _Uscita
) -> None:
    async with acquire() as conn:
        righe = await conn.fetch(_COMUNI, list(aoi))

    async def uno(istat: str) -> Any:
        """Scrive il file del comune e ne restituisce l'attenzione."""
        voci = lettore.contratto.per_comune
        uscite = await lettore.sezione(client, voci, {"istat": istat}, {})
        uscita.scrivi(f"comuni/{istat}.json.gz", {chiave(r): p for r, p in uscite.items()})
        # `None` se niente è misurato: la SPA ordina come il server, mai su 0.
        return uscite[f"/api/comune/{istat}"]["comune"]["attention"]

    attenzioni: list[Any] = []
    for gruppo in batched((r["istat_code"] for r in righe), INSIEME):
        attenzioni.extend(await asyncio.gather(*map(uno, gruppo)))
    uscita.scrivi(
        "comuni/indice.json",
        [{**dict(r), "attention": a} for r, a in zip(righe, attenzioni, strict=True)],
    )


async def _foto_satellite(
    client: httpx.AsyncClient, risposta: dict[str, Any], scritti: _Uscita
) -> dict[str, Any]:
    """Le serie più recenti entro i limiti di ``satellite_images.yaml``, con le immagini."""
    serie = [Serie.model_validate(s) for s in risposta["sets"]]
    limite = carica_config().pubblico
    foto: dict[str, dict[str, bytes]] = {}
    # In ordine di evento, e non più del necessario: le altre non si leggono nemmeno.
    for s in serie[: 2 * limite.serie]:
        foto[s.id] = {}
        for f in s.images:
            if f.file is None:
                continue
            immagine = await client.get(f"{FOTO_SATELLITE}/{s.id}/{f.file}")
            if not immagine.is_success:
                log.warning("demo.foto_mancante", serie=s.id, file=f.file)
                del foto[s.id]
                break
            foto[s.id][f.file] = immagine.content
    pesi = {k: sum(map(len, v.values())) for k, v in foto.items()}
    scelte = {s.id for s in scegli_pubbliche([s for s in serie if s.id in foto], pesi, limite)}
    for quale in sorted(scelte):
        for nome, dati in foto[quale].items():
            scritti.scrivi_byte(f"satellite/{quale}/{nome}", dati)
    return {**risposta, "sets": [s for s in risposta["sets"] if s["id"] in scelte]}


def _attribuzioni(anno: int) -> list[str]:
    catalogo = catalogo_per(get_settings().geodati.mosaico_pai)
    copernicus = attribuzione(HazardType.FLOOD.value, anno)
    voci = [v.attribuzione for v in catalogo.voci if v.attribuzione]
    return list(dict.fromkeys([*([copernicus] if copernicus else []), *voci]))


def _controlla_testi(radice: Path, vietati: Sequence[str]) -> None:
    for file in sorted([*radice.rglob("*.json"), *radice.rglob("*.json.gz")]):
        dati = file.read_bytes()
        testo = (gzip.decompress(dati) if file.suffix == ".gz" else dati).decode()
        if trovato := cerca_vietato(testo, vietati):
            nome = file.relative_to(radice).as_posix()
            raise TestoVietatoError(f"data/{nome} contiene un testo vietato: {trovato!r}")


def _cartella_sostituibile(data: Path) -> None:
    """``data`` si rimpiazza solo se è un'esportazione precedente, o è vuota."""
    if data.exists() and not (
        data.is_dir() and ((data / "manifest.json").is_file() or not any(data.iterdir()))
    ):
        raise EsportazioneError(f"{data} esiste e non è un'esportazione: non la sostituisco")


def _comuni_indietro(aggiornamenti: Mapping[tuple[str, str, str], datetime]) -> list[str]:
    """Regioni con il riepilogo per comune di un giro prima delle celle.

    Fermo ma vecchio: confrontarlo con sé stesso non lo scopre.
    """
    return [
        f"{regione} ({pericolo})"
        for (regione, quale, pericolo), quando in sorted(aggiornamenti.items())
        if quale == "adesso"
        and (
            (comuni := aggiornamenti.get((regione, "comuni", pericolo))) is None or comuni < quando
        )
    ]


async def esporta(
    uscita: Path,
    *,
    aoi: Sequence[str] | None,
    client: httpx.AsyncClient,
    lab: httpx.AsyncClient,
    tile: ScriviTile | None,
) -> Manifest:
    """Scrive il pacchetto della demo in ``uscita/data``."""
    contratto = carica_contratto()
    finale, provvisoria = uscita / "data", uscita / "data.tmp"
    _cartella_sostituibile(finale)
    if aoi is None:
        async with acquire() as conn:
            aoi = [r["id"] for r in await conn.fetch(_REGIONI)]
    async with acquire() as conn:
        pericoli = [r["hazard"] for r in await conn.fetch(_PERICOLI)]
        bollettino = bool(await conn.fetchval(_BOLLETTINO))
    prima = await _aggiornamenti(aoi)
    istantanea = _istantanea(aoi, pericoli, prima)
    if indietro := _comuni_indietro(prima):
        raise FotografiaMossaError(f"i comuni sono più vecchi delle celle: {', '.join(indietro)}")

    async def ferma() -> None:
        # Dopo ogni parte: un ricalcolo a metà si scopre subito, non alla fine.
        if await _aggiornamenti(aoi) != prima:
            raise FotografiaMossaError(
                "le valutazioni sono cambiate durante l'esportazione: rilanciala"
            )

    shutil.rmtree(provvisoria, ignore_errors=True)
    provvisoria.mkdir(parents=True)
    try:
        scritti = _Uscita(provvisoria)
        lettore = _Lettore(contratto)
        lette: dict[str, Any] = {}
        nazionali = await lettore.sezione(client, contratto.nazionali, {}, lette)
        for regione in aoi:
            nazionali |= await lettore.sezione(client, contratto.per_aoi, {"aoi": regione}, lette)
        nazionali |= await lettore.sezione(lab, contratto.lab, {}, lette)
        if FOTO_SATELLITE in nazionali:
            nazionali[FOTO_SATELLITE] = await _foto_satellite(
                client, nazionali[FOTO_SATELLITE], scritti
            )
        for richiesta, payload in nazionali.items():
            scritti.scrivi(f"api/{nome_file(richiesta)}", payload)
        await ferma()
        await _comuni(lettore, client, aoi, scritti)
        await ferma()
        celle, esempi = await _celle(lettore, client, aoi, scritti)
        await ferma()
        if tile is not None:
            for file in await tile(provvisoria / "tiles", aoi, contratto.zoom_celle):
                scritti.aggiungi(file)
        await ferma()

        indice = compatto(dict(sorted(scritti.indice.items())))
        (provvisoria / "file.json").write_bytes(indice)
        adesso = datetime.now(UTC)
        manifest = Manifest(
            formato=FORMATO,
            generato=istante(adesso),
            istantanea=istantanea,
            limen=__version__,
            commit=commit(),
            aoi=list(aoi),
            celle=celle,
            byte_totali=sum(f["byte"] for f in scritti.indice.values()),
            sha256_file_json=hashlib.sha256(indice).hexdigest(),
            zoom_celle=list(contratto.zoom_celle),
            bollettino_dpc=bollettino,
            attribuzioni=_attribuzioni(adesso.year),
            esempi=esempi,
        )
        (provvisoria / "manifest.json").write_bytes(compatto(asdict(manifest)))
        _controlla_testi(provvisoria, contratto.vietati)
        shutil.rmtree(finale, ignore_errors=True)
        provvisoria.rename(finale)
    finally:
        shutil.rmtree(provvisoria, ignore_errors=True)
    return manifest
