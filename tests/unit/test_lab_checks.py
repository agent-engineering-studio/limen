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

    async def _nessun_controllo(_: date) -> list[esperimenti_repo.Nuova]:
        return []

    monkeypatch.setattr(cli_lab.forecast_checks_repo, "due_runs", _nessun_controllo)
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
    assert ckpt.parametri["LIMEN_PRODUCTION_CHECK_WINDOW"] == "short_891"
    ufficiale = corse["#712 Cancello frane v1.1 · finestra ufficiale"]
    assert ufficiale.parametri["LIMEN_PRODUCTION_CHECK_WINDOW"] == "official_712"
    assert ufficiale.not_before == ckpt.not_before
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


def _sintesi(presi: int, mancati: int, ambigui: int = 0) -> lc.AnticipatedSummary:
    return lc.AnticipatedSummary(presi, mancati, ambigui, 0, 0)


def _carico(num: int, comuni: int, giorni: int) -> lc.LoadCount:
    d = tuple(date(2026, 12, 1) + timedelta(days=i) for i in range(giorni))
    return lc.LoadCount(24, num, comuni * giorni, d)


@pytest.mark.parametrize(
    ("presi", "mancati", "ambigui", "num", "comuni", "giorni", "esito"),
    [
        (9, 1, 0, 35, 100, 7, "GO"),
        (7, 3, 0, 35, 100, 7, "NO-GO"),
        (9, 1, 0, 140, 100, 7, "NO-GO"),
        (1, 1, 0, 140, 100, 7, "NO-GO"),
        (1, 1, 0, 35, 100, 7, "inconclusive"),
        (9, 1, 0, 0, 100, 0, "inconclusive"),
        (9, 1, 0, 10, 100, 2, "inconclusive"),
        # Gli ambigui possono spostare la quota da 7/10 a 9/10: inconcludente.
        (7, 1, 2, 35, 100, 7, "inconclusive"),
        # Anche con tutti gli ambigui presi resta sotto l'80 %: NO-GO.
        (5, 4, 1, 35, 100, 7, "NO-GO"),
        # Anche con tutti gli ambigui mancati supera l'80 %: GO.
        (17, 2, 1, 35, 100, 7, "GO"),
    ],
)
def test_production_outcome(
    presi: int, mancati: int, ambigui: int, num: int, comuni: int, giorni: int, esito: str
) -> None:
    criteri = [
        lc.load_criterion(_carico(num, comuni, giorni), _P),
        lc.anticipated_criterion(_sintesi(presi, mancati, ambigui), _P),
    ]
    v = lc.production_outcome(criteri)
    assert v.outcome == esito
    assert bool(v.reasons) == (esito != "GO")


def test_exact_counts_not_rounded_shares() -> None:
    # 79,99 % non è l'80 %: il confronto è sui conti, non su una quota arrotondata.
    assert lc.anticipated_criterion(_sintesi(7999, 2001), _P).outcome == "NO-GO"
    assert lc.anticipated_criterion(_sintesi(8, 2), _P).outcome == "GO"
    # Il carico al 10,01 % è oltre il tetto.
    assert (
        lc.load_criterion(lc.LoadCount(24, 1001, 10000, (date(2026, 12, 1),) * 3), _P).outcome
        == "NO-GO"
    )


def test_outage_rule() -> None:
    regola = _P.outage["landslide"]
    corsa = lc.ForecastRun(1, _ORA, _ORA, "ok", rows=321_288, neutral_rows=321_288)
    assert lc.is_outage(corsa, regola)
    assert not lc.is_outage(replace(corsa, neutral_rows=10), regola)
    assert not lc.is_outage(replace(corsa, rows=0, neutral_rows=0), regola)
    assert not lc.is_outage(corsa, None)


def _coppia(slug: str, istat: str, esito: str, ore: float | None) -> lc.PairEvidence:
    return lc.PairEvidence(slug, istat, esito, ore)


