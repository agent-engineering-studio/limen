"""Sincronizzazione del bollettino DPC: idempotente sul nome del file.

Lo stesso bollettino letto due volte non riscrive niente
(`dataset_versions`); un «Aggiornamento» dello stesso giorno ha un nome
nuovo e sostituisce le righe del suo giorno.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from dpc_radar.bulletins import issued

from limen.core.logging import get_logger
from limen.data.repos import dataset_versions_repo, dpc_allerte_repo, dpc_archivio_repo
from limen.integrations.dpc.bollettini import nomi, scarica, ultimo_nome

log = get_logger(__name__)

SOURCE = "dpc"
DATASET = "bollettino-criticita"


async def run_sync_bollettini() -> dict[str, Any]:
    nome = await ultimo_nome()
    if nome is None:
        return {"skipped": True, "reason": "non raggiungibile"}
    if await dataset_versions_repo.find(SOURCE, DATASET, nome) is not None:
        return {"skipped": True, "reason": "già importato", "bollettino": nome}
    await dpc_archivio_repo.segna_usciti(_emessi([nome]))
    bollettino = await scarica(nome)
    if bollettino is None or not bollettino.zones:
        return {"skipped": True, "reason": "vuoto o illeggibile", "bollettino": nome}
    await dpc_archivio_repo.scrivi(bollettino)
    zone = await dpc_allerte_repo.scrivi(bollettino)
    await dataset_versions_repo.record(
        source=SOURCE,
        dataset=DATASET,
        version=nome,
        valid_from=bollettino.issued,
        metadata={"zone": zone, "allerte": sum(z.level > 0 for z in bollettino.zones)},
    )
    log.info(
        "dpc.bollettino.imported",
        bollettino=bollettino.name,
        zone=zone,
        allerte=sum(z.level > 0 for z in bollettino.zones),
    )
    return {"skipped": False, "bollettino": bollettino.name, "zone": zone}


#: Quanti bollettini si scaricano insieme: due file ciascuno, da un sito gratuito.
_INSIEME = 4


async def run_sync_archivio(dal: date, al: date) -> dict[str, Any]:
    """Porta in archivio ogni bollettino emesso fra ``dal`` e ``al``, compresi.

    Idempotente: quelli già presenti non si riscaricano. Un bollettino che non si
    legge finisce in ``non_letti`` e si ritenta alla corsa dopo.
    """
    elenco = await nomi()
    if not elenco:
        return {"error": "l'elenco dei bollettini non si legge", "importati": 0}
    chiesti = [n for n in elenco if f"{dal:%Y%m%d}" <= n[:8] <= f"{al:%Y%m%d}"]
    await dpc_archivio_repo.segna_usciti(_emessi(chiesti))
    gia = await dpc_archivio_repo.presenti([_chiave(n) for n in chiesti])
    non_letti: list[str] = []
    importati = 0
    for lotto in _lotti([n for n in chiesti if _chiave(n) not in gia]):
        for nome, b in zip(lotto, await asyncio.gather(*map(scarica, lotto)), strict=True):
            if b is None or not b.zones:
                non_letti.append(nome)
            elif await dpc_archivio_repo.scrivi(b):
                importati += 1
    esito = {
        "dal": dal.isoformat(),
        "al": al.isoformat(),
        "importati": importati,
        "gia_presenti": len(gia),
        "non_letti": non_letti,
    }
    log.info("dpc.archivio.importato", **esito)
    return esito


def _chiave(file: str) -> str:
    """L'elenco dà i nomi dei file, il bollettino letto il nome senza suffisso."""
    return file.removesuffix("_today.json")


def _emessi(file: Sequence[str]) -> dict[str, datetime]:
    return {_chiave(f): quando for f in file if (quando := issued(f)) is not None}


def _lotti(nomi: Sequence[str]) -> list[Sequence[str]]:
    return [nomi[i : i + _INSIEME] for i in range(0, len(nomi), _INSIEME)]
