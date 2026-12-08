"""L'anteprima della suscettibilità senza IFFI per una cella (#815): sola lettura.

Legge il modello che ``limen susceptibility-validate`` con
``LIMEN_SUSCEPTIBILITY_SAVE=1`` ha stimato su una regione (rapporti di
frequenza, fasce, distribuzioni) e lo applica agli strati della cella. La
scheda lo mostra accanto alla S di produzione come **sperimentale, non usata
nel punteggio**: niente di qui è letto dal motore.

Il punteggio a rapporto di frequenza non ha una scala assoluta (è una somma
di logaritmi), quindi si legge come percentile fra le celle della regione;
S, che una scala ce l'ha, porta il valore e il suo percentile nella stessa
regione, per confrontare due posizioni e non due numeri.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from limen_core.susceptibility import FrequencyRatio

from limen.core.susceptibility_validation import CellFactors, factor_readers

#: Dove il modello di una regione sta nell'archivio oggetti.
KEY_PREFIX = "susceptibility/experimental/"


def model_key(aoi_id: str) -> str:
    return f"{KEY_PREFIX}{aoi_id}.json"


def percentile(quantiles: Sequence[float], value: float) -> float | None:
    """La quota (0-100) dei quantili della regione sotto o pari a ``value``."""
    if not quantiles or not math.isfinite(value):
        return None
    return 100.0 * bisect.bisect_right(quantiles, value) / len(quantiles)


@dataclass(frozen=True, slots=True)
class Preview:
    aoi_id: str
    truth: str
    fitted_at: str
    #: Somma dei logaritmi dei rapporti; ``None`` senza alcuno strato noto.
    score: float | None
    percentile: float | None
    #: Fattore → ``ln`` del rapporto della sua classe, ``None`` se ignoto.
    contributions: Mapping[str, float | None]
    #: La classe letta per ogni fattore (``None`` = strato ignoto).
    classes: Mapping[str, str | None]
    unknown: list[str]
    s_static: float | None
    s_percentile: float | None
    #: Le AUC fuori piega della validazione che ha prodotto il modello.
    auc: Mapping[str, float | None]


def preview(model: Mapping[str, Any], factors: CellFactors, s_static: float | None) -> Preview:
    """Il punteggio senza IFFI di una cella, con ``model`` come lo scrive la CLI."""
    readers = factor_readers(
        [float(e) for e in model["slope_edges"]], [float(e) for e in model["twi_edges"]]
    )
    fr = FrequencyRatio(
        ratios={
            name: {str(c): float(r) for c, r in table.items()}
            for name, table in model["ratios"].items()
        },
        cases=int(model["cases"]),
        cells=int(model["cells"]),
        prior=float(model["prior"]),
    )
    classes = {name: of(factors) for name, of in readers.items()}
    contributions = fr.contributions(classes)
    score = fr.score(classes)
    quantiles = [float(q) for q in model.get("score_quantiles", [])]
    s_quantiles = [float(q) for q in model.get("s_quantiles", [])]
    return Preview(
        aoi_id=str(model["aoi_id"]),
        truth=str(model["truth"]),
        fitted_at=str(model["fitted_at"]),
        score=score,
        percentile=None if score is None else percentile(quantiles, score),
        contributions=contributions,
        classes=classes,
        unknown=sorted(name for name, c in classes.items() if c is None),
        s_static=s_static,
        s_percentile=None if s_static is None else percentile(s_quantiles, s_static),
        auc={str(k): (None if v is None else float(v)) for k, v in model.get("auc", {}).items()},
    )
