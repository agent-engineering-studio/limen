"""B3 — deterministic briefing fidelity checks (pure)."""

from __future__ import annotations

from limen.agents.chat_agents.briefing_eval import (
    allowed_numbers_from_payload,
    evaluate_briefing,
)

_PAYLOAD = {"score": 0.62, "cells_high_or_above": 3, "analysis": {"confidence": 0.8}}
_OK_TEXT = ("La valutazione indica rischio alto con punteggio 0.62 e 3 celle critiche. " * 19)[:-1]


def test_faithful_briefing_passes() -> None:
    allowed = allowed_numbers_from_payload(_PAYLOAD)
    r = evaluate_briefing(_OK_TEXT, allowed_numbers=allowed)
    assert r.passed, r.violations
    assert 150 <= r.word_count <= 250


def test_invented_number_is_flagged() -> None:
    allowed = allowed_numbers_from_payload(_PAYLOAD)
    text = _OK_TEXT.replace("0.62", "0.91", 1)
    r = evaluate_briefing(text, allowed_numbers=allowed)
    assert not r.passed
    assert "0.91" in r.unknown_numbers


def test_length_alarm_terms_and_bullets_are_flagged() -> None:
    allowed = allowed_numbers_from_payload(_PAYLOAD)
    short = evaluate_briefing("Troppo corto.", allowed_numbers=allowed)
    assert any("lunghezza" in v for v in short.violations)
    bad = evaluate_briefing(
        _OK_TEXT + " Situazione di emergenza.\n- punto elenco",
        allowed_numbers=allowed,
    )
    assert any("emergenza" in v for v in bad.violations)
    assert any("elenchi" in v for v in bad.violations)


def test_comma_decimals_and_structural_numbers_allowed() -> None:
    allowed = allowed_numbers_from_payload(_PAYLOAD)
    text = ("Il punteggio 0,62 richiede monitoraggio nelle prossime 48 ore su 3 celle. " * 16)[:-1]
    r = evaluate_briefing(text, allowed_numbers=allowed)
    assert r.passed, r.violations


def test_spelled_out_compound_numbers_are_flagged() -> None:
    from limen.agents.chat_agents.briefing_eval import evaluate_briefing

    text = (
        "L'orizzonte si estende per settantadue ore su un totale di "
        "ventiquattromilaquattrocentosessantaquattro celle analizzate. " + "parola " * 150
    )
    res = evaluate_briefing(text, allowed_numbers=set())
    assert any("scritti in lettere" in v for v in res.violations)
    joined = " ".join(res.violations)
    assert "settantadue" in joined
    assert "ventiquattromilaquattrocentosessantaquattro" in joined


def test_simple_prose_numbers_are_fine() -> None:
    from limen.agents.chat_agents.briefing_eval import evaluate_briefing

    text = "Si segnalano tre elementi critici su nove componenti. " + "parola " * 150
    res = evaluate_briefing(text, allowed_numbers=set())
    assert not any("scritti in lettere" in v for v in res.violations)


def test_garbled_llm_number_words_are_flagged() -> None:
    from limen.agents.chat_agents.briefing_eval import evaluate_briefing

    # Agglutinazione sgrammaticata realmente prodotta dall'LLM.
    text = "un totale di ventiquillemilaquattrocentosessantaquattro celle " + "parola " * 150
    res = evaluate_briefing(text, allowed_numbers=set())
    joined = " ".join(res.violations)
    assert "ventiquillemilaquattrocentosessantaquattro" in joined


def test_i_numeri_di_pioggia_del_racconto_si_controllano_contro_l_evento() -> None:
    """#678: un «99 mm» che l'evento non ha finisce in un warning; i numeri del
    messaggio (punteggi, conteggi) e quelli dell'evento passano."""
    import structlog

    from limen.agents.chat_agents.briefing import controlla_pioggia

    fatti = [
        {
            "cumulated_mm": 145,
            "duration_h": 7,
            "intensity_mm_h": 20.7,
            "threshold_intensity_mm_h": 2.4,
        }
    ]
    messaggio = "Celle: 340; high+: 12"
    with structlog.testing.capture_logs() as log:
        controlla_pioggia("Sono caduti 145 mm in 7 ore, su 340 celle.", fatti, messaggio)
        assert log == []
        controlla_pioggia("Sono caduti 99 mm in 7 ore.", fatti, messaggio)
        controlla_pioggia("Sono caduti 99 mm.", [], messaggio)
    assert [e["event"] for e in log] == ["briefing.pioggia.numeri_non_trovati"]
    assert log[0]["numeri"] == ["99 mm"]


def test_una_data_nel_testo_non_ferma_il_racconto() -> None:
    """Una data scritta «10.10.26» non ferma il racconto.

    Da limen-core 0.12 il controllo è quello condiviso di limen-common: la
    data non solleva più ValueError, «10.10» è segnalato come un numero che
    non è nei fatti. Resta un avviso; i 145 mm sono trovati.
    """
    import structlog

    from limen.agents.chat_agents.briefing import controlla_pioggia

    fatti = [{"cumulated_mm": 145}]
    with structlog.testing.capture_logs() as log:
        controlla_pioggia("Sono caduti 145 mm il 10.10.26.", fatti, "")
    assert [(e["event"], e.get("numeri")) for e in log] == [
        ("briefing.pioggia.numeri_non_trovati", ["10.10"])
    ]
