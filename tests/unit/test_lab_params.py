"""La proposta a fine ricerca prende il pericolo misurato, non l'etichetta della coda (#880)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

import pytest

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


RULE = {"aggregation": "day", "window_days": 2, "decay": 0.5}


def test_il_pericolo_viene_dalle_metriche() -> None:
    gate = {"outcome": "GO", "cutoff_rule": 0.4123}
    m = {"hazard": "landslide", "best": {"candidate": RULE}, "gate_on_test": gate}
    found = lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", m, "flood"))
    assert found == ("landslide", {**RULE, "cutoff": 0.41}, gate)


def test_la_soglia_del_gate_entra_nella_proposta() -> None:
    """R15: il GO vale per regola e soglia calibrata, la proposta le porta tutte e due."""
    # Alluvione: 0,26 è sopra il suo Moderato (0,25), per una frana non lo sarebbe.
    m = {"hazard": "flood", "best": {"candidate": RULE}, "gate_on_test": {"cutoff_rule": 0.256}}
    found = lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", m, None))
    assert found is not None and found[1]["cutoff"] == 0.26


@pytest.mark.parametrize("cutoff", [None, 0.1, 0.3, 0.95, float("inf")])
def test_senza_soglia_o_fuori_limiti_niente_proposta(cutoff: float | None) -> None:
    gate = {"outcome": "GO", "cutoff_rule": cutoff}
    m = {"hazard": "landslide", "best": {"candidate": RULE}, "gate_on_test": gate}
    assert lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", m, None)) is None
    no_gate = {"hazard": "landslide", "best": {"candidate": RULE}, "gate_on_test": None}
    assert lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", no_gate, None)) is None


def test_niente_proposta_senza_migliore_o_per_altri_comandi() -> None:
    m = {"hazard": "landslide", "best": None}
    assert lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", m, None)) is None
    m2 = {"hazard": "landslide", "best": {"candidate": RULE}}
    assert lab_params.proposal_from_metrics(_esperimento("benchmark", m2, None)) is None
    assert lab_params.proposal_from_metrics(_esperimento("tune-alert-rule", None, None)) is None


async def test_attivazione_rifiutata_dal_database_lascia_una_riga_di_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T11: il rifiuto della 129 finisce nell'audit come «hold», non solo nel log."""
    from limen.core import parameter_promotion as pp
    from limen.data.repos import lab_parameters_repo as params_repo

    version = params_repo.ParameterVersion(
        id=5,
        hazard="landslide",
        kind="alert_rule",
        params={"aggregation": "day", "window_days": 1, "decay": 0.5, "cutoff": 0.4},
        params_sha256="x",
        status="proposed",
        source_experiment_id=1,
        gate={"outcome": "GO"},
        previous_id=None,
        created_at=datetime.now(UTC),
        activated_at=None,
        ended_at=None,
    )
    recorded: list[tuple[Any, str]] = []

    async def _none(*_: Any, **__: Any) -> None:
        return None

    async def _refuse(*_: Any, **__: Any) -> None:
        raise params_repo.ActivationRefusedError("niente prova prospettica")

    async def _record(v: Any, decision: pp.Decision, *, actor: str) -> None:
        recorded.append((decision, actor))

    monkeypatch.setattr(params_repo, "active", _none)
    monkeypatch.setattr(params_repo, "last_change_at", _none)
    monkeypatch.setattr(params_repo, "activate", _refuse)
    monkeypatch.setattr(params_repo, "record", _record)
    monkeypatch.setattr(pp, "decide", lambda *_a, **_k: pp.Decision("activate", (), dry_run=False))

    with pytest.raises(params_repo.ActivationRefusedError):
        await lab_params._decide_and_apply(version, apply_switch=True, actor="op", evidence=None)

    assert len(recorded) == 1
    decision, actor = recorded[0]
    assert decision.action == "hold" and not decision.dry_run and actor == "op"
    assert "rifiutata dal database" in decision.reasons[0]


@pytest.mark.parametrize(
    ("action", "apply_switch", "expected"),
    [
        ("activate", True, ("activate", True)),
        ("activate", False, ("hold", True)),
        ("reject", True, ("reject", False)),
        ("hold", True, ("hold", False)),
    ],
)
async def test_the_runner_decisions_reach_the_ai_decision_log(
    monkeypatch: pytest.MonkeyPatch,
    action: Literal["reject", "hold", "activate"],
    apply_switch: bool,
    expected: tuple[str, bool],
) -> None:
    """Il runner deterministico scrive anche in `lab_ai_decisions` (131), senza modello."""
    from limen.core import parameter_promotion as pp
    from limen.data.repos import lab_ai_decisions_repo as ai_repo
    from limen.data.repos import lab_parameters_repo as params_repo

    version = params_repo.ParameterVersion(
        id=6,
        hazard="flood",
        kind="alert_rule",
        params={"aggregation": "day", "window_days": 1, "decay": 0.5, "cutoff": 0.4},
        params_sha256="x",
        status="proposed",
        source_experiment_id=1,
        gate={"outcome": "GO"},
        previous_id=None,
        created_at=datetime.now(UTC),
        activated_at=None,
        ended_at=None,
    )
    rows: list[tuple[int, str, str, bool]] = []

    async def _none(*_: Any, **__: Any) -> None:
        return None

    async def _row(vid: int, decision: str, rationale: str, _ev: Any, gate: bool) -> int:
        rows.append((vid, decision, rationale, gate))
        return 1

    reasons = ("gate",) if action != "activate" else ()
    monkeypatch.setattr(params_repo, "active", _none)
    monkeypatch.setattr(params_repo, "last_change_at", _none)
    monkeypatch.setattr(params_repo, "activate", _none)
    monkeypatch.setattr(params_repo, "record", _none)
    monkeypatch.setattr(ai_repo, "record_runner", _row)
    monkeypatch.setattr(
        pp,
        "decide",
        lambda *_a, **_k: pp.Decision(action, reasons, dry_run=not apply_switch),
    )

    await lab_params._decide_and_apply(
        version, apply_switch=apply_switch, actor=lab_params.RUNNER, evidence=None
    )
    # Attore ed etichetta li fissa `lab_ai_decisions_runner` nel database.
    [(vid, decision, rationale, gate)] = rows
    assert (vid, decision, gate) == (6, *expected)
    assert rationale

    # L'operatore e il decisore AI scrivono le loro righe da sé: il runner no.
    rows.clear()
    await lab_params._decide_and_apply(
        version, apply_switch=apply_switch, actor="op", evidence=None
    )
    assert rows == []