def test_pairs_count_each_comune_once_with_its_own_lead() -> None:
    coppie = [
        # Un evento su due comuni: preso in uno, mancato nell'altro.
        _coppia("e1", "A", "anticipata", 30.0),
        _coppia("e1", "B", "mancata", None),
        # Lo stesso comune, due eventi discordi: ambiguo.
        _coppia("e2", "C", "anticipata", 10.0),
        _coppia("e3", "C", "mancata", None),
        # Oltre la finestra di 72 h non è preso.
        _coppia("e4", "D", "anticipata", 72.5),
        # Anticipata senza un anticipo misurabile: né presa né mancata.
        _coppia("e5", "E", "anticipata", None),
        _coppia("e6", "F", "non_verificabile", None),
        # Contemporanea: sopra il fondo solo all'ora dell'evento, mancata.
        _coppia("e7", "G", "contemporanea", None),
    ]
    stati = {c.istat_code: c.status for c in lc.comune_summaries(coppie, 72)}
    assert stati == {
        "A": "hit",
        "B": "miss",
        "C": "ambiguous",
        "D": "miss",
        "E": "unverifiable",
        "F": "unverifiable",
        "G": "miss",
    }
    a = lc.anticipated_summary(lc.comune_summaries(coppie, 72), unattributable_events=2)
    assert (a.hits, a.misses, a.ambiguous, a.unverifiable_comuni) == (1, 3, 1, 2)
    assert a.denominator == 5
    assert a.share == 0.25
    assert (a.low, a.high) == (0.2, 0.4)
    assert a.unattributable_events == 2


def test_load_on_a_day_subset() -> None:
    per_giorno = {date(2026, 12, 1): 10, date(2026, 12, 2): 30, date(2026, 12, 3): 0}
    tutto = lc.load_on(100, per_giorno, 24)
    assert (tutto.numerator, tutto.denominator, len(tutto.days)) == (40, 300, 3)
    # Un giorno non valutato richiesto resta fuori dal denominatore.
    parte = lc.load_on(100, per_giorno, 48, [date(2026, 12, 2), date(2026, 12, 9)])
    assert (parte.numerator, parte.denominator, parte.days) == (30, 100, (date(2026, 12, 2),))
    assert parte.as_dict()["horizon"] == "+48h"
    assert lc.load_on(100, {}, 0).as_dict() == {
        "horizon": "all",
        "numerator": 0,
        "denominator": 0,
        "days": 0,
        "share": None,
    }


def test_faulty_run_is_matched_within_tolerance() -> None:
    f = _P.faulty_runs[0]
    assert f.started_at == datetime(2026, 12, 4, 8, 20, tzinfo=UTC)
    assert lc.matches_faulty(datetime(2026, 12, 4, 8, 24, tzinfo=UTC), f)
    assert not lc.matches_faulty(datetime(2026, 12, 4, 14, 20, tzinfo=UTC), f)


def test_named_windows_are_distinct() -> None:
    w = _P.windows
    assert w["official_712"].start == datetime(2026, 11, 27, 14, tzinfo=UTC)
    assert w["official_712"].end == datetime(2026, 12, 11, 14, tzinfo=UTC)
    assert w["official_712"].full_days == (date(2026, 11, 28), date(2026, 12, 10))
    assert w["short_891"].start == datetime(2026, 12, 5, tzinfo=UTC)
    assert w["short_891"].end == w["official_712"].end
    # Lo spazio del laboratorio accetta esattamente le finestre della configurazione.
    spazio = valida("production-check", {"LIMEN_PRODUCTION_CHECK_WINDOW": "official_712"}, [])
    assert spazio
    for nome in w:
        valida("production-check", {"LIMEN_PRODUCTION_CHECK_WINDOW": nome}, [])
    with pytest.raises(ValueError):
        valida("production-check", {"LIMEN_PRODUCTION_CHECK_WINDOW": "altra"}, [])


def test_default_window_is_seven_full_rome_days() -> None:
    inizio, fine = lc.default_window(_ORA, 7)
    giorni = lc.window_days(inizio, fine)
    assert giorni[0] == date(2026, 12, 2)
    assert giorni[-1] == date(2026, 12, 8)
    assert len(giorni) == 7


