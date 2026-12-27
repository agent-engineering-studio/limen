"""Le processing unit del Copernicus Data Space: un registro e un tetto soli.

Le spendono le coppie Sentinel-1 per l'ML (``limen ems-sentinel1``), le foto
prima/dopo (``limen satellite-images``) e le analisi del servizio satellitare
(``tool_satellite_start``), che si prenotano intere. La spesa si scrive in
``dataset_versions`` **prima** della richiesta: un giro interrotto conta
qualcosa di troppo, mai di meno.
"""

from __future__ import annotations

from datetime import UTC, datetime

from limen.config.settings import get_settings
from limen.data.repos import dataset_versions_repo

SOURCE = "copernicus-cdse"
COPPIE = "sentinel1_pairs"
FOTO = "satellite_images"
ANALISI = "satellite_analysis"


class OltreTettoError(RuntimeError):
    """La richiesta supererebbe il tetto mensile."""


def inizio_mese(adesso: datetime) -> datetime:
    return adesso.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def speso(adesso: datetime) -> float:
    """Le unità già prenotate nel mese, da tutti."""
    dal = inizio_mese(adesso)
    return sum(
        [
            await dataset_versions_repo.sum_metadata_since(SOURCE, d, "pu", dal)
            for d in (COPPIE, FOTO, ANALISI)
        ]
    )


async def controlla(pu: float, adesso: datetime) -> None:
    """Ferma prima di spendere, se ``pu`` in più passerebbero il tetto."""
    tetto = get_settings().copernicus.cdse_pu_mensili
    gia = await speso(adesso)
    if gia + pu > tetto:
        raise OltreTettoError(
            f"servono fino a {pu:.0f} unità Copernicus, ne restano {max(tetto - gia, 0):.0f} "
            f"delle {tetto:.0f} del mese"
        )


async def prenota(pu: float, cosa: str, adesso: datetime, dataset: str = FOTO) -> None:
    """Controlla il tetto e registra la spesa di una richiesta che sta per partire."""
    await controlla(pu, adesso)
    await dataset_versions_repo.record(
        source=SOURCE,
        dataset=dataset,
        version=f"{adesso.astimezone(UTC):%Y-%m-%dT%H:%M:%S.%f}:{cosa}",
        metadata={"pu": round(pu, 3)},
    )
