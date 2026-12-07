"""La proposta a fine ricerca prende il pericolo misurato, non l'etichetta della coda (#880)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from limen.cli import lab_params
from limen.data.repos import esperimenti_repo as repo


def _esperimento(comando: str, metriche: dict[str, Any] | None, hazard: str | None) -> Any:
    return repo.Esperimento(
        id=1,
        nome="t",
        descrizione="",
        hazard_type=hazard,
        comando=comando,
        parametri={},
        argomenti=[],
        issue=None,
        stato="finito",
        priorita=0,
        creato_at=datetime.now(UTC),
        iniziato_at=None,
        finito_at=None,
        avanzamento=None,
        metriche=metriche,
        provenienza=None,
        errore=None,
        decisione=None,
        decisione_nota=None,
        decisione_at=None,
    )


RULE = {"aggregation": "max", "window_days": 2, "decay": 0.5}


def test_il_pericolo_viene_dalle_metriche() -> None:
    m = {"hazard": "landslide", "best": {"candidate": RULE}, "gate_on_test": {"outcome": "GO"}}
    found = lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", m, "flood"))
    assert found == ("landslide", RULE, {"outcome": "GO"})


def test_niente_proposta_senza_migliore_o_per_altri_comandi() -> None:
    m = {"hazard": "landslide", "best": None}
    assert lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", m, None)) is None
    m2 = {"hazard": "landslide", "best": {"candidate": RULE}}
    assert lab_params.proposal_from_metrics(_esperimento("benchmark", m2, None)) is None
    assert lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", None, None)) is None