def test_window_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_PRODUCTION_CHECK_FROM", "2026-12-05T00:00Z")
    monkeypatch.setenv("LIMEN_PRODUCTION_CHECK_TO", "2026-12-11T14:00Z")
    inizio, fine, nome = production_check.window_from_env(_ORA, _P)
    assert nome is None
    assert (inizio, fine) == (
        datetime(2026, 12, 5, tzinfo=UTC),
        datetime(2026, 12, 11, 14, tzinfo=UTC),
    )
    assert lc.window_days(inizio, fine)[-1] == date(2026, 12, 11)
    monkeypatch.setenv("LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS", "7, 3,7")
    assert production_check.excluded_from_env() == [3, 7]
    # La finestra con nome vince sulle date.
    monkeypatch.setenv("LIMEN_PRODUCTION_CHECK_WINDOW", "official_712")
    assert production_check.window_from_env(_ORA, _P) == (
        datetime(2026, 11, 27, 14, tzinfo=UTC),
        datetime(2026, 12, 11, 14, tzinfo=UTC),
        "official_712",
    )


def _giorni(dal: date, n: int, valore: int) -> dict[date, int]:
    return {dal + timedelta(days=i): valore for i in range(n)}


def test_production_measure_and_report() -> None:
    inizio, fine = datetime(2026, 12, 4, 23, tzinfo=UTC), datetime(2026, 12, 7, 23, tzinfo=UTC)
    d5, d7 = date(2026, 12, 5), date(2026, 12, 7)
    # Il 6/12 non è valutato a nessun orizzonte: la corsa 99 è uscita.
    gate = {
        0: {d5: 20, d7: 20},
        24: {d5: 4, d7: 4},
        48: {d5: 10, d7: 12},
        72: {d5: 15, d7: 15},
    }
    con_guasta = {
        0: {d5: 90, date(2026, 12, 6): 90, d7: 20},
        24: {d5: 4, d7: 4},
        48: {d5: 60, d7: 12},
        72: {d5: 15, d7: 15},
    }
    cieca = lc.ForecastRun(99, datetime(2026, 12, 4, 8, 20, tzinfo=UTC), None, "ok", 10, 10)
    coppie = [_coppia(f"e{i}", f"0{i}", "anticipata", 20.0) for i in range(6)]
    coppie.append(_coppia("x", "09", "non_verificabile", None))
    allerte = [
        lc.AlertDay(date(2026, 12, 11), 100, 9, 50),
        lc.AlertDay(date(2026, 12, 12), 100, 5, 30),
        lc.AlertDay(date(2026, 12, 13), 100, 4, 20),
        lc.AlertDay(date(2026, 12, 14), 100, 6, 25),
    ]
    m = production_check.measure(
        hazard=HazardType.LANDSLIDE,
        start=inizio,
        end=fine,
        pairs=coppie,
        unattributable=["senza-comune"],
        comuni=100,
        load_gate=gate,
        load_with_faulty=con_guasta,
        runs=[cieca],
        excluded={99: "emissione guasta"},
        faulty={99: "Open-Meteo spento"},
        alert_days=allerte,
        alert_start_day=date(2026, 12, 12),
        cfg=_P,
        window_name="short_891",
    )
    a = m["anticipated"]
    assert a["comuni_anticipated"] == 6
    assert a["events_unverifiable"] == 1
    assert a["events_unattributable"] == ["senza-comune"]
    assert m["load"]["all_horizons"] == {
        "horizon": "all",
        "numerator": 40,
        "denominator": 200,
        "days": 2,
        "share": 0.2,
    }
    assert m["load"]["plus24"]["share"] == 0.04
    assert [x["horizon"] for x in m["load"]["horizons"]] == ["all", "+24h", "+48h", "+72h"]
    assert m["load"]["horizons"][2]["numerator"] == 22
    # Stesse date con e senza la corsa: il 6/12 esiste solo con la corsa, resta fuori.
    s48 = m["sensitivity"]["horizons"][2]
    assert s48["same_days"] == ["2026-12-05", "2026-12-07"]
    assert (s48["without_faulty"]["numerator"], s48["with_faulty"]["numerator"]) == (22, 72)
    tutti = m["sensitivity"]["horizons"][0]
    assert tutti["same_days"] == ["2026-12-05", "2026-12-07"]
    assert tutti["with_faulty"]["numerator"] == 110
    # Due giorni misurati su tre: sotto `min_days` il carico non decide.
    assert m["outcome"] == "inconclusive"
    assert m["window"]["name"] == "short_891"
    cov = m["coverage"]
    assert cov["days_in_window"] == 3
    assert cov["days_evaluated"] == 2
    assert cov["days_excluded"][0]["day"] == "2026-12-06"
    assert "corsa 99" in cov["days_excluded"][0]["reason"]
    # Il giorno parziale prima della prova (11/12) resta fuori.
    al = m["alert_level"]
    assert al["days"] == 3
    assert al["measured"] == 300
    assert al["comune_alerts"] == 15
    assert al["recommendation"] == "comune"
    assert al["first_round_notifications"] == 6
    assert al["authorised_change"] is False
    ev = m["evidence"]
    assert ev["outcome"] == "inconclusive"
    assert ev["counts"]["load_horizon"] == "plus24"
    assert {"kind": "event", "slug": "senza-comune", "reason": "senza codice ISTAT"} in ev[
        "exclusions"
    ]
    # Il decisore AI legge il gate dalle metriche: inconcludente non è un GO.
    assert lab_review.declares_gate(m)
    assert lab_review.gate_readings(m) == {"indeterminate"}
    testo = production_check.report_body(m)
    assert "inconcludente" in testo
    assert "corsa 99" in testo
    assert "ALERT__LEVEL" in testo
    assert "finestra breve del job #891" in testo
    assert "+72h" in testo
    assert "senza la corsa" in testo


