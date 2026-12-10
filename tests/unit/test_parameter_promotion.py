"""La policy di promozione dei parametri del laboratorio (#880)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.core import parameter_promotion as pp
from limen.core.models.hazard import HazardType

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
RULE = {"aggregation": "day", "window_days": 2, "decay": 0.5}


def _proposal(**kw: object) -> pp.Proposal:
    base: dict[str, object] = {
        "hazard": "landslide",
        "kind": "alert_rule",
        "params": RULE,
        "gate_outcome": "GO",
        "proposed_at": NOW - timedelta(days=30),
    }
    base.update(kw)
    return pp.Proposal(**base)  # type: ignore[arg-type]  # dizionario di prova eterogeneo


def _evidence(**kw: object) -> pp.ProspectiveEvidence:
    base: dict[str, object] = {
        "events": 40,
        "episodes": 12,
        "lead_recall": 0.30,
        "reference_lead_recall": 0.20,
        "load": 0.09,
        "reference_load": 0.09,
        "measured_from": NOW - timedelta(days=20),
    }
    base.update(kw)
    return pp.ProspectiveEvidence(**base)  # type: ignore[arg-type]


def _decide(proposal: pp.Proposal | None = None, **kw: object) -> pp.Decision:
    args: dict[str, object] = {
        "active_params": None,
        "last_change_at": None,
        "evidence": _evidence(),
        "apply_switch": True,
        "now": NOW,
        "p": pp.policy(),
    }
    args.update(kw)
    return pp.decide(proposal or _proposal(), **args)  # type: ignore[arg-type]


def test_la_policy_dello_yaml_si_legge() -> None:
    p = pp.policy()
    assert set(p.hazards) == {"landslide", "flood", "wildfire"}
    assert p.min_days_between_changes == 7


def test_tutto_superato_attiva() -> None:
    d = _decide()
    assert d.action == "activate"
    assert d.dry_run is False
    assert d.checks == {"gate": True, "cadence": True, "prospective": True}


def test_interruttore_spento_e_in_prova() -> None:
    assert _decide(apply_switch=False).dry_run is True


@pytest.mark.parametrize(
    "params",
    [
        {"aggregation": "sum", "window_days": 2, "decay": 0.5},
        # R35: solo `day` finché il valore aggregato non è salvato e servito.
        {"aggregation": "max", "window_days": 2, "decay": 0.5},
        {"aggregation": "mean", "window_days": 2, "decay": 0.5},
        {"aggregation": "ewma", "window_days": 2, "decay": 0.5},
        {"aggregation": "day", "window_days": 9, "decay": 0.5},
        {"aggregation": "day", "window_days": True, "decay": 0.5},
        {"aggregation": "day", "window_days": 2, "decay": 1.5},
        {"aggregation": "day", "window_days": 2},
        {"aggregation": "day", "window_days": 2, "decay": 0.5, "cutoff": 0.95},
        {"aggregation": "day", "window_days": 2, "decay": 0.5, "cutoff": 0.1},
        {"aggregation": "day", "window_days": 2, "decay": 0.5, "soglia": 0.1},
    ],
)
def test_fuori_dai_limiti_tipizzati_e_rifiutata(params: dict[str, object]) -> None:
    d = _decide(_proposal(params=params))
    assert d.action == "reject"
    assert d.reasons


def test_tipo_non_ammesso_per_il_pericolo_e_rifiutato() -> None:
    assert _decide(_proposal(kind="weights")).action == "reject"
    assert _decide(_proposal(hazard="earthquake")).action == "reject"


def test_uguale_all_attiva_e_rifiutata() -> None:
    assert _decide(active_params=dict(RULE)).action == "reject"


def test_gate_no_go_rifiuta_indeterminato_aspetta() -> None:
    assert _decide(_proposal(gate_outcome="NO_GO")).action == "reject"
    held = _decide(_proposal(gate_outcome="INDETERMINATE"))
    assert held.action == "hold" and "gate" in held.reasons
    assert _decide(_proposal(gate_outcome=None)).action == "hold"


def test_una_modifica_a_settimana_per_pericolo() -> None:
    d = _decide(last_change_at=NOW - timedelta(days=3))
    assert d.action == "hold" and d.reasons == ("cadence",)
    assert _decide(last_change_at=NOW - timedelta(days=8)).action == "activate"


def test_senza_prova_prospettica_non_attiva_mai() -> None:
    d = _decide(evidence=None)
    assert d.action == "hold" and d.reasons == ("prospective",)


def test_la_prova_prima_della_proposta_non_conta() -> None:
    d = _decide(evidence=_evidence(measured_from=NOW - timedelta(days=40)))
    assert d.action == "hold"


def test_poche_notti_non_bastano_contano_gli_episodi() -> None:
    assert _decide(evidence=_evidence(episodes=3)).action == "hold"
    assert _decide(evidence=_evidence(events=5)).action == "hold"


def test_la_prova_prospettica_che_peggiora_rifiuta() -> None:
    assert _decide(evidence=_evidence(load=0.2)).action == "reject"
    assert _decide(evidence=_evidence(lead_recall=0.1)).action == "reject"
    assert _decide(evidence=_evidence(lead_recall=None)).action == "hold"


def test_senza_recall_di_riferimento_non_attiva_mai() -> None:
    """Senza versione attiva il riferimento è la regola di oggi: mancante, si aspetta."""
    d = _decide(evidence=_evidence(reference_lead_recall=None))
    assert d.action == "hold" and d.reasons == ("prospective",)
    assert _decide(evidence=_evidence(lead_recall=0.10, reference_lead_recall=0.25)).action == (
        "reject"
    )


def test_una_chiave_di_pericolo_sbagliata_nello_yaml_non_passa() -> None:
    from pydantic import ValidationError

    data = pp.policy().model_dump(mode="json")
    data["hazards"]["frana"] = data["hazards"].pop("landslide")
    with pytest.raises(ValidationError):
        pp.Policy.model_validate(data)


def test_impronta_canonica() -> None:
    a = pp.params_sha256("alert_rule", {"window_days": 2, "aggregation": "day", "decay": 0.5})
    assert a == pp.params_sha256("alert_rule", RULE)
    assert a != pp.params_sha256("alert_rule", {**RULE, "window_days": 3})


def _health(**kw: object) -> pp.Health:
    base: dict[str, object] = {
        "events": 40,
        "episodes": 12,
        "lead_recall": 0.20,
        "previous_lead_recall": 0.22,
        "load": 0.09,
        "previous_load": 0.09,
        "days": 10,
    }
    base.update(kw)
    return pp.Health(**base)  # type: ignore[arg-type]


def test_rollback_su_carico_sempre_su_recall_solo_con_campione() -> None:
    p = pp.policy()
    assert pp.rollback_reasons(_health(), p) == []
    assert pp.rollback_reasons(_health(load=0.12), p)
    assert pp.rollback_reasons(_health(lead_recall=0.10), p)
    assert pp.rollback_reasons(_health(lead_recall=0.10, episodes=2), p) == []
    assert pp.rollback_reasons(_health(load=0.12, episodes=2), p)


def test_carico_oltre_il_tetto_ma_non_peggio_della_precedente_non_toglie() -> None:
    p = pp.policy()
    # Un temporale sovraccarica entrambe le regole: non è colpa della versione.
    assert pp.rollback_reasons(_health(load=0.12, previous_load=0.12), p) == []
    assert pp.rollback_reasons(_health(load=0.12, previous_load=0.115), p) == []


def test_carico_oltre_il_tetto_e_peggio_della_precedente_toglie() -> None:
    p = pp.policy()
    assert pp.rollback_reasons(_health(load=0.12, previous_load=0.09), p)
    # Senza carico della precedente misurabile vale il solo tetto.
    assert pp.rollback_reasons(_health(load=0.12, previous_load=None), p)


def test_prima_dei_giorni_minimi_non_si_controlla() -> None:
    p = pp.policy()
    few = p.rollback.min_days - 1
    assert pp.rollback_reasons(_health(load=0.5, previous_load=0.0, days=few), p) == []
    assert pp.rollback_reasons(_health(lead_recall=0.0, days=few), p) == []
    assert pp.rollback_reasons(_health(load=0.5, previous_load=0.0, days=p.rollback.min_days), p)


def test_cutoff_dentro_i_limiti_passa_e_opzionale() -> None:
    base = {"aggregation": "day", "window_days": 2, "decay": 0.5}
    lim = pp.policy()
    assert pp.check_limits("alert_rule", base, lim, hazard="landslide") == []
    assert pp.check_limits("alert_rule", {**base, "cutoff": 0.4}, lim, hazard="landslide") == []
    assert pp.check_limits("alert_rule", {**base, "cutoff": 0.95}, lim, hazard="landslide")


@pytest.mark.parametrize("hazard", list(HazardType))
def test_cutoff_mai_sotto_moderato_del_pericolo(hazard: HazardType) -> None:
    """R29: il pavimento del cutoff è letto dallo YAML del pericolo, non copiato."""
    from limen.core.scoring.regional_thresholds import load_hazard_thresholds

    moderate = load_hazard_thresholds(hazard).classes.moderate.lo
    lim = pp.policy()
    assert pp.cutoff_floor(hazard, lim) >= moderate
    base = {"aggregation": "day", "window_days": 1, "decay": 0.5}
    below = {**base, "cutoff": round(moderate - 0.01, 2)}
    assert pp.check_limits("alert_rule", below, lim, hazard=hazard)
    assert pp.check_limits("alert_rule", {**base, "cutoff": moderate}, lim, hazard=hazard) == []


def test_piu_recall_con_carico_oltre_la_tolleranza_aspetta() -> None:
    """R16: la recall in più non vale se arriva con troppe allerte in più del riferimento."""
    tol = pp.policy().prospective.load_tolerance
    assert tol == 0.10
    over = _decide(evidence=_evidence(load=0.09, reference_load=0.09 / (1 + tol) - 0.005))
    assert over.action == "hold" and over.checks["prospective"] is None
    within = _decide(evidence=_evidence(load=0.09, reference_load=0.09 / (1 + tol) + 0.001))
    assert within.action == "activate" and not within.dry_run
    assert _decide(evidence=_evidence(reference_load=None)).action == "hold"


@pytest.mark.parametrize(
    ("kw", "action"),
    [
        (
            {"load": 0.0, "reference_load": 0.0, "lead_recall": 0.0, "reference_lead_recall": 0.0},
            "hold",
        ),
        (
            {
                "load": 0.08,
                "reference_load": 0.09,
                "lead_recall": 0.2,
                "reference_lead_recall": 0.2,
            },
            "activate",
        ),
        (
            {
                "load": 0.09,
                "reference_load": 0.09,
                "lead_recall": 0.2,
                "reference_lead_recall": 0.2,
            },
            "hold",
        ),
        (
            {
                "load": 0.095,
                "reference_load": 0.09,
                "lead_recall": 0.3,
                "reference_lead_recall": 0.2,
            },
            "activate",
        ),
    ],
)
def test_serve_un_guadagno_non_un_pareggio(kw: dict[str, float], action: str) -> None:
    """R18: recall più alta, o la stessa recall con meno carico; il pareggio aspetta."""
    d = _decide(evidence=_evidence(**kw), apply_switch=True)
    assert d.action == action
    if action == "activate":
        assert not d.dry_run
    else:
        assert d.checks["prospective"] is None


def test_la_policy_non_ammette_aggregazioni_oltre_il_giorno() -> None:
    """R35: allargare lo YAML a max/mean/ewma è un errore di caricamento, non un'opzione."""
    from pydantic import ValidationError

    limits = pp.policy().kinds.alert_rule.model_dump()
    assert limits["aggregation"] == ["day"]
    with pytest.raises(ValidationError):
        pp.AlertRuleLimits.model_validate({**limits, "aggregation": ["day", "ewma"]})


