"""I controlli programmati del laboratorio (#891, #870, #876): `not_before`,
le regole degli esiti, i report e la sezione «Controlli programmati» di `#/lab`."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from limen.cli import lab as cli_lab
from limen.cli import planner_report, production_check
from limen.core import lab_checks as lc
from limen.core import lab_review
from limen.core.lab import (
    Corsa,
    cadence,
    due_now,
    leggi_programma,
    next_due,
    next_not_before,
    programma,
    valida,
)
from limen.core.models.hazard import HazardType
from limen.data.repos import esperimenti_repo
from limen.data.repos.carico_repo import Carico
from limen.data.repos.verifiche_eventi_repo import RigaVerifica
from limen.lab_api import dashboard
from limen.lab_api.rest import router

_ORA = datetime(2026, 12, 9, 10, tzinfo=UTC)
_CFG = lc.config()
#: Il nome del checkpoint nel programma, con la lineetta del titolo.
_CKPT = "#891 Checkpoint produzione frane v1.1 · 5/12\u201311/12"


# --- not_before -------------------------------------------------------------


def _programma(corsa: str) -> str:
    return "issue:\n- numero: 1\n  titolo: t\n  corse:\n" + corsa


def test_not_before_is_read_and_needs_a_timezone() -> None:
    p = leggi_programma(
        _programma(
            "  - {nome: x, comando: verifications-report, not_before: '2026-12-11T14:00:00Z'}\n"
        )
    )
    assert p.issue[0].corse[0].not_before == datetime(2026, 12, 11, 14, tzinfo=UTC)
    with pytest.raises(ValidationError, match="fuso"):
        leggi_programma(
            _programma(
                "  - {nome: x, comando: verifications-report, not_before: '2026-12-11T14:00'}\n"
            )
        )
    with pytest.raises(ValidationError):
        leggi_programma(
            _programma("  - {nome: x, comando: verifications-report, not_before: domani}\n")
        )


def test_due_now_and_next_not_before() -> None:
    soglia = datetime(2026, 12, 11, 14, tzinfo=UTC)
    c = Corsa(nome="x", comando="verifications-report", not_before=soglia)
    assert not due_now(c, _ORA)
    assert due_now(c, soglia)
    p = SimpleNamespace(issue=[SimpleNamespace(corse=[c, Corsa(nome="y", comando="truth-audit")])])
    assert next_not_before(p, _ORA) == soglia  # type: ignore[arg-type]
    assert next_not_before(p, soglia) is None  # type: ignore[arg-type]


async def test_accoda_programma_waits_for_not_before(monkeypatch: pytest.MonkeyPatch) -> None:
    soglia = datetime(2026, 12, 11, 14, tzinfo=UTC)
    corse = [
        Corsa(nome="presto", comando="verifications-report", not_before=soglia),
        Corsa(nome="subito", comando="truth-audit"),
    ]
    prog = SimpleNamespace(issue=[SimpleNamespace(numero=1, corse=corse)])
    monkeypatch.setattr(cli_lab, "programma", lambda: prog)
    visti: list[list[str]] = []

    async def _accoda(nuove: list[esperimenti_repo.Nuova]) -> int:
        visti.append([n.nome for n in nuove])
        return len(nuove)

    monkeypatch.setattr(esperimenti_repo, "accoda_se_nuove", _accoda)
    assert await cli_lab.accoda_programma(date(2026, 12, 9), adesso=_ORA) == 1
    assert await cli_lab.accoda_programma(date(2026, 12, 11), adesso=soglia) == 2
    assert visti == [["subito"], ["presto", "subito"]]


def test_next_due_by_cadence() -> None:
    settimana = Corsa(nome="W", comando="verifications-report", every="week")
    lunedi = datetime(2026, 12, 7, tzinfo=UTC)
    assert cadence(settimana) == "week"
    assert next_due(settimana, None, _ORA) == lunedi
    assert next_due(settimana, "W · 2026-W50", _ORA) == lunedi + timedelta(days=7)
    assert next_due(settimana, "W · 2026-W49", _ORA) == lunedi
    giorno = Corsa(nome="D", comando="verifications-report", every="day")
    assert next_due(giorno, "D · 2026-12-09", _ORA) == datetime(2026, 12, 10, tzinfo=UTC)
    soglia = datetime(2026, 12, 11, 14, tzinfo=UTC)
    una = Corsa(nome="O", comando="verifications-report", not_before=soglia)
    assert cadence(una) == "once"
    assert next_due(una, None, _ORA) == soglia
    assert next_due(una, "O", _ORA) is None
    tardi = Corsa(nome="L", comando="verifications-report", every="day", not_before=soglia)
    assert next_due(tardi, None, _ORA) == soglia


def test_program_has_the_scheduled_checks() -> None:
    corse = {c.nome: c for i in programma().issue for c in i.corse}
    settimanale = corse["#891 Verifica di produzione · frane"]
    assert (settimanale.comando, settimanale.every) == ("production-check", "week")
    ckpt = corse[_CKPT]
    assert ckpt.not_before == datetime(2026, 12, 11, 14, tzinfo=UTC)
    assert ckpt.parametri["LIMEN_PRODUCTION_CHECK_TO"] == "2026-12-11T14:00Z"
    assert corse["#870 Report del planner"].comando == "planner-report"
    assert corse["#876 Report delle campagne"].comando == "campaign-report"


def test_production_check_parameters_are_checked() -> None:
    valida("production-check", {"LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS": "12, 13"}, [])
    with pytest.raises(ValueError):
        valida("production-check", {"LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS": "12;drop"}, [])
    with pytest.raises(ValueError):
        valida(
            "production-check",
            {
                "LIMEN_PRODUCTION_CHECK_FROM": "2026-12-11T00:00Z",
                "LIMEN_PRODUCTION_CHECK_TO": "2026-12-05T00:00Z",
            },
            [],
        )
    with pytest.raises(ValueError):
        valida("campaign-report", {"LIMEN_X": "1"}, [])


# --- produzione -------------------------------------------------------------

_P = _CFG.production_check


@pytest.mark.parametrize(
    ("presi", "verificabili", "num", "den", "giorni", "esito"),
    [
        (9, 10, 5, 100, 7, "GO"),
        (7, 10, 5, 100, 7, "NO-GO"),
        (9, 10, 20, 100, 7, "NO-GO"),
        (1, 2, 20, 100, 7, "NO-GO"),
        (1, 2, 5, 100, 7, "inconclusive"),
        (9, 10, 0, 0, 0, "inconclusive"),
        (9, 10, 5, 100, 2, "inconclusive"),
    ],
)
def test_production_outcome(
    presi: int, verificabili: int, num: int, den: int, giorni: int, esito: str
) -> None:
    v = lc.production_outcome(
        anticipated=presi,
        verifiable=verificabili,
        load_numerator=num,
        load_denominator=den,
        load_days=giorni,
        cfg=_P,
    )
    assert v.outcome == esito
    assert bool(v.reasons) == (esito != "GO")


def test_outage_rule() -> None:
    regola = _P.outage["landslide"]
    corsa = lc.ForecastRun(1, _ORA, _ORA, "ok", rows=321_288, neutral_rows=321_288)
    assert lc.is_outage(corsa, regola)
    assert not lc.is_outage(replace(corsa, neutral_rows=10), regola)
    assert not lc.is_outage(replace(corsa, rows=0, neutral_rows=0), regola)
    assert not lc.is_outage(corsa, None)


def test_comuni_outcomes_count_comuni_once_and_drop_unverifiable() -> None:
    comuni, non_verificabili = lc.comuni_outcomes(
        [
            (("A",), "anticipata", 30.0),
            (("A",), "mancata", None),
            (("B", "C"), "anticipata", 90.0),
            (("D",), "non_verificabile", None),
        ],
        72,
    )
    assert [(c.istat_code, c.anticipated) for c in comuni] == [
        ("A", True),
        ("B", False),
        ("C", False),
    ]
    assert non_verificabili == 1


def test_default_window_is_seven_full_rome_days() -> None:
    inizio, fine = lc.default_window(_ORA, 7)
    giorni = lc.window_days(inizio, fine)
    assert giorni[0] == date(2026, 12, 2)
    assert giorni[-1] == date(2026, 12, 8)
    assert len(giorni) == 7


def test_window_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_PRODUCTION_CHECK_FROM", "2026-12-05T00:00Z")
    monkeypatch.setenv("LIMEN_PRODUCTION_CHECK_TO", "2026-12-11T14:00Z")
    inizio, fine = production_check.window_from_env(_ORA, _P)
    assert (inizio, fine) == (
        datetime(2026, 12, 5, tzinfo=UTC),
        datetime(2026, 12, 11, 14, tzinfo=UTC),
    )
    assert lc.window_days(inizio, fine)[-1] == date(2026, 12, 11)
    monkeypatch.setenv("LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS", "7, 3,7")
    assert production_check.excluded_from_env() == [3, 7]


def _riga(slug: str, esito: str, anticipo: int | None, comuni: tuple[str, ...]) -> RigaVerifica:
    return RigaVerifica(
        slug=slug,
        hazard=HazardType.LANDSLIDE,
        esito=esito,
        evento_at=_ORA,
        luogo=slug,
        anticipo_ore_moderato=anticipo,
        anticipo_ore_alto=None,
        classe_prevista_max=None,
        fondo_classe_max=None,
        fondo_giorni_moderato=None,
        anticipo_sopra_fondo_ore=anticipo,
        comuni=comuni,
    )


def test_production_measure_and_report() -> None:
    inizio, fine = datetime(2026, 12, 4, 23, tzinfo=UTC), datetime(2026, 12, 7, 23, tzinfo=UTC)
    carico = Carico(
        hazard=HazardType.LANDSLIDE,
        comuni_giorno_sopra=40,
        comuni=100,
        giorni=2,
        dal_giorno=date(2026, 12, 5),
        al_giorno=date(2026, 12, 7),
        comuni_giorno_sopra_24h=8,
        giorni_24h=2,
        elenco_giorni=(date(2026, 12, 5), date(2026, 12, 7)),
        elenco_giorni_24h=(date(2026, 12, 5), date(2026, 12, 7)),
    )
    cieca = lc.ForecastRun(99, datetime(2026, 12, 4, 8, 20, tzinfo=UTC), None, "ok", 10, 10)
    righe = [_riga(f"e{i}", "anticipata", 20, (f"0{i}",)) for i in range(6)]
    righe.append(_riga("x", "non_verificabile", None, ("09",)))
    m = production_check.measure(
        hazard=HazardType.LANDSLIDE,
        start=inizio,
        end=fine,
        righe=righe,
        carico=carico,
        runs=[cieca],
        excluded={99: "pioggia neutra"},
        alert_load={"measured": 300, "comune_alerts": 15, "cell_alerts": 90, "days": 3},
        cfg=_P,
    )
    assert m["anticipated"]["comuni_anticipated"] == 6
    assert m["anticipated"]["events_unverifiable"] == 1
    assert m["load"]["all_horizons"] == {
        "numerator": 40,
        "denominator": 200,
        "days": 2,
        "share": 0.2,
    }
    assert m["load"]["plus24"]["share"] == 0.04
    # Due giorni misurati su tre: sotto `min_days` il carico non decide.
    assert m["outcome"] == "inconclusive"
    cov = m["coverage"]
    assert cov["days_in_window"] == 3
    assert cov["days_evaluated"] == 2
    assert cov["days_excluded"][0]["day"] == "2026-12-06"
    assert "corsa 99" in cov["days_excluded"][0]["reason"]
    assert m["alert_level"]["recommendation"] == "comune"
    # Il decisore AI legge il gate dalle metriche: inconcludente non è un GO.
    assert lab_review.declares_gate(m)
    assert lab_review.gate_readings(m) == {"indeterminate"}
    testo = production_check.report_body(m)
    assert "inconcludente" in testo
    assert "corsa 99" in testo
    assert "ALERT__LEVEL" in testo


def test_alert_level_recommendation() -> None:
    assert lc.alert_level_recommendation(None, 0.1) == "non misurato"
    assert lc.alert_level_recommendation(0.05, 0.1) == "comune"
    assert lc.alert_level_recommendation(0.2, 0.1) == "cell"


# --- planner ----------------------------------------------------------------


def _sessione(proposer: str, outcome: str) -> dict[str, Any]:
    return {
        "proposer": proposer,
        "outcome": outcome,
        "requests": 3,
        "registered": 2,
        "rejected": 1,
        "duplicates": 0,
        "over_cap": 0,
    }


def _conti(proposer: str, valid: int, accepted: int) -> dict[str, Any]:
    return {
        "proposer": proposer,
        "valid": valid,
        "accepted": accepted,
        "rejected_by_ai": valid - accepted,
        "rejected_by_operator": 0,
        "finished": accepted,
        "useful": accepted,
    }


def test_planner_inconclusive_below_three_ok_sessions() -> None:
    m = lc.planner_summary(
        [_sessione("model", "ok"), _sessione("model", "fallback")], [], {}, _CFG.planner_report
    )
    assert m["verdict"]["outcome"] == "inconclusive"
    assert "1 sessioni" in m["verdict"]["reasons"][0]
    assert m["model"]["contract_violations"] == 1


def test_planner_verdict_against_baseline() -> None:
    sessioni = [_sessione("model", "ok")] * 4 + [_sessione("baseline", "ok")] * 4
    decisioni = {("model", "accept"): 3, ("baseline", "reject"): 2}
    go = lc.planner_summary(
        sessioni,
        [_conti("model", 4, 3), _conti("baseline", 4, 2)],
        decisioni,
        _CFG.planner_report,
    )
    assert go["verdict"]["outcome"] == "GO"
    assert go["model"]["ai_decisions"] == {"accept": 3}
    assert go["model"]["acceptance_rate"] == 0.75
    no = lc.planner_summary(
        sessioni + [_sessione("model", "fallback")] * 3,
        [_conti("model", 4, 1), _conti("baseline", 4, 2)],
        {},
        _CFG.planner_report,
    )
    assert no["verdict"]["outcome"] == "NO-GO"
    assert len(no["verdict"]["reasons"]) == 2


def test_planner_report_has_tokens_and_no_dollars() -> None:
    spesa = {"llm_calls": 4, "input_tokens": 100, "output_tokens": 50, "cost_usd": 1.5}
    assert planner_report.tokens_only(spesa) == {
        "llm_calls": 4,
        "input_tokens": 100,
        "output_tokens": 50,
    }
    m = lc.planner_summary([_sessione("model", "ok")], [], {}, _CFG.planner_report)
    m.update(since=None, outcome="inconclusive", planner_tokens=planner_report.tokens_only(spesa))
    testo = planner_report.report_body(m)
    assert "inconcludente" in testo
    assert "$" not in testo and "USD" not in testo and "1.5" not in testo


# --- campagne ---------------------------------------------------------------


def _campagna(cid: int, strategy: str, status: str, score: float | None) -> lc.CampaignFacts:
    return lc.CampaignFacts(
        id=cid,
        hazard="landslide",
        knob="LIMEN_BACKTEST_RAIN_NODE_DEG",
        strategy=strategy,
        status=status,
        budget_hours=40.0,
        spent_hours=30.0,
        lab_hours=20.0 if strategy == "halving" else 38.0,
        candidates=9,
        stops={"0.1": "selected", "0.2": "pruned", "0.3": "failed"},
        selected="0.1" if score is not None else None,
        selected_on="full" if score is not None else None,
        score=score,
    )


def test_campaign_summary_counts_early_stops() -> None:
    s = lc.campaign_summary(_campagna(1, "halving", "done", 0.8))
    assert s["stopped_early"] == 2
    assert s["stop_reasons"] == {"failed": 1, "pruned": 1, "selected": 1}


def test_campaign_comparison() -> None:
    cfg = _CFG.campaign_report
    solo, v = lc.campaign_comparisons([_campagna(1, "halving", "running", None)], cfg)
    assert v.outcome == "inconclusive"
    assert solo[0]["progress"][0]["status"] == "running"
    pari, v = lc.campaign_comparisons(
        [_campagna(1, "halving", "done", 0.79), _campagna(2, "random", "done", 0.80)], cfg
    )
    assert v.outcome == "GO"
    assert pari[0]["halving_hours"] == 20.0
    peggio, v = lc.campaign_comparisons(
        [_campagna(1, "halving", "done", 0.70), _campagna(2, "random", "done", 0.80)], cfg
    )
    assert v.outcome == "NO-GO"
    assert peggio[0]["outcome"] == "NO-GO"


# --- dashboard: controlli programmati ---------------------------------------


def test_scheduled_entries_are_the_ones_with_a_schedule() -> None:
    nomi = {c.nome for _, c in dashboard.scheduled_entries()}
    assert _CKPT in nomi
    assert "#870 Report del planner" in nomi
    assert all(c.every or c.not_before or c.dopo for _, c in dashboard.scheduled_entries())


def test_scheduled_check_row() -> None:
    c = Corsa(
        nome="#891 V",
        comando="production-check",
        pericolo=HazardType.LANDSLIDE,
        every="week",
    )
    ultima = {
        "id": 5,
        "nome": "#891 V · 2026-W50",
        "stato": "finito",
        "finito_at": _ORA,
        "outcome": "NO-GO",
        "decisione": None,
    }
    r = dashboard.scheduled_check(891, c, ultima, _ORA)
    assert r["cadence"] == "week"
    assert r["next_due"] == "2026-12-14T00:00:00+00:00"
    assert r["overdue"] is False
    assert r["last_run"]["outcome"] == "NO-GO"
    mai = dashboard.scheduled_check(891, c, None, _ORA)
    assert mai["last_run"] is None
    assert mai["overdue"] is True


def test_scheduled_checks_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _ultime(nomi: list[str]) -> dict[str, dict[str, Any]]:
        nome = "#870 Report del planner"
        assert nome in nomi
        return {
            nome: {
                "id": 9,
                "nome": f"{nome} · 2026-W50",
                "stato": "finito",
                "finito_at": _ORA,
                "outcome": "inconclusive",
                "decisione": None,
            }
        }

    monkeypatch.setattr(esperimenti_repo, "latest_by_names", _ultime)
    app = FastAPI()
    app.include_router(router)
    r = TestClient(app).get("/api/lab/scheduled-checks")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    righe = {x["name"]: x for x in r.json()["checks"]}
    assert righe["#870 Report del planner"]["last_run"]["outcome"] == "inconclusive"
    ckpt = righe[_CKPT]
    assert ckpt["cadence"] == "once"
    assert ckpt["not_before"] == "2026-12-11T14:00:00+00:00"
    assert ckpt["hazard"] == "landslide"