@pytest.mark.parametrize(
    ("hazard", "gated"),
    [(HazardType.LANDSLIDE, True), (HazardType.FLOOD, False), (HazardType.WILDFIRE, False)],
)
def test_production_gate_only_where_it_exists(hazard: HazardType, gated: bool) -> None:
    # Il cancello 80 %/10 % è quello di #712, delle frane: alluvioni e incendi
    # sono misure pure, e il decisore AI non dà GO/NO-GO su di loro.
    giorni = {h: _giorni(date(2026, 12, 1), 5, 4) for h in lc.HORIZONS}
    m = production_check.measure(
        hazard=hazard,
        start=datetime(2026, 11, 30, 23, tzinfo=UTC),
        end=datetime(2026, 12, 5, 23, tzinfo=UTC),
        pairs=[_coppia(f"e{i}", f"0{i}", "anticipata", 20.0) for i in range(6)],
        unattributable=[],
        comuni=100,
        load_gate=giorni,
        load_with_faulty=None,
        runs=[],
        excluded={},
        faulty={},
        alert_days=None,
        alert_start_day=None,
        cfg=_P,
    )
    assert m["outcome"] == "GO"
    assert ("gate" in m) is gated
    assert lab_review.declares_gate(m) is gated
    assert m["anticipated"]["share"] == 1.0
    testo = production_check.report_body(m)
    assert ("Misura pura" in testo) is not gated


def test_the_shipped_gate_belongs_to_landslide_and_is_required() -> None:
    assert _P.gate.hazards == ("landslide",)
    g = _P.gate.model_dump(exclude={"hazards"})
    with pytest.raises(ValueError, match="hazards"):
        lc.ProductionGate.model_validate(g)


def _measure_with(pairs: list[Any], days: int) -> dict[str, Any]:
    giorni = {h: _giorni(date(2026, 12, 1), days, 4) for h in lc.HORIZONS}
    return production_check.measure(
        hazard=HazardType.LANDSLIDE,
        start=datetime(2026, 11, 30, 23, tzinfo=UTC),
        end=datetime(2026, 12, 5, 23, tzinfo=UTC),
        pairs=pairs,
        unattributable=[],
        comuni=100,
        load_gate=giorni,
        load_with_faulty=None,
        runs=[],
        excluded={},
        faulty={},
        alert_days=None,
        alert_start_day=None,
        cfg=_P,
    )


