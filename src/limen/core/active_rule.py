"""La regola d'allerta in vigore per un pericolo (#884).

La versione attiva di ``lab_parameter_versions`` (tipo ``alert_rule``)
sovrapposta alla regola di base dello YAML. Qualunque cosa vada storta, il
database giù, una versione che non si legge, parametri fuori schema, si torna
alla regola di base: l'allerta pubblica non dipende dal laboratorio.
"""

from __future__ import annotations

from limen.core import parameter_promotion as pp
from limen.core.comune_alerts import AlertRuleParams, base_rule
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.repos import lab_parameters_repo

log = get_logger(__name__)

KIND = "alert_rule"


async def active_rule(hazard: HazardType) -> tuple[AlertRuleParams, int | None]:
    """La regola in vigore e l'id della versione che la porta (``None`` = base)."""
    base = base_rule(hazard)
    try:
        version = await lab_parameters_repo.active(hazard.value, KIND)
        if version is None:
            # Debug e non warning, apposta: senza versione attiva la regola di
            # base è lo stato normale, non un degrado.
            log.debug("lab_params.no_active_version", hazard=hazard.value)
            return base, None
        # I limiti tipizzati di `parameter_promotion.yaml` valgono anche qui:
        # una versione attiva fuori limite (scritta a mano, o con limiti
        # stretti dopo) non arriva all'allerta pubblica. Fra questi, solo
        # `aggregation: day` finché il valore aggregato non è salvato e
        # servito (R35): con un'altra il testo contraddirebbe i suoi numeri.
        if violations := pp.check_limits(KIND, version.params, pp.policy(), hazard=hazard):
            raise ValueError("; ".join(violations))
        # Il cutoff può mancare nella versione: allora vale quello di base.
        params = AlertRuleParams.model_validate({**base.model_dump(), **version.params})
    except Exception as exc:
        log.warning(
            "lab_params.fallback",
            hazard=hazard.value,
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return base, None
    return params, version.id
