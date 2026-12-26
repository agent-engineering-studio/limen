"""WEkEO, il servizio Copernicus dei prodotti del suolo HRL (#1060).

Tre passi della Harmonized Data Access: il token, la ricerca, lo scarico. La
licenza dei dati si accetta una volta sul sito o con l'API: qui non si accetta
niente da soli, perché vale a nome di chi ha l'account.

Un file scaricato resta con il suo manifest accanto e non si riscarica. Il
manifest non porta mai l'indirizzo firmato né le credenziali.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from limen.config.settings import WekeoSettings
from limen.core.logging import get_logger
from limen.integrations._http import fetch_with_retry

log = get_logger(__name__)

IMPERVIOUSNESS = "EO:EEA:DAT:HRL:IMP"
LICENSE = "Copernicus Land Monitoring Service Data Policy (Reg. UE 1159/2013)"
#: Un campione è un riquadro o l'Europa a 100 m: oltre, la richiesta è sbagliata.
MAX_BYTES = 100_000_000
_POLL_SECONDS = 5.0
_POLLS = 60
_TIMEOUT = httpx.Timeout(30.0, read=300.0)


class WekeoError(RuntimeError):
    """WEkEO non dà quello che serve; il messaggio non contiene credenziali."""


@dataclass(frozen=True, slots=True)
class Product:
    id: str
    location: str
    size: int


def _checked(response: httpx.Response, step: str) -> Any:
    if response.status_code >= 400:
        # Il corpo di un accesso rifiutato ripete il nome utente: resta fuori.
        detail = "" if step == "accesso" else f": {response.text[:300]}"
        raise WekeoError(f"WEkEO, {step}: HTTP {response.status_code}{detail}")
    return response.json()


class Wekeo:
    def __init__(self, cfg: WekeoSettings) -> None:
        self._cfg = cfg
        self._token: str | None = None

    async def _headers(self) -> dict[str, str]:
        if self._token is None:
            if not self._cfg.username or self._cfg.password is None:
                raise WekeoError("mancano WEKEO__USERNAME e WEKEO__PASSWORD nel .env")
            r = await fetch_with_retry(
                "POST",
                f"{self._cfg.url}/identity/gettoken",
                json={
                    "username": self._cfg.username,
                    "password": self._cfg.password.get_secret_value(),
                },
            )
            self._token = str(_checked(r, "accesso")["access_token"])
        return {"Authorization": f"Bearer {self._token}"}

    async def search(self, query: Mapping[str, Any]) -> list[Product]:
        """I prodotti di ``query``; una pagina sola, perché un campione sta in una pagina."""
        r = await fetch_with_retry(
            "POST",
            f"{self._cfg.url}/hda-broker/api/v1/dataaccess/search",
            headers=await self._headers(),
            json={**query, "itemsPerPage": 100, "startIndex": 0},
        )
        found = _checked(r, "ricerca")
        products = [
            Product(
                str(f["id"]), str(f["properties"]["location"]), int(f["properties"]["size"] or 0)
            )
            for f in found["features"]
        ]
        if found["properties"]["totalResults"] > len(products):
            raise WekeoError("la ricerca ha più di una pagina: restringi la richiesta")
        return products

    async def _content(self, product: Product) -> bytes:
        headers = await self._headers()
        base = f"{self._cfg.url}/hda-broker/api/v1/dataaccess/download"
        order = await fetch_with_retry(
            "POST",
            base,
            headers=headers,
            json={
                "dataset_id": IMPERVIOUSNESS,
                "product_id": product.id,
                "location": product.location,
                "cacheable": True,
            },
        )
        download_id = str(_checked(order, "ordine")["download_id"])
        for _ in range(_POLLS):
            r = await fetch_with_retry(
                "GET",
                f"{base}/{download_id}",
                headers=headers,
                timeout=_TIMEOUT,
                follow_redirects=True,
            )
            # 202: WEkEO sta ancora preparando il file.
            if r.status_code != 202:
                break
            await asyncio.sleep(_POLL_SECONDS)
        if r.status_code != 200:
            raise WekeoError(f"WEkEO, scarico di {product.id}: HTTP {r.status_code}")
        return r.content

    async def fetch(self, product: Product, folder: Path) -> dict[str, Any]:
        """``product`` in ``folder/<id>/``, con il manifest. Già presente e intatto: niente rete."""
        target = folder / Path(product.id).name
        manifest_path = target / "manifest.json"
        kept = _intact(target, manifest_path)
        if kept is not None:
            log.info("wekeo.fetch.skip", product=product.id, reason="già presente")
            return kept
        if product.size > MAX_BYTES:
            raise WekeoError(f"{product.id} pesa {product.size} byte, oltre il tetto {MAX_BYTES}")
        content = await self._content(product)
        if len(content) != product.size:
            raise WekeoError(f"{product.id}: {len(content)} byte invece di {product.size}")
        rasters = _rasters(content, product.id)
        target.mkdir(parents=True, exist_ok=True)
        files = {}
        for name, data in rasters.items():
            part = target / f"{name}.part"
            part.write_bytes(data)
            part.replace(target / name)
            files[name] = hashlib.sha256(data).hexdigest()
        manifest = {
            "dataset": IMPERVIOUSNESS,
            "product_id": product.id,
            "license": LICENSE,
            "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "declared_bytes": product.size,
            "archive_bytes": len(content),
            "archive_sha256": hashlib.sha256(content).hexdigest(),
            "files": files,
        }
        # Il manifest per ultimo: senza, i file non contano come scaricati.
        part = manifest_path.with_suffix(".part")
        part.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        part.replace(manifest_path)
        log.info("wekeo.fetch.done", product=product.id, bytes=len(content), files=list(files))
        return manifest


def _intact(target: Path, manifest_path: Path) -> dict[str, Any] | None:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for name, digest in manifest["files"].items():
            if hashlib.sha256((target / name).read_bytes()).hexdigest() != digest:
                return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return manifest if manifest["files"] else None


def _rasters(content: bytes, product_id: str) -> dict[str, bytes]:
    """I GeoTIFF e i metadati dell'archivio, per nome e senza cartelle."""
    if content[:4] in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+"):
        return {f"{Path(product_id).name}.tif": content}
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            members = [i for i in z.infolist() if i.filename.lower().endswith((".tif", ".xml"))]
            if sum(i.file_size for i in members) > 20 * MAX_BYTES:
                raise WekeoError(f"{product_id}: l'archivio aperto è troppo grande")
            out = {Path(i.filename).name: z.read(i) for i in members}
    except zipfile.BadZipFile as exc:
        raise WekeoError(f"{product_id}: la risposta non è un archivio né un GeoTIFF") from exc
    if len(out) != len(members) or not any(n.lower().endswith(".tif") for n in out):
        raise WekeoError(f"{product_id}: l'archivio non contiene un GeoTIFF riconoscibile")
    return out


__all__ = ["IMPERVIOUSNESS", "LICENSE", "Product", "Wekeo", "WekeoError"]