def test_gated_shares_are_none_where_the_check_is_inconclusive() -> None:
    from limen.core import lab_objectives as lo

    def stage_of(m: dict[str, Any]) -> lo.StageProgress:
        run = lo.Run(
            1,
            "landslide",
            "production-check",
            {"LIMEN_PRODUCTION_CHECK_HAZARD": "landslide"},
            [],
            m,
            datetime(2026, 12, 6, tzinfo=UTC),
        )
        [p] = [
            x for x in lo.progress([run], date(2026, 12, 10)) if x.objective.id == "landslide_712"
        ]
        return p.stages[0]

    # Un comune su uno: la quota grezza è 100 %, il controllo non sa giudicare.
    one = _measure_with([_coppia("e0", "01", "anticipata", 20.0)], 5)
    assert one["anticipated"]["share"] == 1.0
    assert one["anticipated"]["share_gated"] is None
    assert stage_of(one).status == "not_measured"
    # 9 presi, 1 mancato, 50 ambigui: 90 % sui certi, ma gli ambigui stanno a cavallo.
    pairs = [_coppia(f"h{i}", f"1{i:02d}", "anticipata", 20.0) for i in range(9)]
    pairs.append(_coppia("m", "200", "mancata", None))
    for i in range(50):
        # Lo stesso comune, due eventi discordi: ambiguo.
        pairs += [
            _coppia(f"a{i}", f"3{i:02d}", "anticipata", 20.0),
            _coppia(f"b{i}", f"3{i:02d}", "mancata", None),
        ]
    amb = _measure_with(pairs, 5)
    assert amb["anticipated"]["share"] == 0.9
    assert amb["anticipated"]["comuni_ambiguous"] == 50
    assert amb["anticipated"]["share_gated"] is None
    assert stage_of(amb).status != "reached"
    # Pochi giorni di carico: il carico non decide, quindi non si legge.
    few = _measure_with([_coppia(f"e{i}", f"0{i}", "anticipata", 20.0) for i in range(6)], 2)
    assert few["load"]["plus24"]["share"] == 0.04
    assert few["load"]["plus24"]["share_gated"] is None
    ok = _measure_with([_coppia(f"e{i}", f"0{i}", "anticipata", 20.0) for i in range(6)], 5)
    assert ok["anticipated"]["share_gated"] == 1.0
    assert ok["load"]["plus24"]["share_gated"] == 0.04
    assert stage_of(ok).status == "reached"


def test_full_civil_days_shown_near_the_ceiling() -> None:
    w = _P.windows["official_712"]
    # 10 % esatto sui giorni valutati: dentro il margine, si mostrano i giorni interi.
    gate = {h: _giorni(date(2026, 11, 27), 15, 10) for h in lc.HORIZONS}
    m = production_check.measure(
        hazard=HazardType.LANDSLIDE,
        start=w.start,
        end=w.end,
        pairs=[],
        unattributable=[],
        comuni=100,
        load_gate=gate,
        load_with_faulty=None,
        runs=[],
        excluded={},
        faulty={},
        alert_days=None,
        alert_start_day=None,
        cfg=_P,
        window_name="official_712",
    )
    fd = m["full_days"]
    assert (fd["from"], fd["to"], fd["days_in_range"]) == ("2026-11-28", "2026-12-10", 13)
    assert fd["horizons"][1]["days"] == 13
    assert m["sensitivity"] is None
    assert "alert_level" not in m
    assert "Giorni civili interi" in production_check.report_body(m)


def test_alert_start_day_skips_the_partial_day() -> None:
    assert production_check.alert_start_day(None) is None
    # 23:30 UTC dell'11/12 è già il 12/12 a Roma: il primo giorno intero è il 13.
    assert production_check.alert_start_day(datetime(2026, 12, 11, 23, 30, tzinfo=UTC)) == date(
        2026, 12, 13
    )


def test_alert_level_needs_enough_measured_days() -> None:
    giorni = [lc.AlertDay(date(2026, 12, 12), 100, 5, 30), lc.AlertDay(date(2026, 12, 13), 0, 0, 0)]
    al = lc.alert_level_summary(giorni, None, _P)
    assert al["days"] == 1
    assert al["status"] == "inconclusive"
    assert al["recommendation"] == "non misurato"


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
