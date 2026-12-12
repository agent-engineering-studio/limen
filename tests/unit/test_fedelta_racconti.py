"""Il revisore di fedeltà: i due controlli e quando il job non deve girare."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import pytest

from limen.agents.chat_agents.briefing_eval import allowed_numbers_from_text
from limen.agents.chat_agents.fedelta import (
    Giudizio,
    Revisione,
    controllo_numeri,
)
from limen.agents.llm_factory.resolver import resolve_llm_factory
from limen.api.jobs import fedelta_racconti as fr
from limen.config.settings import LLMProvider, LLMSettings, Settings
from limen.core.llm_resolver import resolve_provider
from limen.core.models.hazard import HazardType
from limen.data.repos.spiegazioni_repo import DaGiudicare

INGRESSO = (
    "Aoi: it-basilicata\nPericolo: landslide\nCelle: 23214; high+: 41; "
    "distribuzione: {'Low': 20000, 'Moderate': 3173, 'High': 41}\n"
    "Top cells:\n- it-basilicata|1|2 score=0.734 level=High driver=[s=0.95, m=0.41]"
)


async def _nessuna_spesa_openai(_modelli: object) -> Decimal:
    return Decimal(0)


def _parole(n: int) -> str:
    return " ".join(["parola"] * n)


def test_i_numeri_dell_ingresso_sono_ammessi_anche_all_italiana() -> None:
    ammessi = allowed_numbers_from_text(INGRESSO)
    assert {"41", "0,73", "0.73"} <= ammessi
    testo = f"Su 23.214 aree, 41 sono in classe alta. {_parole(160)}"
    assert controllo_numeri(testo, INGRESSO).unknown_numbers == []


def test_un_numero_inventato_si_vede() -> None:
    testo = f"Su 23.214 aree, 57 sono in classe alta. {_parole(160)}"
    assert controllo_numeri(testo, INGRESSO).unknown_numbers == ["57"]


def test_le_citazioni_non_contano() -> None:
    testo = (
        f"Su 23.214 aree, 41 in classe alta. {_parole(160)}\n\n**Fonti**\n- Guzzetti 2008, p. 98"
    )
    assert controllo_numeri(testo, INGRESSO).unknown_numbers == []


def test_il_verdetto() -> None:
    assert fr.verdetto(numeri_sconosciuti=["57"], giudizio={"fedele": True}) is False
    assert fr.verdetto(numeri_sconosciuti=[], giudizio=None) is None
    assert fr.verdetto(numeri_sconosciuti=[], giudizio={"fedele": True}) is True
    assert fr.verdetto(numeri_sconosciuti=[], giudizio={"fedele": False}) is False


def _settings(*, chiave: str | None = None, **llm: Any) -> Settings:
    return cast(
        Settings,
        cast(Any, Settings)(_env_file=None, llm=LLMSettings(**llm), anthropic_api_key=chiave),
    )


async def test_senza_ruolo_dichiarato_non_gira() -> None:
    out = await fr.controlla_fedelta(_settings())
    assert out["status"] == "skipped"


async def test_una_variabile_vuota_non_accende_il_revisore() -> None:
    out = await fr.controlla_fedelta(_settings(models={"fedelta": ""}))
    assert out["status"] == "skipped"


async def test_senza_chiave_anthropic_non_gira() -> None:
    out = await fr.controlla_fedelta(_settings(models={"fedelta": "claude-sonnet-5-5"}))
    assert out["status"] == "skipped" and "ANTHROPIC_API_KEY" in out["reason"]


def test_la_chiave_del_revisore_vince_su_quella_generale() -> None:
    s = _settings(chiave="sk-generale", fedelta_anthropic_api_key="sk-revisore")
    chiave = fr.chiave_revisore(s)
    assert chiave is not None and chiave.get_secret_value() == "sk-revisore"


def test_senza_chiave_del_revisore_ripiega_su_anthropic_api_key() -> None:
    # Una variabile vuota (il compose passa `${...:-}`) conta come assente.
    s = _settings(chiave="sk-generale", fedelta_anthropic_api_key="  ")
    chiave = fr.chiave_revisore(s)
    assert chiave is not None and chiave.get_secret_value() == "sk-generale"


def test_la_chiave_del_revisore_non_sposta_il_provider() -> None:
    # Con la sola chiave del revisore gli altri ruoli restano sul motore
    # locale: il resolver legge ANTHROPIC_API_KEY, non questa.
    s = _settings(fedelta_anthropic_api_key="sk-revisore")
    assert resolve_provider(s).provider is LLMProvider.LLAMACPP
    assert resolve_llm_factory(s).provider == "llamacpp"
    chiave = fr.chiave_revisore(s)
    assert chiave is not None and chiave.get_secret_value() == "sk-revisore"
    assert "sk-revisore" not in repr(s.llm)


def _revisore_fisso(risposta: str) -> type:
    class _Revisore:
        def __init__(self, **_kw: Any) -> None:
            pass

        async def review(self, coppie: list[tuple[str, str]]) -> Revisione:
            g = Giudizio.model_validate_json(risposta)
            return Revisione([g for _ in coppie], "b1", 1_000_000, 100_000)

    return _Revisore


async def test_il_verdetto_va_accanto_alla_spiegazione(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(models={"fedelta": "claude-sonnet-5-5"}, chiave="sk-test")
    candidata = DaGiudicare(
        aoi_id="it-basilicata",
        hazard=HazardType.LANDSLIDE,
        scritta=datetime(2026, 10, 11, 8, tzinfo=UTC),
        modello="fast-cloud",
        testo=f"Su 23.214 aree, 57 sono in classe alta. {_parole(160)}",
        ingresso=INGRESSO,
    )
    scritti: list[dict[str, Any]] = []

    async def _da_giudicare(**_kw: Any) -> list[DaGiudicare]:
        return [candidata]

    async def _scrivi(**kw: Any) -> bool:
        scritti.append(kw)
        return True

    class _Tracked:
        async def __aenter__(self) -> dict[str, Any]:
            return {}

        async def __aexit__(self, *_a: Any) -> None:
            return None

    monkeypatch.setattr(fr.spiegazioni_repo, "da_giudicare", _da_giudicare)
    monkeypatch.setattr(fr.spiegazioni_repo, "scrivi_fedelta", _scrivi)
    monkeypatch.setattr(fr, "tracked", lambda *_a, **_k: _Tracked())
    monkeypatch.setattr(fr, "RevisoreFedelta", _revisore_fisso('{"fedele": true, "problemi": []}'))
    _spesa(monkeypatch)

    out = await fr.controlla_fedelta(settings)
    assert out == {
        "giudicate": 1,
        "fedeli": 0,
        "infedeli": 1,
        "senza_giudizio": 0,
        "spesa_mese_usd": 1.5,
    }
    # Il revisore ha assolto, ma il 57 non c'è nei dati: vince il controllo dei numeri.
    assert scritti[0]["fedelta"]["fedele"] is False
    assert scritti[0]["fedelta"]["numeri_sconosciuti"] == ["57"]
    assert scritti[0]["fedelta"]["autore"] == "fast-cloud"


async def test_un_giudizio_su_un_testo_riscritto_non_conta(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """Il briefing ha riscritto la spiegazione durante la revisione: il
    verdetto non si salva, quindi niente allarme e niente conteggio (#206)."""
    settings = _settings(models={"fedelta": "claude-sonnet-5-5"}, chiave="sk-test")
    candidata = DaGiudicare(
        aoi_id="it-basilicata",
        hazard=HazardType.LANDSLIDE,
        scritta=datetime(2026, 10, 11, 8, tzinfo=UTC),
        modello="fast-cloud",
        testo=f"Su 23.214 aree, 57 sono in classe alta. {_parole(160)}",
        ingresso=INGRESSO,
    )

    async def _da_giudicare(**_kw: Any) -> list[DaGiudicare]:
        return [candidata]

    async def _scrivi(**_kw: Any) -> bool:
        return False

    class _Tracked:
        async def __aenter__(self) -> dict[str, Any]:
            return {}

        async def __aexit__(self, *_a: Any) -> None:
            return None

    monkeypatch.setattr(fr.spiegazioni_repo, "da_giudicare", _da_giudicare)
    monkeypatch.setattr(fr.spiegazioni_repo, "scrivi_fedelta", _scrivi)
    monkeypatch.setattr(fr, "tracked", lambda *_a, **_k: _Tracked())
    monkeypatch.setattr(fr, "RevisoreFedelta", _revisore_fisso('{"fedele": true, "problemi": []}'))
    _spesa(monkeypatch)

    out = await fr.controlla_fedelta(settings)
    assert out == {
        "giudicate": 0,
        "fedeli": 0,
        "infedeli": 0,
        "senza_giudizio": 0,
        "spesa_mese_usd": 1.5,
    }
    assert "racconto.infedele" not in capsys.readouterr().out


def _candidata() -> DaGiudicare:
    return DaGiudicare(
        aoi_id="it-basilicata",
        hazard=HazardType.LANDSLIDE,
        scritta=datetime(2026, 10, 11, 8, tzinfo=UTC),
        modello="fast-cloud",
        testo=f"Su 23.214 aree, 41 sono in classe alta. {_parole(160)}",
        ingresso=INGRESSO,
    )


def _spesa(monkeypatch: pytest.MonkeyPatch, *, gia: str = "0") -> list[dict[str, Any]]:
    registrate: list[dict[str, Any]] = []

    async def _del_mese() -> Decimal:
        return Decimal(gia)

    async def _registra(**kw: Any) -> None:
        registrate.append(kw)

    monkeypatch.setattr(fr.budget, "_tetto", fr.budget._nuovo_tetto())
    monkeypatch.setattr(fr.budget.spesa_llm_repo, "spesa_del_mese", _del_mese)
    monkeypatch.setattr(
        fr.budget.spesa_llm_repo, "spesa_del_mese_dei_modelli", _nessuna_spesa_openai
    )
    monkeypatch.setattr(fr.budget.spesa_llm_repo, "registra", _registra)
    return registrate


async def test_oltre_il_budget_il_revisore_non_parte(monkeypatch: pytest.MonkeyPatch) -> None:
    _spesa(monkeypatch, gia="10.01")
    settings = _settings(models={"fedelta": "claude-sonnet-5-5"}, chiave="sk-test")
    out = await fr.controlla_fedelta(settings)
    assert out["status"] == "skipped"
    assert out["reason"].startswith("tetto mensile di 10 $ raggiunto")


async def test_un_modello_senza_prezzo_non_parte(monkeypatch: pytest.MonkeyPatch) -> None:
    _spesa(monkeypatch)
    settings = _settings(models={"fedelta": "claude-ignoto"}, chiave="sk-test")
    out = await fr.controlla_fedelta(settings)
    assert out["reason"] == "prezzo del modello sconosciuto"


async def test_la_spesa_del_batch_si_registra(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _da_giudicare(**_kw: Any) -> list[DaGiudicare]:
        return [_candidata()]

    async def _scrivi(**_kw: Any) -> bool:
        return True

    class _Tracked:
        async def __aenter__(self) -> dict[str, Any]:
            return {}

        async def __aexit__(self, *_a: Any) -> None:
            return None

    monkeypatch.setattr(fr.spiegazioni_repo, "da_giudicare", _da_giudicare)
    monkeypatch.setattr(fr.spiegazioni_repo, "scrivi_fedelta", _scrivi)
    monkeypatch.setattr(fr, "tracked", lambda *_a, **_k: _Tracked())
    monkeypatch.setattr(fr, "RevisoreFedelta", _revisore_fisso('{"fedele": true, "problemi": []}'))
    registrate = _spesa(monkeypatch, gia="1.5")

    settings = _settings(models={"fedelta": "claude-sonnet-5-5"}, chiave="sk-test")
    out = await fr.controlla_fedelta(settings)
    # 1M token d'ingresso a 2 $ e 100k d'uscita a 10 $, metà prezzo in batch.
    assert registrate == [
        {
            "origine": "limen-fedelta-racconti",
            "riferimento": "b1",
            "modello": "claude-sonnet-5-5",
            "input_tokens": 1_000_000,
            "output_tokens": 100_000,
            "costo_usd": Decimal("1.5"),
        }
    ]
    assert out["spesa_mese_usd"] == 3.0


def test_il_costo_del_batch_e_a_meta_listino() -> None:
    llm = LLMSettings()
    assert llm.costo_usd("claude-sonnet-5-5", 2_000_000, 0, batch=True) == Decimal("2")
    assert llm.costo_usd("anthropic/claude-sonnet-5-5", 2_000_000, 0) == Decimal("4")
    assert llm.costo_usd("chat-8b", 2_000_000, 0) is None
