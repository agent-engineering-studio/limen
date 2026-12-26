"""I casi veri accanto alle previsioni: evento, Limen, bollettino, che cosa manca (#1058).

Legge solo il database: il registro delle verifiche, ``comune_alerts`` e l'archivio
dei bollettini. Ciò che manca si dice per nome in ``mancano``: un caso senza
previsione o senza bollettino non è mai «nessuno avvisava».
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from limen.core.confronto_bollettino import PrevisioneComune, confronta, giorno_italiano
from limen.core.models.hazard import HazardType
from limen.data.repos import comune_alerts_repo, dpc_archivio_repo, verifiche_eventi_repo

ATTRIBUZIONE = "Bollettino: CC BY 4.0, Dipartimento della Protezione Civile."


def mancano(confronto: dict[str, Any]) -> list[str]:
    """Puro: i dati che mancano a un confronto, in parole."""
    out = [
        f"previsione di Limen per {c['nome']}: {c['stato']}"
        if c["stato"] != "valida"
        else f"previsione di Limen per {c['nome']}: non misurata"
        for c in confronto["limen"]["comuni"]
        if c["avviso"] is None
    ]
    if not confronto["limen"]["comuni"]:
        out.append("i comuni dell'evento")
    dpc = confronto["bollettino"]
    if dpc["stato"] == "non disponibile":
        out.append("il bollettino del giorno prima, in archivio")
    out += [
        f"la zona di allerta del comune {z['istat']}"
        for z in dpc.get("zone", [])
        if z["avviso"] is None
    ]
    return out


async def caso(hazard: HazardType, quando: datetime, comuni: Sequence[str]) -> dict[str, Any]:
    """Che cosa dicevano Limen e il bollettino il giorno prima, per questi comuni."""
    giorno = giorno_italiano(quando)
    previsioni = await comune_alerts_repo.previsione_del_giorno_prima(
        hazard, giorno, sorted(set(comuni))
    )
    # Un codice che Limen non conosce non ha previsione: resta nel conto come
    # assente, o gli altri comuni darebbero un «nessuno avvisava» che non si sa.
    noti = {p.istat for p in previsioni}
    ignoti = [
        PrevisioneComune(
            istat=c,
            nome=f"{c} (codice sconosciuto)",
            lon=None,
            lat=None,
            valore=None,
            soglia=None,
            avviso=None,
            calcolata=None,
        )
        for c in sorted(set(comuni) - noti)
    ]
    bollettino = (
        None
        if hazard is HazardType.WILDFIRE
        else await dpc_archivio_repo.del_giorno(giorno - timedelta(days=1))
    )
    esito = confronta(hazard, quando, [*previsioni, *ignoti], bollettino)
    return {
        **esito,
        "mancano": mancano(esito),
        "attribuzione": ATTRIBUZIONE,
    }


async def elenco(hazard: HazardType | None, dal: date, limite: int) -> dict[str, Any]:
    """Gli eventi verificati da ``dal`` in poi, i più recenti prima, ognuno col suo confronto."""
    da = datetime.combine(dal, datetime.min.time(), tzinfo=UTC)
    righe = [
        r
        for r in await verifiche_eventi_repo.elenca_corrette(dal=da)
        if hazard is None or r.hazard is hazard
    ]
    righe.sort(key=lambda r: r.evento_at, reverse=True)
    return {
        "dal": dal.isoformat(),
        "eventi": len(righe),
        "mostrati": min(len(righe), limite),
        "nota": "Nessun evento nel registro non vuol dire che non sia successo niente.",
        "casi": [
            {
                "slug": r.slug,
                "luogo": r.luogo,
                "esito": r.esito,
                "precisione_ora": r.precisione_ora,
                "anticipo_ore": r.anticipo_sopra_fondo_ore,
                "classe_prevista_max": r.classe_prevista_max,
                **await caso(r.hazard, r.evento_at, r.comuni),
            }
            for r in righe[:limite]
        ],
    }
