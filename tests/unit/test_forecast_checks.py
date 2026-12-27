"""I controlli sulle previsioni: maturità, stati e registro (#1048)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from limen.core import benchmark
from limen.core import forecast_checks as fc
from limen.core.lab import Corsa, next_due, periodic_name

CHECKS = {c.id: c for c in fc.register().checks}


def _run(stato: str = "finito", outcome: str | None = None) -> dict[str, Any]:
    return {"id": 7, "stato": stato, "outcome": outcome, "finito_at": None}


def _full() -> dict[str, int | None]:
    return dict.fromkeys(fc.FACTS, 10_000)


def test_waiting_becomes_mature_on_the_exact_value() -> None:
    c = CHECKS["acceptance_flood"]
    facts = {"events_flood": 29, "episodes_flood": 10}
    assert fc.evaluate(c, facts, None).state == "waiting"
    assert fc.evaluate(c, {**facts, "events_flood": 30}, None).state == "mature"
    assert fc.evaluate(c, {"events_flood": 30, "episodes_flood": 9}, None).state == "waiting"


def test_unreadable_fact_is_unknown_never_waiting() -> None:
    for c in CHECKS.values():
        assert fc.evaluate(c, dict.fromkeys(fc.FACTS), None).state == "unknown"
    # Con l'altro conteggio già sotto il minimo si sa che aspetta.
    c = CHECKS["acceptance_flood"]
    assert fc.evaluate(c, {"events_flood": 3, "episodes_flood": None}, None).state == "waiting"


def test_inconclusive_stays_and_runs_again() -> None:
    c = CHECKS["bulletin_comparison"]
    got = fc.evaluate(c, _full(), _run(outcome="inconclusive"))
    assert (got.state, got.needs_decision) == ("inconclusive", True)
    assert c in fc.due(_full())


def test_the_last_report_stays_while_the_next_run_waits_or_fails() -> None:
    c = CHECKS["bulletin_comparison"]
    done = _run(outcome="inconclusive")
    for newest in ("in_coda", "fallito"):
        got = fc.evaluate(c, _full(), {**_run(newest), "id": 8}, done)
        assert (got.state, got.needs_decision) == ("inconclusive", True)
        assert got.as_dict()["last_run"]["id"] == 7
        assert got.as_dict()["newest_run_state"] == newest
    assert fc.evaluate(c, _full(), _run("in_corso"), done).state == "running"


def test_unknown_says_what_was_not_read() -> None:
    for c in CHECKS.values():
        reason = fc.evaluate(c, dict.fromkeys(fc.FACTS), None).as_dict()["reason"]
        assert reason["it"].startswith("non si legge: ") and len(reason["en"]) > 15
    assert fc.evaluate(CHECKS["rain_bias"], {"rain_days": 0}, None).as_dict()["reason"] is None


def test_without_the_run_registry_a_mature_check_is_unknown_with_its_true_counts() -> None:
    got = fc.evaluate(CHECKS["acceptance_flood"], _full(), None, runs_read=False).as_dict()
    assert got["state"] == "unknown" and "corse del laboratorio" in got["reason"]["it"]
    assert got["progress"][0]["value"] == 10_000
    few = fc.evaluate(CHECKS["acceptance_flood"], dict.fromkeys(fc.FACTS, 0), None, runs_read=False)
    assert few.state == "waiting"


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ([{"reference_cycle": None, "catalogue_read": True}], 0),
        ([{"reference_cycle": None, "catalogue_read": False}], None),
        (
            [{"reference_cycle": None, "catalogue_read": False}, {"reference_cycle": "2026-12-13"}],
            1,
        ),
        ([], 0),
    ],
)
async def test_an_unreadable_catalogue_is_not_a_missing_cycle(
    monkeypatch: pytest.MonkeyPatch, answers: list[dict[str, Any]], expected: int | None
) -> None:
    from limen.data.repos import forecast_checks_repo as repo

    form = {"LIMEN_GLOFAS_CANARY_DATASET": "reforecast", "LIMEN_GLOFAS_CANARY_FORM": "v5"}

    async def _finished(commands: list[str], _: int) -> list[Any]:
        found = answers if commands == ["glofas-canary"] else []
        return [SimpleNamespace(metriche=m, parametri=form) for m in found]

    monkeypatch.setattr(repo.esperimenti_repo, "finished_by_commands", _finished)
    assert (await repo._runs(date(2026, 12, 29)))["glofas_v5_cycle"] == expected


def test_every_criterion_quotes_its_issue() -> None:
    quotes = {
        "bulletin_comparison": "rapporto è pubblicato",
        "error_causes": "il numero di casi",
        "cause_to_proposal": "fino a una proposta accettata o respinta",
        "fact_checking": "sette giorni di fila, senza interventi",
        "glofas_v5": "zero nuovi download",
        "acceptance_flood": "almeno il 90 % degli eventi colti entro 72 ore",
    }
    for name, words in quotes.items():
        assert words in CHECKS[name].criterion.it


def test_every_outcome_has_its_next_step() -> None:
    for c in CHECKS.values():
        assert c.repeats == isinstance(c.next_step, fc.Text)


def test_a_repeating_check_never_passes_nor_asks() -> None:
    for c in (c for c in CHECKS.values() if c.repeats):
        got = fc.evaluate(c, _full(), _run(outcome="GO"))
        assert (got.state, got.needs_decision) == ("mature", False)


def test_a_count_only_check_passes_by_itself_or_asks() -> None:
    assert fc.evaluate(CHECKS["fact_checking"], {"fact_check_streak": 7}, None).state == "passed"
    got = fc.evaluate(CHECKS["cause_to_proposal"], {"explained_errors": 1}, None)
    assert (got.state, got.needs_decision) == ("mature", True)


def test_a_closed_check_leaves_the_queue() -> None:
    c = CHECKS["error_causes"].model_copy(
        update={"closed": fc.Closed(state="failed", on=date(2027, 1, 9), note="casi insufficienti")}
    )
    assert fc.evaluate(c, _full(), None).state == "failed"
    assert fc.due(_full(), fc.Register(version=1, checks=(c,))) == []


def test_the_minimums_are_the_ones_of_the_benchmark() -> None:
    p = benchmark.protocollo()
    for c in (c for c in CHECKS.values() if c.id.startswith(("acceptance_", "class_"))):
        assert [x.at_least for x in c.ready.conditions()] == [p.min_events, p.min_episodes]


def test_every_waiting_issue_has_a_check() -> None:
    assert {1044, 1054, 1055, 1056, 1057, 345} <= {c.issue for c in CHECKS.values()}


def test_an_unknown_fact_or_command_is_refused() -> None:
    raw = CHECKS["missed_events"].model_dump(by_alias=True)
    with pytest.raises(ValueError, match="conteggio sconosciuto"):
        fc.Check.model_validate({**raw, "ready": {"fact": "boh", "at_least": 1}})
    with pytest.raises(ValueError, match="comando non ammesso"):
        fc.Check.model_validate({**raw, "run": {"command": "migrate"}})


def test_streak_counts_only_unattended_days_in_a_row() -> None:
    today = date(2027, 1, 4)
    week = {today - timedelta(days=k): True for k in range(1, 8)}
    assert fc.streak(week, today) == 7  # oggi non è ancora girato
    assert fc.streak({**week, today: True}, today) == 8
    assert fc.streak({**week, today: False}, today) == 0
    assert fc.streak({**week, date(2027, 1, 1): False}, today) == 2
    del week[date(2027, 1, 2)]
    assert fc.streak(week, today) == 1
    assert fc.streak({}, today) == 0


def test_a_monthly_run_is_queued_once_a_month() -> None:
    assert periodic_name("x", "month", date(2026, 12, 31)) == "x · 2026-12"
    c = Corsa(nome="x", comando="truth-audit", every="month")
    now = datetime(2026, 12, 27, 9, tzinfo=UTC)
    assert next_due(c, None, now) == datetime(2026, 12, 1, tzinfo=UTC)
    assert next_due(c, "x · 2026-12", now) == datetime(2027, 1, 1, tzinfo=UTC)


async def test_mature_checks_become_runs_with_a_name_per_period(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.data.repos import forecast_checks_repo as repo

    async def _facts(_: date | None = None) -> dict[str, int | None]:
        return {**dict.fromkeys(fc.FACTS, 0), "comparable_days": 1, "always": 1}

    monkeypatch.setattr(repo, "read_facts", _facts)
    runs = await repo.due_runs(date(2026, 12, 29))
    assert {(r.comando, r.nome.rsplit(" · ", 1)[1]) for r in runs} == {
        ("forecast-vs-bulletin", "2026-W53"),
        ("quality-check", "2026-12-29"),
        ("quality-check", "2026-12"),
    }
    assert all(r.periodica for r in runs)


async def test_a_failed_read_leaves_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.data.repos import forecast_checks_repo as repo

    async def _broken(_: date) -> dict[str, int | None]:
        raise OSError("giù")

    async def _good(_: date) -> dict[str, int | None]:
        return {"fact_check_streak": 7}

    monkeypatch.setattr(repo, "_READERS", ((_broken, "days"), (_good, "fact_check")))
    facts = await repo.read_facts(date(2026, 12, 29))
    assert facts["fact_check_streak"] == 7 and facts["measured_days"] is None


async def test_a_withdrawn_check_leaves_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.data.repos import forecast_checks_repo as repo

    async def _facts(_: date | None = None) -> dict[str, int | None]:
        return _full()

    async def _runs(_: list[str], *, solo_finite: bool = False) -> dict[str, Any]:
        return {}

    gone = CHECKS["error_causes"].model_copy(
        update={"closed": fc.Closed(state="withdrawn", on=date(2027, 1, 9), note="non serve")}
    )
    reg = fc.Register(version=1, checks=(gone, CHECKS["fact_checking"]))
    monkeypatch.setattr(repo, "read_facts", _facts)
    monkeypatch.setattr(repo.esperimenti_repo, "latest_by_names", _runs)
    monkeypatch.setattr(repo.fc, "register", lambda: reg)
    assert [c["id"] for c in (await repo.statuses())["checks"]] == ["fact_checking"]


def test_an_unread_check_keeps_its_old_reading_and_a_stopped_lab_is_named() -> None:
    from limen.cli.forecast_checks import baseline, still_waiting

    old = {"checks": [{"id": "a", "state": "waiting"}, {"id": "b", "state": "waiting"}]}
    now = {"checks": [{"id": "a", "state": "unknown"}, {"id": "b", "state": "mature"}]}
    assert [c["state"] for c in baseline(old, now)["checks"]] == ["waiting", "mature"]
    c = CHECKS["missed_events"]
    for newest, due, named in (
        (None, "2026-12-27", 1),
        (_run("in_coda"), "2026-12-28", 1),
        (_run(), "2026-12-28", 0),
        # L'ultima è riuscita, ma quella di oggi nessuno l'ha messa in coda.
        (_run(), "2026-12-27", 1),
    ):
        status = {
            **fc.evaluate(c, _full(), newest).as_dict(),
            "next_due": f"{due}T00:00:00+00:00",
        }
        now = {"generated_at": "2026-12-27T10:00:00+00:00", "checks": [status]}
        assert len(still_waiting(now)) == named


def test_changes_say_only_what_moved() -> None:
    from limen.cli.forecast_checks import changes

    def _status(days: int) -> dict[str, Any]:
        got = fc.evaluate(CHECKS["fact_checking"], {"fact_check_streak": days}, None)
        return {**got.as_dict(), "next_due": None}

    before = {"checks": [_status(6)]}
    same = {"checks": [_status(5)]}
    now = {"checks": [_status(7)]}
    assert changes(before, same) == []
    (row,) = changes(before, now)
    assert row.startswith("da «in attesa» a superato")


def test_every_field_of_the_page_is_declared_for_the_public_site() -> None:
    from limen.demo.contratto import carica_contratto, filtra

    contract = carica_contratto()
    entry = next(v for v in contract.voci() if "/api/lab/forecast-checks" in v.richieste)
    done = {**_run(outcome="GO"), "finito_at": datetime(2026, 12, 29, tzinfo=UTC)}
    closed = CHECKS["error_causes"].model_copy(
        update={"closed": fc.Closed(state="failed", on=date(2027, 1, 9), note="pochi casi")}
    )
    rows = [
        {**fc.evaluate(c, facts, done).as_dict(), "next_due": None}
        for c in (*CHECKS.values(), closed)
        for facts in (_full(), dict.fromkeys(fc.FACTS))
    ]
    page = {"generated_at": "2026-12-29T09:00:00+00:00", "checks": rows}
    # Un campo non dichiarato fermerebbe la pubblicazione del mattino.
    assert filtra(page, *contract.campi(entry), dove="forecast-checks") == page
