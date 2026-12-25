"""Ciò che dell'esportazione è puro: richieste, parametri, JSON, controlli."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, date, datetime
from itertools import product
from typing import Any

from limen.api.schemas import CellBreakdownResponse
from limen.core.cell_explain import contributions
from limen.core.models.hazard import HazardType

_SEGNAPOSTO = re.compile(r"\{(\w+)\}")


class CacheAssente:
    """La cache dell'API, spenta: l'esportazione non scrive in ``app_cache`` e
    non pubblica un quadro calcolato prima di adesso."""

    # I nomi dei parametri sono quelli del Protocol.
    async def get_json(self, key: str) -> Any | None:  # noqa: ARG002
        return None

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:  # noqa: ARG002
        return None

    async def delete(self, key: str) -> None:  # noqa: ARG002
        return None


def espandi(richiesta: str, valori: Mapping[str, Sequence[str | int]]) -> Iterator[str]:
    """Una richiesta per ogni combinazione dei segnaposto che contiene.

    Un segnaposto senza valori non produce richieste.
    """
    nomi = list(dict.fromkeys(_SEGNAPOSTO.findall(richiesta)))
    for combinazione in product(*(valori[n] for n in nomi)):
        noti = dict(zip(nomi, combinazione, strict=True))
        yield riempi(richiesta, noti)


def riempi(richiesta: str, noti: Mapping[str, str | int]) -> str:
    return _SEGNAPOSTO.sub(lambda m: str(noti[m[1]]), richiesta)


def estrai(payload: Any, percorso: str) -> list[Any]:
    """I valori a ``percorso`` (punti, ``*`` = ogni elemento), senza doppioni."""
    nodi = [payload]
    for parte in percorso.split("."):
        figli: list[Any] = []
        for nodo in nodi:
            if parte == "*":
                if isinstance(nodo, dict):
                    figli.extend(nodo.values())
                elif isinstance(nodo, list):
                    figli.extend(nodo)
            elif isinstance(nodo, dict) and parte in nodo:
                figli.append(nodo[parte])
        nodi = figli
    return list(dict.fromkeys(n for n in nodi if n is not None))


def parametro(nome: str, valore: Any) -> str | int:
    """Il valore di una risposta nella forma in cui va nella query."""
    if nome == "fwi":
        return f"{float(valore):.2f}"
    if nome == "month":
        return date.fromisoformat(str(valore)[:10]).month
    return str(valore)


def scheda_ridotta(riga: Mapping[str, Any]) -> dict[str, Any]:
    """Una riga di ``latest_risk`` nella forma di ``/api/cell/{id}/breakdown``,
    senza ciò che l'endpoint legge cella per cella."""
    hazard = HazardType(riga["hazard_type"])
    factors = _oggetto(riga["factors"])
    explanation = _oggetto(riga["explanation"])
    misurata = riga["measured"]
    return CellBreakdownResponse(
        cell_id=str(riga["cell_id"]),
        hazard_type=hazard,
        computed_at=riga["computed_at"],
        score=float(riga["score"]),
        level=str(riga["class"]),
        horizon=str(riga["horizon"]),
        pipeline_version=str(riga["pipeline_version"]),
        factors=factors,
        explanation=explanation,
        measured=True if misurata is None else bool(misurata),
        contributions=contributions(hazard, factors, explanation),
    ).model_dump(mode="json")


def esempio_migliore(
    esempi: dict[str, dict[str, Any]],
    cell_id: str,
    centroide: tuple[float, float],
    risposte: Mapping[str, Any],
) -> None:
    """Tiene in ``esempi``, per pericolo, la cella misurata col punteggio più alto.

    Un punteggio zero non spiega una formula e non è un esempio.
    A parità vince il ``cell_id`` minore, qualunque sia l'ordine di lettura.
    ``risposte`` sono quelle esportate: l'esempio non dice niente di diverso.
    """
    for nome, scheda in risposte.items():
        prefisso, _, pericolo = nome.partition("?hazard=")
        if prefisso != "breakdown" or scheda.get("measured") is not True or not scheda["score"]:
            continue
        vecchio = esempi.get(pericolo)
        if vecchio and (-vecchio["score"], vecchio["cell_id"]) < (-scheda["score"], cell_id):
            continue
        lon, lat = centroide
        esempi[pericolo] = {
            "cell_id": cell_id,
            "lon": round(lon, 4),
            "lat": round(lat, 4),
            "score": scheda["score"],
            "level": scheda["level"],
        }


def _oggetto(valore: Any) -> dict[str, Any]:
    if valore is None:
        return {}
    return valore if isinstance(valore, dict) else dict(json.loads(valore))


def compatto(valore: Any) -> bytes:
    """JSON compatto in UTF-8, con le chiavi nell'ordine ricevuto."""
    return json.dumps(valore, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def cerca_vietato(testo: str, vietati: Sequence[str]) -> str | None:
    """Il primo testo di ``testo`` che corrisponde a uno dei ``vietati``."""
    for espressione in vietati:
        if trovato := re.search(espressione, testo):
            return trovato[0]
    return None


def istante(quando: datetime) -> str:
    """``2026-12-24T07:05:00Z``, da un istante con fuso."""
    return quando.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
