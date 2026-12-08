"""Il payload dell'allerta pubblica per comune (#884), costruito senza LLM.

Dalle righe di ``comune_alerts`` (valore, soglia, stato) al messaggio: i numeri
sono quelli della riga, il testo è una frase fissa. Una riga con stato ``None``
è «non misurato» e non arriva mai qui: chi chiama filtra su ``alert is True``.
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlencode

from limen.config.settings import AlertSettings
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.data.repos.comune_alerts_repo import ComuneAlertRow
from limen.notifications.base import (
    _HAZARD_LABEL_IT,
    AlertPayload,
    ComuneSummary,
)

_TOP_COMUNI = 5

# Su che cosa poggia la previsione, per pericolo: l'incendio non è la pioggia.
_FORECAST_BASIS = {
    HazardType.LANDSLIDE: "pioggia prevista Open-Meteo",
    HazardType.FLOOD: "pioggia e portate previste (Open-Meteo, GloFAS)",
    HazardType.WILDFIRE: "temperatura, umidità e vento previsti Open-Meteo",
}


def level_of(value: float, hazard: HazardType) -> RiskLevel:
    """La classe del valore, con i tagli del pericolo (YAML)."""
    c = load_hazard_thresholds(hazard).classes
    if value < c.low.lo:
        return RiskLevel.None_
    if value < c.moderate.lo:
        return RiskLevel.Low
    if value < c.high.lo:
        return RiskLevel.Moderate
    if value < c.very_high.lo:
        return RiskLevel.High
    return RiskLevel.VeryHigh


def _cut(r: ComuneAlertRow) -> float:
    if r.cutoff is None:
        raise ValueError(f"comune {r.istat_code} in allerta senza soglia")
    return r.cutoff


def _where(ordered: list[ComuneAlertRow]) -> str:
    dove = "; ".join(
        f"{r.name}: valore {r.value:.2f} (soglia {_cut(r):.2f})" for r in ordered[:_TOP_COMUNI]
    )
    resto = len(ordered) - _TOP_COMUNI
    return f"{dove}; e altri {resto} comuni" if resto > 0 else dove


def summary_it(hazard: HazardType, aoi_id: str, rows: list[ComuneAlertRow]) -> str:
    """Frase deterministica: i comuni oltre soglia, con valore e soglia della riga."""
    ordered = sorted(rows, key=lambda r: (-(r.value or 0.0), r.name))
    n = len(ordered)
    dove = _where(ordered)
    return (
        f"Limen — allerta rischio {_HAZARD_LABEL_IT.get(hazard, hazard.value)} "
        f"per AOI {aoi_id}: {n} {'comune' if n == 1 else 'comuni'} oltre la soglia "
        f"d'allerta. {dove}."
    )


def forecast_summary_it(
    hazard: HazardType,
    aoi_id: str,
    horizon_h: int,
    valid_at: datetime,
    rows: list[ComuneAlertRow],
) -> str:
    """Come `summary_it`, ma etichettata come previsione e col suo orizzonte."""
    ordered = sorted(rows, key=lambda r: (-(r.value or 0.0), r.name))
    n = len(ordered)
    dove = _where(ordered)
    return (
        f"PREVISIONE Limen rischio {_HAZARD_LABEL_IT.get(hazard, hazard.value)} a +{horizon_h} ore "
        f"(valida al {valid_at:%d/%m %H:%M} UTC) per AOI {aoi_id}: {n} "
        f"{'comune' if n == 1 else 'comuni'} oltre la soglia d'allerta. {dove}. "
        f"Stima basata su {_FORECAST_BASIS.get(hazard, 'previsioni meteo')}; il quadro "
        f"operativo resta quello del monitoraggio orario."
    )


def build_comune_payload(
    *,
    hazard: HazardType,
    aoi_id: str,
    rows: list[ComuneAlertRow],
    settings: AlertSettings,
    dispatched_at: datetime,
    pipeline_version: str,
) -> AlertPayload:
    """L'`AlertPayload` per comune: nessuna cella, un riassunto per comune."""
    ordered = sorted(rows, key=lambda r: (-(r.value or 0.0), r.name))
    summaries = [
        ComuneSummary(
            istat_code=r.istat_code,
            comune=r.name,
            hazard_type=hazard,
            max_level=level_of(r.value or 0.0, hazard),
            max_score=min(max(r.value or 0.0, 0.0), 1.0),
            cells_count=0,
        )
        for r in ordered
    ]
    top = summaries[0]
    map_url = settings.map_base_url.rstrip("/")
    if aoi_id:
        map_url = f"{map_url}/?{urlencode({'aoi': aoi_id})}"
    return AlertPayload(
        aoi_id=aoi_id,
        hazard_type=hazard,
        max_level=top.max_level,
        max_score=top.max_score,
        cells=[],
        aggregates=summaries,
        summary_it=summary_it(hazard, aoi_id, ordered),
        map_url=map_url,
        pipeline_version=pipeline_version,
        dispatched_at=dispatched_at,
    )


__all__ = ["build_comune_payload", "forecast_summary_it", "level_of", "summary_it"]
