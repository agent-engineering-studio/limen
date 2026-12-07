"""Ricerca vincolata della regola d'allerta (#872): regole causali, vincoli, solo calibrazione."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from limen_ml import optimize as op

from limen.cli import tune_alert_rule as cli
from limen.core import alert_rule_search as ars
from limen.core import benchmark as bm

P = bm.protocollo().model_copy(update={"min_events": 2, "min_subgroup_events": 2})
CAL = [date(2019, 1, 1) + timedelta(days=i) for i in range(60)]


def _ev(istat: str, giorno: date, episodio: str) -> bm.EventoVero:
    return bm.EventoVero(istat, giorno, episodio, "it-liguria", "inverno")


def _rule(agg: str, window: int = 1, decay: float = 0.5) -> dict[str, op.Value]:
    return {"aggregation": agg, "window_days": window, "decay": decay}


# --------------------------------------------------------------------------- regole


def test_le_regole_sono_causali_e_rispettano_il_non_misurato() -> None:
    d = [date(2019, 1, 1) + timedelta(days=i) for i in range(4)]
    serie = {"A": {d[0]: 0.2, d[1]: None, d[2]: 0.8, d[3]: 0.1}}
    assert ars.apply_rule(serie, _rule("day"))["A"] == serie["A"]
    mx = ars.apply_rule(serie, _rule("max", 2))["A"]
    assert mx == {d[0]: 0.2, d[1]: 0.2, d[2]: 0.8, d[3]: 0.8}
    mean = ars.apply_rule(serie, _rule("mean", 2))["A"]
    assert mean[d[3]] == pytest.approx(0.45)
    # Il futuro non entra: il giorno 0 non vede il picco del giorno 2.
    assert ars.apply_rule(serie, _rule("max", 3))["A"][d[0]] == 0.2
    solo_buchi = {"B": {d[0]: None, d[1]: None}}
    assert ars.apply_rule(solo_buchi, _rule("max", 3))["B"] == {d[0]: None, d[1]: None}


def test_la_media_esponenziale_non_attraversa_un_buco_di_date() -> None:
    serie = {"A": {date(2019, 1, 1): 1.0, date(2019, 1, 2): 0.0, date(2019, 1, 10): 0.0}}
    out = ars.apply_rule(serie, _rule("ewma", decay=0.5))["A"]
    assert out[date(2019, 1, 2)] == pytest.approx(0.5)
    assert out[date(2019, 1, 10)] == 0.0


# --------------------------------------------------------------------------- evaluator


def _scenario() -> tuple[bm.Serie, list[bm.EventoVero]]:
    """Venti comuni. Quelli senza evento hanno picchi isolati a 0,6 (un giorno su
    sei); nei due con l'evento il segnale resta a 0,5 per i cinque giorni prima.

    Con la regola di oggi la soglia a carico fisso cade sui picchi e il segnale
    persistente resta sotto; la media su più giorni diluisce i picchi isolati e
    lascia acceso il segnale che dura."""
    serie: dict[str, dict[date, float | None]] = {}
    eventi: list[bm.EventoVero] = []
    for i in range(20):
        c = f"{i:06d}"
        serie[c] = {g: 0.6 if (i * 7 + g.toordinal()) % 6 == 0 else 0.1 for g in CAL}
    for i, giorno in ((0, CAL[30]), (1, CAL[45])):
        c = f"{i:06d}"
        serie[c] = dict.fromkeys(CAL, 0.1)
        for k in range(1, 6):
            serie[c][giorno - timedelta(days=k)] = 0.5
        eventi.append(_ev(c, giorno, f"ep{i}"))
    return serie, eventi


def test_l_evaluator_misura_solo_sulla_calibrazione_e_tiene_i_vincoli() -> None:
    serie, eventi = _scenario()
    evaluate, baseline = ars.make_evaluator(serie, eventi, CAL, P)
    assert baseline.recall_certa is not None
    assert baseline.recall_certa == 0.0
    e = evaluate(_rule("mean", 4))
    assert op.classify(e, ars.OBJECTIVES)[0] == "feasible"
    assert e.objectives["load"] <= P.carico_massimo
    assert e.objectives["recall_certa"] == 1.0


def test_un_campione_piccolo_e_non_valutabile_non_zero() -> None:
    serie, eventi = _scenario()
    p = P.model_copy(update={"min_events": 50})
    evaluate, _ = ars.make_evaluator(serie, eventi, CAL, p)
    status, reason = op.classify(evaluate(_rule("day")), ars.OBJECTIVES)
    assert status == "not_evaluable" and reason is not None and "sample" in reason


def test_senza_giorni_di_calibrazione_la_soglia_non_si_calcola() -> None:
    serie, eventi = _scenario()
    evaluate, baseline = ars.make_evaluator(serie, eventi, [], P)
    assert baseline.cutoff is None
    assert op.classify(evaluate(_rule("max", 2)), ars.OBJECTIVES)[0] == "not_evaluable"


def test_la_ricerca_trova_una_regola_migliore_di_oggi() -> None:
    serie, eventi = _scenario()
    evaluate, baseline = ars.make_evaluator(serie, eventi, CAL, P)
    space = ars.search_config().search_space()
    study = op.run(op.Study(space, ars.OBJECTIVES, "grid", 1), evaluate, space.grid_size())
    best = study.best()
    assert best is not None and baseline.recall_certa is not None
    assert best.objectives["recall_certa"] > baseline.recall_certa
    assert all(t.objectives["load"] <= P.carico_massimo for t in study.feasible())


def test_i_fold_di_episodi_sono_deterministici_e_disgiunti() -> None:
    _, eventi = _scenario()
    folds = ars.episode_folds(eventi * 3, 2)
    assert folds == [{"ep0"}, {"ep1"}]
    serie, _ = _scenario()
    assert ars.fold_recalls(serie, _rule("mean", 4), eventi, CAL, P, folds) == [1.0, 1.0]


def test_lo_yaml_della_ricerca_contiene_il_baseline() -> None:
    space = ars.search_config().search_space()
    assert space.validate(ars.BASELINE) == ars.BASELINE


# --------------------------------------------------------------------------- cli


def test_i_giorni_del_periodo_sigillato_escono_dalla_calibrazione() -> None:
    giorni = [date(2026, 12, 5), date(2026, 12, 6), date(2026, 12, 7), date(2026, 12, 8)]
    kept, cut = cli.calibration_days(giorni, date(2026, 12, 7))
    assert kept == giorni[:2] and cut == 2
    assert cli.calibration_days(giorni, None) == (giorni, 0)
