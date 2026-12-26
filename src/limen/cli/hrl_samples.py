"""``limen hrl-samples`` — i campioni HRL di Milano, Bologna e Daunia (#1060).

Scarica da WEkEO, uno alla volta, densità 2021 e 2024, variazione 2021-2024 con
il suo strato di supporto, affidabilità 2024 e la densità 2018 a 100 m. I file
vanno in ``$DATA_ROOT/research/hrl``: il raster che usa la mappa e il database
non si toccano. Rilanciarlo non riscarica ciò che c'è.
"""

from __future__ import annotations

from typing import Any

from limen.config.percorsi import radice_dati
from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations.wekeo import IMPERVIOUSNESS, Wekeo, WekeoError

log = get_logger(__name__)

# (ovest, sud, est, nord): il riquadro sceglie la tessera europea da 100 km.
ZONES = {
    "milano": (9.0, 45.3, 9.4, 45.6),
    "bologna": (11.2, 44.4, 11.5, 44.6),
    "daunia": (15.0, 41.2, 15.4, 41.6),
}
DENSITY = "Imperviousness Density"
TILED = (
    (DENSITY, "100m", "2021"),
    (DENSITY, "100m", "2024"),
    (DENSITY, "10m", "2024"),
    ("Imperviousness Change", "100m", "2021-2024"),
    ("Imperviousness Change Support layer", "100m", "2021-2024"),
    ("Confidence layer for Imperviousness Density", "10m", "2024"),
)


def queries() -> list[tuple[str, dict[str, Any]]]:
    # Il 2018 non ha un riquadro nel catalogo: con il bbox la ricerca è vuota.
    out: list[tuple[str, dict[str, Any]]] = [("europa", _query(DENSITY, "100m", "2018"))]
    for zone, bbox in ZONES.items():
        out += [(zone, _query(*p) | {"bbox": list(bbox)}) for p in TILED]
    return out


def matches(product_id: str, query: dict[str, Any]) -> bool:
    """L'id dice l'anno e la risoluzione chiesti."""
    return query["year"] in product_id and query["resolution"] in product_id


def _query(product: str, resolution: str, year: str) -> dict[str, Any]:
    return {
        "dataset_id": IMPERVIOUSNESS,
        "productType": product,
        "resolution": resolution,
        "year": year,
    }


async def run(client: Wekeo | None = None) -> int:
    wekeo = client or Wekeo(get_settings().wekeo)
    folder = radice_dati() / "research" / "hrl"
    try:
        await wekeo.login()
    except WekeoError as exc:
        log.error("hrl_samples.login_failed", error=str(exc))
        return 1
    missing = 0
    for zone, query in queries():
        what = {k: query[k] for k in ("productType", "resolution", "year")}
        try:
            products = await wekeo.search(query)
            other = [p.id for p in products if not matches(p.id, query)]
            if other:
                raise WekeoError(f"prodotti di un altro anno o risoluzione: {other[:3]}")
            for product in products:
                await wekeo.fetch(product, folder)
        except WekeoError as exc:
            log.error("hrl_samples.failed", zone=zone, **what, error=str(exc)[:400])
            missing += 1
            continue
        if not products:
            # Mai un altro anno al posto di quello chiesto.
            log.error("hrl_samples.not_offered", zone=zone, **what)
            missing += 1
    log.info("hrl_samples.done", folder=str(folder), missing=missing)
    return 1 if missing else 0


__all__ = ["TILED", "ZONES", "matches", "queries", "run"]
