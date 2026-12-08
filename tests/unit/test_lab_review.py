"""La checklist del revisore scientifico del laboratorio (#877): una regola alla volta."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any

import pytest
from limen_agents.llm.stub import StubChatClient

from limen.cli import lab_review as cli
from limen.core import lab_review as lr

_NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
_CL = lr.checklist()

_BACKTEST_METRICS: dict[str, Any] = {
    "per_cella": {
        "eventi": 40,
        "hit_rate": 0.8,
        "quota_celle_in_allerta": 0.04,
        "far": 0.6,
    },
    "per_comune": {
        "eventi": 20,
        "colti_carico": 19,
        "carico_effettivo": 0.08,
        "obiettivo": 0.9,
        "carico_massimo": 0.1,
    },
}

_BASE = lr.Material(
    experiment_id=7,
    name="C9 Liguria",
    command="backtest",
    hazard="landslide",
    state="finito",
    parameters={"LIMEN_BACKTEST_AOI": "it-liguria"},
    metrics=_BACKTEST_METRICS,
    fingerprint="ab" * 32,
    attempt=1,
    attempt_commit="1234abcd",
    attempt_fingerprint="cd" * 32,
    attempt_fingerprint_inputs={
        "code": {"commit": "1234abcd"},
        "data": {"catalogue": "cat1", "dataset_versions": {"ispra/iffi": "v1"}},
    },
    exposures=(lr.Exposure(1, None, False, date(2024, 1, 1), date(2024, 12, 31)),),
)


def _item(m: lr.Material, rid: str, decision: str | None = None) -> dict[str, Any]:
    doc = lr.review(m, decision=decision, now=_NOW)
    return next(i for i in doc["items"] if i["id"] == rid)


# --- la checklist --------------------------------------------------------------


def test_la_checklist_del_pacchetto_ha_tutte_le_regole() -> None:
    assert set(_CL.rules) == set(lr.RULE_IDS) == set(lr.RULES)
    assert _CL.rules["provenance"].blocking
    assert not _CL.rules["truth_independence"].blocking


def test_una_checklist_senza_una_regola_o_con_un_comando_ignoto_non_si_carica() -> None:
    import yaml

    raw = yaml.safe_load(lr._checklist_text())
    del raw["rules"]["base_rate"]
    with pytest.raises(ValueError, match="mancanti"):
        lr.read_checklist(yaml.safe_dump(raw))
    raw = yaml.safe_load(lr._checklist_text())
    raw["rules"]["alert_load"]["commands"] = ["rm"]
    with pytest.raises(ValueError, match="non del laboratorio"):
        lr.read_checklist(yaml.safe_dump(raw))


# --- base_rate -----------------------------------------------------------------


def test_base_rate_passa_con_hit_rate_e_quota_di_allerta() -> None:
    item = _item(_BASE, "base_rate")
    assert item["status"] == "pass"
    assert "metriche.per_cella.hit_rate=0.8" in item["evidence"]
    assert "metriche.per_cella.quota_celle_in_allerta=0.04" in item["evidence"]


def test_base_rate_fallisce_con_il_solo_hit_rate() -> None:
    m = replace(_BASE, metrics={"per_cella": {"hit_rate": 0.8, "base_rate": None}})
    item = _item(m, "base_rate")
    assert item["status"] == "fail" and item["blocking"]


def test_base_rate_non_si_applica_senza_un_tasso_di_successo() -> None:
    m = replace(_BASE, metrics={"conteggi": {"fonti": 3}})
    assert _item(m, "base_rate")["status"] == "not_applicable"


# --- split_declared ------------------------------------------------------------


def test_split_non_si_applica_a_un_backtest() -> None:
    assert _item(_BASE, "split_declared")["status"] == "not_applicable"


def test_split_del_benchmark_dalle_metriche_di_calibrazione() -> None:
    m = replace(_BASE, command="benchmark", metrics={"motori": {"v1": {"soglia_calibrata": 0.4}}})
    assert _item(m, "split_declared")["status"] == "pass"
    m = replace(_BASE, command="benchmark", metrics={"motori": {"v1": {"a_carico": {}}}})
    item = _item(m, "split_declared")
    assert item["status"] == "fail" and item["blocking"]


def test_split_di_misura_dagli_anni_di_stima_e_verifica() -> None:
    m = replace(
        _BASE, command="misura", metrics={}, arguments=("--estimate", "2021-2023", "--verify=2024")
    )
    item = _item(m, "split_declared")
    assert item["status"] == "pass"
    assert item["evidence"] == ["argomenti --estimate=2021-2023", "argomenti --verify=2024"]


# --- sealed_period -------------------------------------------------------------


def test_sigillo_intatto_passa() -> None:
    assert _item(_BASE, "sealed_period")["status"] == "pass"


def test_sigillo_letto_da_un_report_senza_tarare_passa() -> None:
    m = replace(_BASE, exposures=(lr.Exposure(1, 3, False, None, date(2026, 12, 1)),))
    item = _item(m, "sealed_period")
    assert item["status"] == "pass" and "senza tarare" in item["evidence"][0]


def test_tentativo_finale_sul_sigillo_fallisce() -> None:
    m = replace(_BASE, exposures=(lr.Exposure(2, 3, True, date(2026, 1, 1), date(2026, 6, 1)),))
    item = _item(m, "sealed_period")
    assert item["status"] == "fail" and item["blocking"] and "holdout 3" in item["note"]


def test_senza_esposizioni_registrate_fallisce() -> None:
    assert _item(replace(_BASE, exposures=()), "sealed_period")["status"] == "fail"


# --- sample_and_intervals -------------------------------------------------------


def test_numerosita_senza_intervalli_fallisce_senza_bloccare() -> None:
    item = _item(_BASE, "sample_and_intervals")
    assert item["status"] == "fail" and not item["blocking"]
    assert item["note"] == "mancano: intervalli"


def test_numerosita_e_intervalli_del_benchmark_passano() -> None:
    m = replace(
        _BASE,
        command="benchmark",
        metrics={
            "motori": {
                "v1": {
                    "budget_calibrazione": {"comuni_giorno_misurati": 900},
                    "recall_a_carico": {"stima": 0.5, "basso": 0.3, "alto": 0.7},
                }
            }
        },
    )
    item = _item(m, "sample_and_intervals")
    assert item["status"] == "pass"
    assert "metriche.motori.v1.recall_a_carico=[0.3, 0.7]" in item["evidence"]


def test_un_intervallo_con_un_estremo_nullo_non_conta() -> None:
    m = replace(
        _BASE,
        command="benchmark",
        metrics={"n": 30, "differenza": {"stima": None, "basso": None, "alto": 0.1}},
    )
    assert _item(m, "sample_and_intervals")["status"] == "fail"


def test_numerosita_non_si_applica_alla_skill_della_pioggia() -> None:
    m = replace(_BASE, command="weather-skill")
    assert _item(m, "sample_and_intervals")["status"] == "not_applicable"


# --- truth_independence --------------------------------------------------------


def test_verita_indipendente_dal_parametro() -> None:
    m = replace(_BASE, parameters={**_BASE.parameters, "LIMEN_TRUTH_INDEPENDENT_ONLY": "1"})
    assert _item(m, "truth_independence")["status"] == "pass"
    m = replace(_BASE, parameters={**_BASE.parameters, "LIMEN_TRUTH_INDEPENDENT_ONLY": "0"})
    assert _item(m, "truth_independence")["status"] == "fail"


def test_verita_indipendente_dalle_metriche() -> None:
    m = replace(_BASE, metrics={"filtri_verita": {"independent_only": True}})
    item = _item(m, "truth_independence")
    assert item["status"] == "pass"
    assert item["evidence"] == ["metriche.filtri_verita.independent_only=true"]


def test_verita_non_dichiarata_fallisce_senza_bloccare() -> None:
    item = _item(_BASE, "truth_independence")
    assert item["status"] == "fail" and not item["blocking"] and "#874" in item["note"]


def test_verita_non_si_applica_alla_skill_della_pioggia() -> None:
    m = replace(_BASE, command="weather-skill")
    assert _item(m, "truth_independence")["status"] == "not_applicable"


# --- provenance ----------------------------------------------------------------


def test_provenienza_completa_passa() -> None:
    item = _item(_BASE, "provenance")
    assert item["status"] == "pass"
    assert item["evidence"][0] == f"fingerprint={'cd' * 6}"
    assert "commit=1234abcd" in item["evidence"]


def test_provenienza_senza_impronta_ne_dati_fallisce() -> None:
    m = replace(
        _BASE,
        fingerprint=None,
        attempt_fingerprint=None,
        attempt_fingerprint_inputs=None,
        fingerprint_inputs=None,
    )
    item = _item(m, "provenance")
    assert item["status"] == "fail" and item["blocking"]
    assert item["note"] == "mancano: impronta, istantanea dei dati"


def test_provenienza_con_commit_sporco_fallisce() -> None:
    m = replace(_BASE, attempt_commit="1234abcd+modifiche")
    item = _item(m, "provenance")
    assert item["status"] == "fail" and "modifiche" in item["note"]


def test_provenienza_dal_report_quando_il_tentativo_non_ha_commit() -> None:
    m = replace(
        _BASE,
        attempt_commit=None,
        attempt_fingerprint_inputs={"data": {"catalogue": "c"}},
        provenance={"commit": "feed"},
    )
    item = _item(m, "provenance")
    assert item["status"] == "pass" and "commit=feed" in item["evidence"]


# --- alert_load ----------------------------------------------------------------


def test_carico_dichiarato_passa() -> None:
    item = _item(_BASE, "alert_load")
    assert item["status"] == "pass"
    assert "metriche.per_comune.carico_effettivo=0.08" in item["evidence"]


def test_carico_assente_fallisce() -> None:
    m = replace(_BASE, metrics={"per_cella": {"hit_rate": 0.8, "base_rate": 0.4}})
    item = _item(m, "alert_load")
    assert item["status"] == "fail" and item["blocking"]


def test_carico_non_si_applica_a_un_report_delle_verifiche() -> None:
    m = replace(_BASE, command="verifications-report", hazard=None)
    assert _item(m, "alert_load")["status"] == "not_applicable"


# --- decision_consistency ------------------------------------------------------


def test_senza_decisione_non_si_applica() -> None:
    assert _item(_BASE, "decision_consistency")["status"] == "not_applicable"


def test_go_con_il_gate_per_comune_superato_passa() -> None:
    item = _item(_BASE, "decision_consistency", "GO")
    assert item["status"] == "pass"
    assert item["evidence"][0].startswith("metriche.per_comune: colti 19/20")


def test_go_con_il_gate_per_comune_non_superato_fallisce() -> None:
    metrics = {"per_comune": {**_BACKTEST_METRICS["per_comune"], "carico_effettivo": 0.2}}
    item = _item(replace(_BASE, metrics=metrics), "decision_consistency", "GO")
    assert item["status"] == "fail" and item["blocking"]


def test_go_senza_gate_dichiarato_fallisce_e_no_go_passa() -> None:
    m = replace(_BASE, metrics={"per_cella": {"hit_rate": 0.5}})
    assert _item(m, "decision_consistency", "GO")["status"] == "fail"
    assert _item(m, "decision_consistency", "NO-GO")["status"] == "pass"


def test_gate_del_benchmark_e_del_tuning() -> None:
    m = replace(
        _BASE,
        command="benchmark",
        metrics={"gate": {"v2": {"outcome": "NO_GO"}}, "x": {"outcome": "GO"}},
    )
    item = _item(m, "decision_consistency", "GO")
    assert item["status"] == "fail" and item["evidence"] == ["metriche.gate.v2.outcome=NO_GO"]
    m = replace(_BASE, command="tune-alert-rule", metrics={"gate_on_test": {"outcome": "GO"}})
    assert _item(m, "decision_consistency", "GO")["status"] == "pass"
    m = replace(m, metrics={"gate_on_test": {"outcome": "INDETERMINATE"}})
    assert _item(m, "decision_consistency", "GO")["status"] == "fail"


def test_no_go_con_il_gate_superato_e_ammesso_con_una_nota() -> None:
    item = _item(_BASE, "decision_consistency", "NO-GO")
    assert item["status"] == "pass" and "più severo" in item["note"]


def test_la_decisione_registrata_vale_se_non_se_ne_propone_una() -> None:
    m = replace(_BASE, decision="GO", metrics={"per_cella": {"hit_rate": 0.5}})
    assert _item(m, "decision_consistency")["status"] == "fail"


# --- il documento ----------------------------------------------------------------


def test_verdetto_bloccanti_e_markdown() -> None:
    doc = lr.review(_BASE, decision="GO", now=_NOW)
    assert doc["verdict"] == "warnings"
    assert doc["blocking_failures"] == []
    assert lr.blocking_failures(doc) == []
    assert [i["id"] for i in doc["items"]] == list(lr.RULE_IDS)
    json.dumps(doc)
    md = lr.to_markdown(doc)
    assert "**verdetto: warnings**" in md and "`base_rate`" in md
    bad = lr.review(replace(_BASE, exposures=()), now=_NOW)
    assert bad["verdict"] == "blocking_failures"
    assert bad["blocking_failures"] == ["sealed_period"]


def test_solo_una_misura_finita_si_rivede() -> None:
    with pytest.raises(lr.NotReviewableError):
        lr.review(replace(_BASE, state="in_corso"), now=_NOW)


def test_le_chiavi_di_rivedi() -> None:
    assert cli.parse_key("42") == ("id", 42)
    assert cli.parse_key("ABCDEF12") == ("fingerprint", "abcdef12")
    with pytest.raises(ValueError):
        cli.parse_key("ab12")


# --- il commento dell'LLM: solo prosa ----------------------------------------


async def test_il_commento_non_cambia_voci_ne_verdetto() -> None:
    doc = lr.review(replace(_BASE, exposures=()), decision="GO", now=_NOW)
    client = StubChatClient(canned_responses=["Manca il sigillo [sealed_period]. GO!"])
    out = await cli.critique(doc, client)
    assert out["critique"] == {
        "model": "stub-model-v1",
        "text": "Manca il sigillo [sealed_period]. GO!",
    }
    assert {k: v for k, v in out.items() if k != "critique"} == {
        k: v for k, v in doc.items() if k != "critique"
    }
    [messages] = client.calls
    assert json.loads(messages[1].content)["items"] == doc["items"]
    assert "Commento (stub-model-v1, non vincolante)" in lr.to_markdown(out)


async def test_un_commento_che_fallisce_lascia_la_revisione_com_era() -> None:
    class Rotto:
        model = "x"

        async def chat(self, *a: Any, **k: Any) -> str:
            raise RuntimeError("budget")

    doc = lr.review(_BASE, now=_NOW)
    assert await cli.critique(doc, Rotto()) is doc


async def test_il_commento_e_spento_di_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.config.settings import get_settings

    monkeypatch.delenv("LAB__REVIEW_LLM", raising=False)
    get_settings.cache_clear()
    try:
        doc = lr.review(_BASE, now=_NOW)
        assert await cli._maybe_critique(doc) is doc
    finally:
        get_settings.cache_clear()