def test_i_limiti_per_il_database_sono_quelli_dello_yaml_per_ogni_pericolo() -> None:
    p = pp.policy()
    rows = pp.limit_rows(p)
    lim = p.kinds.alert_rule
    assert {(r.hazard, r.kind) for r in rows} == {
        (h.value, k) for h, hz in p.hazards.items() for k in hz.kinds
    }
    for r in rows:
        if r.key == "aggregation":
            assert (r.value_type, r.choices, r.required) == ("choice", ("day",), True)
        elif r.key == "window_days":
            assert (r.value_type, r.low, r.high, r.required) == (
                "integer",
                lim.window_days.low,
                lim.window_days.high,
                True,
            )
        elif r.key == "decay":
            assert (r.value_type, r.low, r.high) == ("number", lim.decay.low, lim.decay.high)
        else:
            assert r.key == "cutoff"
            assert not r.required
            assert r.low == pp.cutoff_floor(HazardType(r.hazard), p)
            assert r.high == lim.cutoff.high


def test_i_limiti_per_il_database_seguono_lo_yaml_cambiato() -> None:
    p = pp.policy().model_copy(deep=True)
    p.kinds.alert_rule.window_days.high = 3
    p.hazards = {HazardType.LANDSLIDE: p.hazards[HazardType.LANDSLIDE]}
    rows = pp.limit_rows(p)
    assert {r.hazard for r in rows} == {"landslide"}
    assert next(r for r in rows if r.key == "window_days").high == 3


def test_i_limiti_per_il_database_accettano_quello_che_accetta_check_limits() -> None:
    p = pp.policy()
    rows = {(r.hazard, r.key): r for r in pp.limit_rows(p)}
    floor = rows[("landslide", "cutoff")].low
    assert floor is not None
    assert pp.check_limits("alert_rule", {**RULE, "cutoff": floor}, p, hazard="landslide") == []
    assert pp.check_limits("alert_rule", {**RULE, "cutoff": floor - 0.01}, p, hazard="landslide")
