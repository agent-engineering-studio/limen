"""Ricerca vincolata della regola d'allerta (#872): regole causali, vincoli, solo calibrazione."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from limen_ml import optimize as op

from limen.cli import tune_alert_rule as cli
from limen.core import alert_rule_search as ars
from limen.core import benchmark as bm

P = bm.protocollo().model_copy(
    update={"min_events": 2, "min_episodes": 2, "min_subgroup_events": 2}
)
CAL = [date(2019, 1, 1) + timedelta(days=i) for i in range(60)]


def _ev(istat: str, giorno: date, episodio: str) -> bm.EventoVero:
    return bm.EventoVero(istat, giorno, episodio, "it-liguria", "inverno")


# Lo spazio completo, iniettato: la ricerca di produzione cerca solo `day` (R38), ma la
# meccanica della ricerca si prova su tutte le regole implementate.
FULL_SPACE = op.SearchSpace(
    (
        op.ChoiceParam("aggregation", ("day", "max", "mean", "ewma")),
        op.IntParam("window_days", 1, 5),
        op.FloatParam("decay", 0.1, 0.9, grid_points=5),
    )
)


def _rule(agg: str, window: int = 1, decay: float = 0.5) -> dict[str, op.Value]:
    return {"aggregation": agg, "window_days": window, "decay": decay}


# --------------------------------------------------------------------------- regole


def test_le_regole_sono_causali_e_rispettano_il_non_misurato() -> None:
    d = [date(2019, 1, 1) + timedelta(days=i) for i in range(4)]
    serie = {"A": {d[0]: 0.2, d[1]: None, d[2]: 0.8, d[3]: 0.1}}
    assert ars.apply_rule(serie, _rule("day"))["A"] == serie["A"]
    # Il giorno non misurato resta non misurato: una regola non riempie i buchi.
    mx = ars.apply_rule(serie, _rule("max", 2))["A"]
    assert mx == {d[0]: 0.2, d[1]: None, d[2]: 0.8, d[3]: 0.8}
    mean = ars.apply_rule(serie, _rule("mean", 2))["A"]
    assert mean[d[3]] == pytest.approx(0.45)
    # Il futuro non entra: il giorno 0 non vede il picco del giorno 2.
    assert ars.apply_rule(serie, _rule("max", 3))["A"][d[0]] == 0.2
    solo_buchi = {"B": {d[0]: None, d[1]: None}}
    assert ars.apply_rule(solo_buchi, _rule("max", 3))["B"] == {d[0]: None, d[1]: None}


def test_la_media_esponenziale_non_attraversa_un_buco() -> None:
    serie = {"A": {date(2019, 1, 1): 1.0, date(2019, 1, 2): 0.0, date(2019, 1, 10): 0.0}}
    out = ars.apply_rule(serie, _rule("ewma", decay=0.5))["A"]
    assert out[date(2019, 1, 2)] == pytest.approx(0.5)
    assert out[date(2019, 1, 10)] == 0.0
    # Settimane non misurate non portano avanti l'ultimo punteggio.
    d = [date(2019, 2, 1) + timedelta(days=i) for i in range(10)]
    lungo = {"B": {g: (0.9 if i == 0 else 0.2 if i == 9 else None) for i, g in enumerate(d)}}
    out = ars.apply_rule(lungo, _rule("ewma", decay=0.5))["B"]
    assert all(out[g] is None for g in d[1:9])
    assert out[d[9]] == 0.2


def test_la_normalizzazione_toglie_i_parametri_inerti() -> None:
    assert ars.normalize(_rule("day", 4, 0.3)) == ars.normalize(_rule("day", 1, 0.7))
    assert ars.normalize(_rule("max", 3, 0.3)) == ars.normalize(_rule("max", 3, 0.9))
    assert ars.normalize(_rule("ewma", 2, 0.3)) != ars.normalize(_rule("ewma", 2, 0.4))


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
    assert baseline.lead_recall is not None
    assert baseline.lead_recall == 0.0
    e = evaluate(_rule("mean", 4))
    assert op.classify(e, ars.OBJECTIVES)[0] == "feasible"
    assert e.objectives["load"] <= P.carico_massimo
    assert e.objectives["lead_recall"] == 1.0


def test_un_campione_piccolo_e_non_valutabile_non_zero() -> None:
    serie, eventi = _scenario()
    p = P.model_copy(update={"min_events": 2, "min_episodes": 3})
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
    space = FULL_SPACE
    study = op.run(op.Study(space, ars.OBJECTIVES, "grid", 1), evaluate, space.grid_size())
    best = study.best()
    assert best is not None and baseline.lead_recall is not None
    assert best.objectives["lead_recall"] > baseline.lead_recall
    assert all(t.objectives["load"] <= P.carico_massimo for t in study.feasible())


def test_i_fold_di_episodi_sono_deterministici_e_disgiunti() -> None:
    _, eventi = _scenario()
    folds = ars.episode_folds(eventi * 3, 2)
    assert folds == [{"ep0"}, {"ep1"}]
    serie, _ = _scenario()
    assert ars.fold_recalls(serie, _rule("mean", 4), eventi, CAL, P, folds) == [1.0, 1.0]


def test_lo_yaml_della_ricerca_contiene_il_baseline() -> None:
    space = ars.search_config().search_space()
    searched = {p.name: ars.BASELINE[p.name] for p in space.params}
    assert ars.complete(space.validate(searched)) == ars.BASELINE
    assert FULL_SPACE.validate(ars.BASELINE) == ars.BASELINE


def test_la_ricerca_di_produzione_misura_la_regola_di_oggi() -> None:
    # Con la sola `day` ogni candidato è la regola di oggi: la ricerca misura
    # quella e la soglia calibrata dal carico, senza sprecare il budget.
    serie, eventi = _scenario()
    evaluate, baseline = ars.make_evaluator(serie, eventi, CAL, P)
    space = ars.search_config().search_space()
    assert "aggregation" not in {p.name for p in space.params}
    study = op.run(op.Study(space, ars.OBJECTIVES, "grid", 1), evaluate, space.grid_size())
    rules = {tuple(sorted(ars.normalize(ars.complete(t.candidate)).items())) for t in study.trials}
    assert rules == {tuple(sorted(ars.normalize(ars.BASELINE).items()))}
    assert baseline.lead_recall is not None


def test_la_ricerca_di_produzione_cerca_solo_le_aggregazioni_pubbliche() -> None:
    from limen.core.parameter_promotion import PUBLIC_AGGREGATIONS

    assert set(ars.search_config().space["aggregation"]) <= PUBLIC_AGGREGATIONS
    cfg = ars.search_config().model_dump()
    cfg["space"]["aggregation"] = ["day", "max"]
    with pytest.raises(ValueError, match="non cercabile"):
        ars.SearchConfig.model_validate(cfg)


# --------------------------------------------------------------------------- cli


def test_i_giorni_del_periodo_sigillato_escono_dalla_calibrazione() -> None:
    giorni = [date(2026, 12, 5), date(2026, 12, 6), date(2026, 12, 7), date(2026, 12, 8)]
    kept, cut = cli.calibration_days(giorni, date(2026, 12, 7))
    assert kept == giorni[:2] and cut == 2
    assert cli.calibration_days(giorni, None) == (giorni, 0)


def test_il_gate_sulla_prova_e_appaiato_e_usa_il_protocollo() -> None:
    serie, eventi = _scenario()
    cal, test = CAL[:25], CAL[25:]
    out = ars.gate_on_test(serie, _rule("mean", 4), eventi, cal, test, 0.5, P)
    assert out["outcome"] in {"GO", "NO_GO", "INDETERMINATE"}
    assert set(out["checks"]) == {
        "calibrated_cutoff",
        "test_load",
        "sample",
        "non_regression",
        "improvement",
        "subgroups",
    }
    assert out["lead_recall_rule"]["stima"] == 1.0
    assert out["lead_recall_today"]["stima"] == 0.0
    # La soglia con cui il gate ha letto la regola, calibrata sui soli giorni di calibrazione.
    rule_cut = bm.soglia_calibrata(ars.apply_rule(serie, _rule("mean", 4)), cal, P.carico_massimo)
    assert rule_cut is not None and out["cutoff_rule"] == rule_cut.cutoff
    same = ars.gate_on_test(serie, ars.BASELINE, eventi, cal, test, 0.5, P)
    assert same["difference"]["stima"] == 0.0
    assert same["checks"]["improvement"] is False


def test_la_proposta_canonica_non_porta_parametri_inerti() -> None:
    # Una `day` estratta con finestra e peso a caso si propone come la regola di oggi.
    assert ars.canonical({"window_days": 4, "decay": 0.3}) == ars.BASELINE
    assert ars.canonical(_rule("day", 4, 0.3)) == ars.BASELINE
    # I parametri letti restano; gli altri tornano quelli di oggi.
    assert ars.canonical(_rule("max", 3, 0.9)) == {**ars.BASELINE, **_rule("max", 3, 0.5)}
    assert ars.canonical(_rule("ewma", 4, 0.3)) == {**ars.BASELINE, **_rule("ewma", 1, 0.3)}
