"""Il client del servizio satellitare (`satellite/`, #1052): locale, spento di base.

Spento o rotto non è un errore di Limen: chi chiama riceve :class:`ServizioSpentoError` e
risponde «non eseguita».
"""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import ValidationError

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.core.satellite_analysis import Analisi, Esito, Motivo, non_eseguita
from limen.integrations._http import fetch_with_retry

log = get_logger(__name__)


class ServizioSpentoError(RuntimeError):
    """Il servizio non risponde."""


class RifiutataError(ValueError):
    """Il servizio risponde e dice di no: area troppo grande, un'altra analisi in corso."""

    def __init__(self, motivo: str, stato: int | None = None) -> None:
        super().__init__(motivo)
        self.stato = stato


async def _chiama(metodo: str, percorso: str, **kwargs: Any) -> dict[str, Any]:
    cfg = get_settings().satellite
    url = f"{cfg.url.rstrip('/')}{percorso}"
    try:
        # Un tentativo: un avvio ripetuto sarebbe rifiutato come «già in corso».
        risposta = await fetch_with_retry(
            metodo, url, max_attempts=1, timeout=cfg.timeout_seconds, **kwargs
        )
        # `fetch_with_retry` restituisce i 4xx, non li solleva.
        risposta.raise_for_status()
        corpo = risposta.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (404, 409, 422):
            raise RifiutataError(_motivo(exc.response), exc.response.status_code) from exc
        log.warning("integration.degraded", source="satellite", status=exc.response.status_code)
        raise ServizioSpentoError(_motivo(exc.response)) from exc
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("integration.degraded", source="satellite", error=type(exc).__name__)
        raise ServizioSpentoError("il servizio satellitare non risponde") from exc
    if not isinstance(corpo, dict):
        raise ServizioSpentoError("il servizio satellitare ha dato una risposta inattesa")
    return corpo


def _motivo(risposta: httpx.Response) -> str:
    try:
        dettaglio = risposta.json()["detail"]
    except (ValueError, KeyError, TypeError):
        dettaglio = None
    return dettaglio[:200] if isinstance(dettaglio, str) else f"HTTP {risposta.status_code}"


def _domanda(a: Analisi, unita: float) -> dict[str, Any]:
    return {
        "id": a.id,
        "hazard": a.hazard.value,
        "event_at": a.event_at.isoformat(),
        "bounds": list(a.bounds),
        "max_units": unita,
    }


async def costo(a: Analisi) -> float:
    """Le unità Copernicus nel caso peggiore; rifiuta un'area troppo grande."""
    corpo = await _chiama("POST", "/cost", json=_domanda(a, 1.0))
    try:
        unita = float(corpo["units"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ServizioSpentoError("il servizio satellitare non dice il costo") from exc
    if not 0 < unita < float("inf"):
        raise ServizioSpentoError("il servizio satellitare non dice il costo")
    return unita


async def avvia(a: Analisi, unita: float) -> None:
    await _chiama("POST", "/analyses", json=_domanda(a, unita))


async def impedimento(a: Analisi) -> Motivo | None:
    """Che cosa manca per partire; un'altra analisi in corso è un rifiuto."""
    stato = await _chiama("GET", "/health")
    if in_corso := stato.get("running"):
        raise RifiutataError(f"un'altra analisi è in corso: {in_corso}")
    if stato.get("credentials") is not True:
        return "no_credentials"
    pesi = stato.get("weights")
    return None if isinstance(pesi, dict) and pesi.get(a.hazard.value) is True else "weights"


async def esito(analisi: str) -> Esito | None:
    """``None`` finché gira; un'analisi che il servizio non conosce più è interrotta."""
    try:
        corpo = await _chiama("GET", f"/analyses/{analisi}")
    except RifiutataError as exc:
        if exc.stato != 404:
            raise ServizioSpentoError(str(exc)) from exc
        return non_eseguita("interrupted")
    if corpo.get("running"):
        return None
    try:
        return Esito.model_validate(corpo.get("result"))
    except ValidationError as exc:
        log.warning("satellite_analysis.esito_illeggibile", analisi=analisi, error=str(exc))
        return non_eseguita("failed")
