"""Limen come situation room di OpenDecision (#768): il protocollo delle applicazioni 1.1.

Test di contratto: ciò che Limen restituisce deve passare i limiti del
protocollo (fonte obbligatoria, indirizzi http/https, al massimo 50 prove e
20 «cose non note»), e niente nelle prove deve somigliare a una
raccomandazione.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import pytest

from limen.config.settings import Settings
from limen.core import opendecision as od
from limen.core.situation import Situation
from tests.unit.test_situation import NOW, build

OGGETTO = {"kind": "comune", "id": "063049", "label": "Napoli", "url": ""}
DECISIONE = {
    "id": "d3f9a1c2b4e5",
    "url": "https://opendecision.example.it/decisioni/d3f9a1c2b4e5",
    "question": "Chiudiamo la strada sotto il versante?",
    "object": OGGETTO,
    "option_id": "A",
    "option_label": "Chiudere",
    "decision": "Chiudiamo da stasera.",
    "rationale": "",
    "signer_name": "Maria Rossi",
    "signed_at": "2026-11-28T10:20:00+00:00",
    "review_at": "2027-02-01",
}
_RACCOMANDAZIONE = ("consigli", "raccomand", "suggeri", "dovete", "occorre", "bisogna", "evacu")


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("PUBBLICO__URL", "https://limen.example.it")
    monkeypatch.setenv("OPENDECISION__PUBLIC_URL", "")
    monkeypatch.delenv("OPENDECISION__TIMEOUT_S", raising=False)
    return Settings()


async def _loader(istat_code: str, **_: Any) -> Situation | None:
    return build() if istat_code == "063049" else None


def _contratto(result: dict[str, Any]) -> None:
    """Le regole del protocollo, controllate a mano oltre che dai modelli."""
    assert set(result) == {"evidence", "unknowns"}
    assert len(result["evidence"]) <= 50 and len(result["unknowns"]) <= 20
    for e in result["evidence"]:
        assert 1 <= len(e["text"]) <= 2000
        assert e["source_label"].strip()
        parts = urlsplit(e["source_url"])
        assert parts.scheme in ("http", "https") and parts.hostname
        assert parts.username is None and " " not in e["source_url"]
        testo = e["text"].lower()
        assert not any(p in testo for p in _RACCOMANDAZIONE), e["text"]
    assert all(isinstance(u, str) and len(u) <= 500 for u in result["unknowns"])


# --- describe_application ----------------------------------------------------


def test_describe_dichiara_la_situation_room() -> None:
    d = od.describe("1.2.3")
    assert d["protocol_version"] == "1.1" and od.supported(d["protocol_version"])
    assert d["profile"] == "situation_room" and d["name"] == "Limen"
    assert [x["id"] for x in d["domains"]] == ["frane", "alluvioni", "incendi", "multirischio"]
    od.Description.model_validate(d)
    for dom in d["domains"]:
        assert {c["id"] for c in dom["red_flag_checks"]} >= {"allerta-ufficiale", "non-misurato"}
        assert dom["notice"]


def test_versioni_supportate() -> None:
    assert all(od.supported(v) for v in ("1", "1.0", " 1.1 ", "1.3.2"))
    assert not any(od.supported(v) for v in ("2.0", "1.0-beta", "1.x", "", None))


# --- gather_evidence ---------------------------------------------------------


async def test_prove_multirischio(settings: Settings) -> None:
    r = await od.gather_evidence("1.1", OGGETTO, "multirischio", settings=settings, loader=_loader)
    _contratto(r)
    testi = [e["text"] for e in r["evidence"]]
    assert any("Frana a Napoli, adesso: classe moderato (punteggio 0,44" in t for t in testi)
    assert any("picco previsto alto (punteggio 0,61) a +48 h" in t for t in testi)
    assert any("Alluvione a Napoli, adesso: non misurato" in t for t in testi)
    # L'attribuzione Copernicus accompagna ogni prova dell'alluvione.
    assert all(
        "Copernicus Emergency Management Service" in t for t in testi if t.startswith("Alluvione")
    )
    assert any("allerta arancione" in t for t in testi)
    assert any("12.000 residenti in aree a pericolosità frana P3+P4" in t for t in testi)
    assert any(e["source_url"] == "https://notizie.example.it/frana" for e in r["evidence"])
    assert testi[-1].startswith("Avvertenza: Limen non è un sistema di allertamento ufficiale")
    assert any("Alluvione: lo stato attuale a Napoli non è misurato" in u for u in r["unknowns"])
    # Le date sono quelle del calcolo, non di oggi.
    frana = next(e for e in r["evidence"] if e["text"].startswith("Frana a Napoli, adesso"))
    assert frana["measured_at"] == "2026-12-08"


async def test_ambito_incendi_senza_bollettino_ne_esposizione(settings: Settings) -> None:
    r = await od.gather_evidence("1.1", OGGETTO, "incendi", settings=settings, loader=_loader)
    _contratto(r)
    testi = " ".join(e["text"] for e in r["evidence"])
    assert "Incendio boschivo a Napoli" in testi
    assert "Frana" not in testi and "Bollettino" not in testi and "residenti" not in testi
    # Gli eventi verificati sono solo frane: per gli incendi c'è la lacuna.
    assert any("Eventi verificati a Napoli" in u for u in r["unknowns"])


async def test_ambito_vuoto_o_altrui(settings: Settings) -> None:
    vuoto = await od.gather_evidence("1.0", OGGETTO, "", settings=settings, loader=_loader)
    altrui = await od.gather_evidence(
        "1.1", OGGETTO, "dati-aperti", settings=settings, loader=_loader
    )
    _contratto(vuoto)
    _contratto(altrui)
    assert len(vuoto["evidence"]) == len(altrui["evidence"])
    assert any("non è di Limen" in u for u in altrui["unknowns"])


@pytest.mark.parametrize(
    "oggetto",
    [
        {"kind": "decision", "id": "abc", "label": "La domanda"},
        {"kind": "comune", "id": "Napoli", "label": "Napoli"},
        "non un oggetto",
    ],
)
async def test_oggetto_non_comune(settings: Settings, oggetto: Any) -> None:
    r = await od.gather_evidence("1.1", oggetto, "frane", settings=settings, loader=_loader)
    assert r["evidence"] == [] and "kind «comune»" in r["unknowns"][0]


async def test_versione_non_supportata(settings: Settings) -> None:
    r = await od.gather_evidence("2.0", OGGETTO, "frane", settings=settings, loader=_loader)
    assert r == {"evidence": [], "unknowns": ["Versione del protocollo «2.0» non supportata."]}


async def test_comune_sconosciuto(settings: Settings) -> None:
    oggetto = {**OGGETTO, "id": "999999"}
    r = await od.gather_evidence("1.1", oggetto, "frane", settings=settings, loader=_loader)
    assert r["evidence"] == [] and "999999" in r["unknowns"][0]


async def test_tempo_scaduto_degrada(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setenv("OPENDECISION__TIMEOUT_S", "0.01")

    async def _lento(istat_code: str, **_: Any) -> Situation | None:
        await asyncio.sleep(1)
        return None

    r = await od.gather_evidence("1.1", OGGETTO, "frane", settings=Settings(), loader=_lento)
    assert r["evidence"] == [] and "entro 0.01 s" in r["unknowns"][0]


async def test_errore_degrada(settings: Settings) -> None:
    async def _rotto(istat_code: str, **_: Any) -> Situation | None:
        raise ConnectionError("db giù")

    r = await od.gather_evidence("1.1", OGGETTO, "frane", settings=settings, loader=_rotto)
    assert r["evidence"] == [] and r["unknowns"]


def test_tetto_delle_prove() -> None:
    eventi = build().verified_events * 80
    s = build().model_copy(update={"verified_events": eventi})
    prove, ignoti = od.evidence_from_situation(s, "frane", base_url="https://l.example.it")
    assert len(prove) <= 50 and len(ignoti) <= 20


# --- on_decision ---------------------------------------------------------------


def test_on_decision_restituisce_solo_un_link(settings: Settings) -> None:
    r = od.on_decision("1.0", DECISIONE, settings=settings)
    od.ActionsResult.model_validate(r)
    assert r == {
        "actions": [
            {
                "label": "Situazione di Napoli su Limen (sola lettura)",
                "url": "https://limen.example.it/#/workspace/dossier/063049",
                "status": "completed",
            }
        ]
    }


def test_on_decision_non_legge_ne_registra_il_firmatario(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    od.on_decision("1.1", DECISIONE, settings=settings)
    od.on_decision("1.1", DECISIONE, settings=settings)  # consegna almeno una volta
    uscita = capsys.readouterr()
    assert "Maria Rossi" not in uscita.out + uscita.err
    assert "Chiudiamo da stasera" not in uscita.out + uscita.err
    assert "signer_name" not in od.DecisionNotice.model_fields


def test_on_decision_oggetto_altrui(settings: Settings) -> None:
    altra = {**DECISIONE, "object": {"kind": "dataset", "id": "abc", "label": "X"}}
    assert od.on_decision("1.1", altra, settings=settings) == {"actions": []}
    assert od.on_decision("1.1", {"rotta": True}, settings=settings) == {"actions": []}


# --- report_outcome ------------------------------------------------------------


async def test_report_outcome_propone_eventi_prima_e_dopo(settings: Settings) -> None:
    chiamate: list[tuple[datetime, datetime]] = []

    async def _reader(istat_code: str, *, dal: datetime, al: datetime) -> list[dict[str, Any]]:
        chiamate.append((dal, al))
        if al <= datetime(2026, 11, 28, 10, 20, tzinfo=UTC):
            return []
        return [{"hazard": "landslide"}, {"hazard": "landslide"}, {"hazard": "flood"}]

    r = await od.report_outcome("1.1", DECISIONE, settings=settings, now=NOW, reader=_reader)
    od.OutcomeProposal.model_validate(r)
    per = {m["label"]: m for m in r["measures"]}
    frane = per["Eventi verificati (frana) a Napoli"]
    assert (frane["before"], frane["after"]) == ("0", "2")
    assert per["Eventi verificati (alluvione) a Napoli"]["after"] == "1"
    assert frane["measured_before"] == "2026-11-28" and frane["measured_after"] == "2026-12-08"
    assert frane["source_url"] == "https://limen.example.it/#/verifiche"
    # Finestre uguali prima e dopo la firma.
    (d1, a1), (d2, a2) = chiamate
    assert a1 - d1 == a2 - d2 and a1 == d2
    assert "spettano all'operatore" in r["text"]


async def test_report_outcome_degrada(settings: Settings) -> None:
    async def _rotto(istat_code: str, **_: Any) -> list[dict[str, Any]]:
        raise ConnectionError("db giù")

    r = await od.report_outcome("1.1", DECISIONE, settings=settings, now=NOW, reader=_rotto)
    assert r["measures"] == [] and r["text"]
    altra = {**DECISIONE, "object": {"kind": "dataset", "id": "abc", "label": "X"}}
    r = await od.report_outcome("1.1", altra, settings=settings, now=NOW, reader=_rotto)
    assert r["measures"] == []
