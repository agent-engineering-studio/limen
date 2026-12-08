"""Lo sfidante frane con parametri per regione (#828, Limen 90).

Registrato come ``(landslide, regional)`` in :mod:`limen.core.scoring.registry`.
Non è mai il champion: il resolver lo rifiuta come ``SCORING__ENGINE`` e lo
costruisce solo come sfidante (``SCORING__CHALLENGER=regional`` in shadow) o
per un backtest (``LIMEN_BACKTEST_ENGINE=regional``), le cui serie legge
``limen benchmark``.

Che cosa fa, cella per cella:

1. risolve la regione della cella dall'AOI del bundle (``it-<regione>``);
2. se ``config/hazards/regional/landslide.yaml`` ha una voce per quella
   regione, fonde i suoi ``overrides`` sullo YAML base e punteggia con il
   motore V1 costruito su quel risultato; altrimenti punteggia con il V1 sulle
   soglie base — lo **stesso** oggetto, quindi lo stesso ``RiskScore``;
3. se ``reliability.damping`` > 0, smorza l'adattamento con l'affidabilità del
   dato della cella (:mod:`limen.core.scoring.reliability`): il punteggio è
   ``v1 + (1 - d·(1 - r)) · (regionale - v1)``. Con r ignota o «non misurato»
   vale 0: dove non si sa, lo sfidante torna al V1 invece di fidarsi di un
   adattamento che il dato non sostiene. Uno zero da dato mancante resta
   quello del V1, con il suo ``measured()`` falso.

La regione di una cella è nel ``model_version`` del suo punteggio
(``…+regional:<aoi>``): è il motivo dell'instradamento, e finisce nelle righe
di ``model_runs`` dello shadow senza toccare lo schema.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from limen_core import calibration
from pydantic import BaseModel, ConfigDict, Field, field_validator

from limen.core.models.risk import CellFeatureBundle, ComponentBreakdown, RiskScore
from limen.core.scoring.base import ScoringEngine, classify_score
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional_thresholds import RegionalThresholds
from limen.core.scoring.reliability import cell_reliability, reliability_weight

#: Il file, relativo alla cartella delle tarature (`limen.config/hazards`).
REGIONAL_CONFIG_FILE = "regional/landslide.yaml"

#: I blocchi di `landslide.yaml` che una regione può sovrascrivere: la fisica
#: (pesi, termini statici, innesco). Classi, allerte, calibrazione e
#: assegnazione delle macroregioni restano comuni: cambiarle per regione
#: cambierebbe la scala del confronto, non il modello.
OVERRIDABLE_BLOCKS: frozenset[str] = frozenset(
    {
        "weights",
        "static",
        "meteo",
        "caine",
        "api",
        "soil",
        "rain_floor",
        "flood_forecast",
        "snow",
        "cumulata",
        "cancello_innesco",
        "seismic",
        "post_fire",
    }
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Provenance(_Strict):
    """Da dove vengono i valori di una regione. Obbligatoria."""

    fitted_on: str = Field(..., min_length=1)
    period: str = Field(..., min_length=1)
    data: str = Field(..., min_length=1)
    reference: str | None = None


class RegionOverride(_Strict):
    provenance: Provenance
    overrides: dict[str, Any] = Field(default_factory=dict)

    @field_validator("overrides")
    @classmethod
    def _solo_blocchi_fisici(cls, value: dict[str, Any]) -> dict[str, Any]:
        vietati = set(value) - OVERRIDABLE_BLOCKS
        if vietati:
            raise ValueError(
                f"blocchi non sovrascrivibili per regione: {sorted(vietati)}; "
                f"ammessi: {sorted(OVERRIDABLE_BLOCKS)}"
            )
        return value


class ReliabilityDamping(_Strict):
    damping: float = Field(default=0.0, ge=0.0, le=1.0)


class RegionalConfig(_Strict):
    version: int = Field(..., ge=1)
    reliability: ReliabilityDamping = Field(default_factory=ReliabilityDamping)
    regions: dict[str, RegionOverride] = Field(default_factory=dict)


def regional_config_path() -> Path:
    return calibration.hazard_file(REGIONAL_CONFIG_FILE)


def load_regional_config(path: Path | str | None = None) -> RegionalConfig:
    testo = Path(path or regional_config_path()).read_text(encoding="utf-8")
    return RegionalConfig.model_validate(yaml.safe_load(testo) or {})


def _deep_merge(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for chiave, valore in over.items():
        prima = out.get(chiave)
        if isinstance(valore, Mapping) and isinstance(prima, Mapping):
            out[chiave] = _deep_merge(prima, valore)
        else:
            out[chiave] = valore
    return out


def apply_overrides(base: RegionalThresholds, overrides: Mapping[str, Any]) -> RegionalThresholds:
    """Le soglie base con ``overrides`` fusi sopra, rivalidate con lo stesso schema.

    Senza override restituisce ``base`` stesso: niente copia, niente
    occasione di divergere.
    """
    if not overrides:
        return base
    return RegionalThresholds.model_validate(_deep_merge(base.model_dump(), overrides))


class RegionalLandslideEngine(ScoringEngine[ComponentBreakdown]):
    """Il V1 con parametri per regione, smorzati dall'affidabilità del dato."""

    model_uri = "scoring://regional"

    def __init__(self, base: RegionalThresholds, config: RegionalConfig) -> None:
        self._t = base
        self._v1 = MultiFactorScoringEngine(base)
        self._damping = config.reliability.damping
        self._per_region: dict[str, MultiFactorScoringEngine] = {
            aoi: MultiFactorScoringEngine(apply_overrides(base, voce.overrides))
            for aoi, voce in config.regions.items()
            if voce.overrides
        }
        self.model_version = f"{base.model_version}+regional-v{config.version}"

    def route(self, aoi_id: str) -> str | None:
        """La regione i cui parametri valgono per ``aoi_id``; ``None`` = base."""
        return aoi_id if aoi_id in self._per_region else None

    def score(self, bundle: CellFeatureBundle) -> RiskScore[ComponentBreakdown]:
        regione = self.route(bundle.aoi_id)
        if regione is None:
            return self._v1.score(bundle)
        regionale = self._per_region[regione].score(bundle)
        etichetta = f"{regionale.model_version}+regional:{regione}"
        if self._damping == 0.0:
            return regionale.model_copy(update={"model_version": etichetta})
        v1 = self._v1.score(bundle)
        r = reliability_weight(cell_reliability(regionale.breakdown))
        peso = 1.0 - self._damping * (1.0 - r)
        punteggio = min(1.0, max(0.0, v1.score + peso * (regionale.score - v1.score)))
        return regionale.model_copy(
            update={
                "score": punteggio,
                "level": classify_score(punteggio, self._t.classes),
                "model_version": etichetta,
            }
        )


__all__ = [
    "OVERRIDABLE_BLOCKS",
    "REGIONAL_CONFIG_FILE",
    "Provenance",
    "RegionOverride",
    "RegionalConfig",
    "RegionalLandslideEngine",
    "ReliabilityDamping",
    "apply_overrides",
    "load_regional_config",
    "regional_config_path",
]
