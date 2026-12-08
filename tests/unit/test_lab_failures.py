"""Dagli errori alle ipotesi del laboratorio (#875): gruppi, rango, tabella, coda."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from limen.cli import lab_errori
from limen.core import lab_broker, lab_failures
from limen.core.failure_intelligence import Cause
from limen.core.lab import COMANDI, valida
from limen.core.lab_broker import BrokeredRun

P = lab_failures.policy()
PLANNER = lab_broker.policy()
TODAY = date(2026, 12, 8)
SEALED = {"landslide": date(2026, 11, 1)}


def _rec(
    case: str,
    *,
    kind: str = "missed",
    hazard: str = "landslide",
    region: str | None = "it-liguria",
    cause: str = "trigger_below_threshold",
    target: str | None = "High",
    when: str = "2024-10-10T12:00:00+00:00",
) -> dict[str, Any]:
    return {
        "case": case,
        "kind": kind,
        "hazard": hazard,
        "region": region,
        "cause": cause,
        "target": target,
        "when": when,
    }


def test_ogni_causa_della_tassonomia_ha_una_misura() -> None:
    assert set(P.causes) == set(Cause)


def test_i_casi_si_raggruppano_per_tipo_pericolo_regione_causa() -> None:
    records = [
        _rec("a", when="2024-10-10T12:00:00+00:00"),
        _rec("b", when="2024-10-20T12:00:00+00:00"),
        _rec("c", region="it-puglia"),
        _rec("d", cause="unmeasured", target=None, kind="not_verifiable"),
        _rec("e", kind="hit"),
    ]
    groups = {g.key: g for g in lab_failures.group_failures(records, P)}
    assert set(groups) == {
        "missed:landslide:it-liguria:trigger_below_threshold",
        "missed:landslide:it-puglia:trigger_below_threshold",
        "not_verifiable:landslide:it-liguria:unmeasured",
    }
    g = groups["missed:landslide:it-liguria:trigger_below_threshold"]
    assert g.count == 2 and g.cases == ("a", "b")
    assert (g.first_day, g.last_day) == (date(2024, 10, 10), date(2024, 10, 20))
    assert lab_failures.FailureGroup.from_dict(g.to_dict()) == g


def test_il_rango_e_conteggio_per_gravita() -> None:
    records = [
        # 3 mancati che servivano Alto: 3 per 1.0 per 3 = 9
        *[_rec(f"m{i}") for i in range(3)],
        # 5 allerte Moderato senza evento: 5 per 0.5 per 2 = 5
        *[
            _rec(f"a{i}", kind="alert_without_event", cause="trigger_driven", target="Moderate")
            for i in range(5)
        ],
        # 2 mancati che servivano Molto alto: 2 per 1.0 per 4 = 8
        *[_rec(f"v{i}", region="it-puglia", target="VeryHigh") for i in range(2)],
    ]
    ranked = lab_failures.rank(lab_failures.group_failures(records, P), P)
    assert [(g.region, g.kind, s) for g, s in ranked] == [
        ("it-liguria", "missed", 9.0),
        ("it-puglia", "missed", 8.0),
        ("it-liguria", "alert_without_event", 5.0),
    ]


def test_una_causa_dominante_diventa_un_backtest_valido_fuori_dal_sigillato() -> None:
    groups = lab_failures.group_failures([_rec("a"), _rec("b")], P)
    (h,) = lab_failures.hypotheses(groups, today=TODAY, sealed_from=SEALED, p=P, planner=PLANNER)
    assert h.action == "backtest" and h.reasons == () and h.run is not None
    assert h.run.comando == "backtest"
    assert h.run.parametri["LIMEN_BACKTEST_HIGH_LEVEL"] == "Moderate"
    assert h.run.parametri["LIMEN_BACKTEST_AOI"] == "it-liguria"
    assert h.run.parametri["LIMEN_BACKTEST_START"].startswith("2024-09-26")
    assert valida(h.run.comando, h.run.parametri, []) == h.run.parametri
    assert h.evidence == ("a", "b")
    assert h.ipotesi()["id"] == "missed:landslide:it-liguria:trigger_below_threshold"


def test_il_backtest_alluvioni_porta_le_variabili_obbligatorie() -> None:
    groups = lab_failures.group_failures([_rec("a", hazard="flood"), _rec("b", hazard="flood")], P)
    (h,) = lab_failures.hypotheses(groups, today=TODAY, sealed_from={}, p=P, planner=PLANNER)
    assert h.run is not None and h.run.comando == "backtest-flood"
    for k, v in COMANDI["backtest-flood"].obbligatorie.items():
        assert h.run.parametri[k] == v


def test_casi_solo_nel_periodo_sigillato_non_danno_una_corsa() -> None:
    groups = lab_failures.group_failures(
        [_rec("a", when="2026-11-20T00:00:00+00:00"), _rec("b", when="2026-11-21T00:00:00+00:00")],
        P,
    )
    (h,) = lab_failures.hypotheses(groups, today=TODAY, sealed_from=SEALED, p=P, planner=PLANNER)
    assert h.run is None and "rigiocabile" in h.reasons[0]


def test_regione_ignota_o_non_ammessa_resta_senza_corsa() -> None:
    groups = lab_failures.group_failures(
        [
            _rec("a", region=None),
            _rec("b", region=None),
            _rec("c", region="it-sardegna"),
            _rec("d", region="it-sardegna"),
        ],
        P,
    )
    hyps = lab_failures.hypotheses(groups, today=TODAY, sealed_from={}, p=P, planner=PLANNER)
    assert all(h.run is None for h in hyps)
    assert {h.reasons[0].split(":")[0] for h in hyps} == {
        "regione ignota",
        "regione non ammessa dal planner",
    }


def test_un_compito_non_e_mai_una_corsa_e_gli_aneddoti_restano_fuori() -> None:
    groups = lab_failures.group_failures(
        [
            _rec("a", cause="unmeasured"),
            _rec("b", cause="unmeasured"),
            _rec("c", cause="static_unmapped"),
        ],
        P,
    )
    (h,) = lab_failures.hypotheses(groups, today=TODAY, sealed_from={}, p=P, planner=PLANNER)
    assert h.action == "task" and h.run is None and h.task and "data-status" in h.task


def test_la_tabella_si_sovrascrive_dallo_yaml() -> None:
    text = (
        Path(lab_failures.__file__).parent.parent / "config" / "lab_failure_hypotheses.yaml"
    ).read_text("utf-8")
    import yaml

    raw = yaml.safe_load(text)
    raw["min_cases"] = 1
    raw["causes"]["trigger_below_threshold"] = {
        "action": "backtest",
        "hypothesis": "h",
        "falsified_if": "f",
        "parameters": {"landslide": {"LIMEN_BACKTEST_HIGH_LEVEL": "Low"}},
    }
    raw["causes"]["unmeasured"] = {
        "action": "backtest",
        "hypothesis": "h2",
        "falsified_if": "f2",
        "parameters": {"landslide": {"LIMEN_BACKTEST_PIOGGIA": "radar"}},
    }
    del raw["causes"]["static_unmapped"]
    p = lab_failures.load_policy(yaml.safe_dump(raw))
    groups = lab_failures.group_failures(
        [_rec("a"), _rec("b", cause="unmeasured"), _rec("c", cause="static_unmapped")], p
    )
    by = {
        h.group.cause: h
        for h in lab_failures.hypotheses(groups, today=TODAY, sealed_from={}, p=p, planner=PLANNER)
    }
    assert by["trigger_below_threshold"].run is not None
    assert by["trigger_below_threshold"].run.parametri["LIMEN_BACKTEST_HIGH_LEVEL"] == "Low"
    assert by["unmeasured"].run is not None
    assert by["unmeasured"].run.parametri["LIMEN_BACKTEST_PIOGGIA"] == "radar"
    assert by["static_unmapped"].action == "none" and by["static_unmapped"].reasons


def test_una_misura_fuori_dallo_spazio_del_laboratorio_e_rifiutata() -> None:
    raw: dict[str, Any] = {
        **P.model_dump(mode="json"),
        "causes": {
            "trigger_below_threshold": {
                "action": "backtest",
                "hypothesis": "h",
                "falsified_if": "f",
                "parameters": {"landslide": {"LIMEN_BACKTEST_CHALLENGER": "x"}},
            }
        },
    }
    p = lab_failures.load_policy(json.dumps(raw))
    groups = lab_failures.group_failures([_rec("a"), _rec("b")], p)
    (h,) = lab_failures.hypotheses(groups, today=TODAY, sealed_from={}, p=p, planner=PLANNER)
    assert h.run is None and "CHALLENGER" in h.reasons[0]


def test_un_backtest_senza_ipotesi_non_si_carica() -> None:
    raw: dict[str, Any] = {
        **P.model_dump(mode="json"),
        "causes": {"trigger_below_threshold": {"action": "backtest", "parameters": {}}},
    }
    with pytest.raises(ValueError):
        lab_failures.load_policy(json.dumps(raw))


def test_le_metriche_portano_conteggi_e_gruppi() -> None:
    m = lab_failures.metrics([_rec("a"), _rec("b"), _rec("c", kind="hit")], P)
    assert m["cases"] == 3
    assert {(c["kind"], c["n"]) for c in m["counts"]} == {("missed", 2), ("hit", 1)}
    assert [g["count"] for g in m["groups"]] == [2]


def test_failure_report_e_un_comando_del_laboratorio() -> None:
    assert valida("failure-report", {"LIMEN_FAILURE_ALERTS": "0"}, []) == {
        "LIMEN_FAILURE_ALERTS": "0"
    }
    from limen.core.lab import ParametriNonValidiError

    with pytest.raises(ParametriNonValidiError):
        valida("failure-report", {"LIMEN_BACKTEST_AOI": "it-liguria"}, [])


class _FakeRepo:
    def __init__(self, registrate: int = 0, accettate: int = 0) -> None:
        self.counts = (registrate, accettate)
        self.registered: list[BrokeredRun] = []

    async def oggi(self, *, baseline: bool = False) -> tuple[int, int]:
        assert baseline is False
        return self.counts

    async def gia_nota(self, identita: str) -> str | None:
        return None

    async def registra(self, run: BrokeredRun, **kw: Any) -> Any:
        assert kw["modello"] == lab_failures.SOURCE
        self.registered.append(run)

        class _P:
            id = len(self.registered)

        return _P()


def _patch(monkeypatch: pytest.MonkeyPatch, fake: _FakeRepo, accepted: list[int]) -> None:
    from limen.cli import lab_proposte
    from limen.data.repos import lab_proposte_repo

    for name in ("oggi", "gia_nota", "registra"):
        monkeypatch.setattr(lab_proposte_repo, name, getattr(fake, name))

    async def accept(pid: int, *, da: str, today: date | None = None) -> tuple[int | None, str]:
        assert da == "planner"
        accepted.append(pid)
        return 100 + pid, "ok"

    monkeypatch.setattr(lab_proposte, "accept", accept)

    async def no_holdouts() -> dict[str, date | None]:
        return {}

    monkeypatch.setattr(lab_errori, "sealed_by_hazard", no_holdouts)


def _dossier(tmp_path: Path) -> Path:
    path = tmp_path / "failure_report.json"
    records = [
        _rec("a"),
        _rec("b"),
        _rec("c", region="it-puglia"),
        _rec("d", region="it-puglia"),
        _rec("e", cause="unmeasured", target=None),
        _rec("f", cause="unmeasured", target=None),
    ]
    path.write_text(json.dumps(records), encoding="utf-8")
    return path


async def test_senza_accoda_niente_si_scrive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake, accepted = _FakeRepo(), []
    _patch(monkeypatch, fake, accepted)
    out = await lab_errori.propose(
        dossier=_dossier(tmp_path), esperimento=None, accoda=False, today=TODAY
    )
    assert out["mode"] == "dry-run" and "enqueue" not in out
    assert [h["action"] for h in out["hypotheses"]] == ["backtest", "backtest", "task"]
    assert fake.registered == [] and accepted == []


async def test_accoda_registra_e_mette_in_coda_entro_il_tetto(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake, accepted = _FakeRepo(accettate=PLANNER.max_enqueued_per_day - 1), []
    _patch(monkeypatch, fake, accepted)
    out = await lab_errori.propose(
        dossier=_dossier(tmp_path), esperimento=None, accoda=True, today=TODAY
    )
    rep = out["enqueue"]
    # Due backtest registrati, uno solo in coda: il tetto del planner è uno solo.
    assert rep["registered"] == [1, 2] and rep["enqueued"] == [101]
    assert rep["left_open_over_enqueue_cap"] == [2]
    assert accepted == [1] and len(fake.registered) == 2


async def test_accoda_rispetta_il_tetto_delle_proposte(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake, accepted = _FakeRepo(registrate=PLANNER.max_proposals_per_day), []
    _patch(monkeypatch, fake, accepted)
    out = await lab_errori.propose(
        dossier=_dossier(tmp_path), esperimento=None, accoda=True, today=TODAY
    )
    assert out["enqueue"]["over_proposal_cap"] == 2
    assert fake.registered == [] and accepted == []
