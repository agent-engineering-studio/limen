"""Le parti dell'esportazione che non chiedono un database."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from limen.demo.contratto import Voce, carica_contratto
from limen.demo.esporta import (
    EsportazioneError,
    RegioneSenzaValutazioniError,
    RispostaInattesaError,
    _cartella_sostituibile,
    _istantanea,
    _leggi,
)
from limen.demo.risposte import (
    cerca_vietato,
    compatto,
    espandi,
    estrai,
    parametro,
    scheda_ridotta,
)


def test_una_richiesta_per_combinazione() -> None:
    richieste = list(espandi("/api/x?h={h}&o={o}", {"h": ["a", "b"], "o": [0, 24]}))
    assert richieste == ["/api/x?h=a&o=0", "/api/x?h=a&o=24", "/api/x?h=b&o=0", "/api/x?h=b&o=24"]
    assert list(espandi("/api/legend", {"h": ["a", "b"]})) == ["/api/legend"]
    assert list(espandi("/api/f/{h}", {"h": []})) == []


def test_i_valori_da_una_risposta() -> None:
    payload = {"sources": [{"id": "a"}, {"id": "b"}, {"id": "a"}, {"id": None}]}
    assert estrai(payload, "sources.*.id") == ["a", "b"]
    assert estrai(payload, "sources.*.manca") == []
    assert estrai(None, "sources.*.id") == []


def test_fwi_con_due_decimali_e_mese_dalla_data() -> None:
    assert parametro("fwi", 12.3) == "12.30"
    assert parametro("month", "2026-07-03") == 7
    assert parametro("issue", 345) == "345"


@pytest.mark.parametrize(("colonna", "atteso"), [(None, True), (True, True), (False, False)])
def test_la_scheda_ridotta_ha_la_forma_dell_endpoint(colonna: bool | None, atteso: bool) -> None:
    scheda = scheda_ridotta(
        {
            "cell_id": "it-x|1|2",
            "hazard_type": "flood",
            "computed_at": datetime(2026, 12, 24, 7, 5, tzinfo=UTC),
            "horizon": "24h",
            "score": 0.1,
            "class": "Low",
            "factors": '{"susceptibility": 0.2}',
            "explanation": None,
            "pipeline_version": "v1",
            "measured": colonna,
        }
    )
    assert scheda["measured"] is atteso
    assert scheda["level"] == "Low"
    assert scheda["factors"] == {"susceptibility": 0.2}
    assert scheda["computed_at"] == "2026-12-24T07:05:00Z"
    assert scheda["dati_di_base"] == []


def test_il_json_e_compatto_e_tiene_l_ordine() -> None:
    assert compatto({"z": 1, "a": "è"}) == '{"z":1,"a":"è"}'.encode()


def test_i_testi_vietati() -> None:
    vietati = ["/Users/", "postgres(ql)?://"]
    assert cerca_vietato('{"a":"postgresql://x"}', vietati) == "postgresql://"
    assert cerca_vietato('{"a":"Bari"}', vietati) is None


def _client(status: int, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    transport = httpx.MockTransport(
        lambda _r: httpx.Response(status, json={"a": 1}, headers=headers)
    )
    return httpx.AsyncClient(transport=transport, base_url="http://demo")


@pytest.mark.parametrize(
    ("status", "headers", "facoltativa"),
    [(404, None, False), (500, None, True), (200, {"X-Limen-Stale": "true"}, True)],
)
async def test_una_risposta_inattesa_ferma_nominando_la_richiesta(
    status: int, headers: dict[str, str] | None, facoltativa: bool
) -> None:
    voce = Voce(richieste=("/api/x",), ammessi=("a",), facoltativa=facoltativa)
    async with _client(status, headers) as client:
        with pytest.raises(RispostaInattesaError, match="/api/x"):
            await _leggi(client, "/api/x", voce)


async def test_il_404_di_una_voce_facoltativa_si_salta() -> None:
    voce = Voce(richieste=("/api/x",), ammessi=("a",), facoltativa=True)
    async with _client(404) as client:
        assert await _leggi(client, "/api/x", voce) is None


def test_l_istantanea_e_il_pericolo_aggiornato_meno_di_recente() -> None:
    def ora(h: int) -> datetime:
        return datetime(2026, 12, 24, h, tzinfo=UTC)

    aggiornamenti = {
        ("a", "adesso", "flood"): ora(5),
        ("a", "adesso", "landslide"): ora(9),
        ("b", "adesso", "landslide"): ora(7),
        ("b", "previsione", "landslide"): ora(2),
    }
    frane = ["landslide"]
    assert _istantanea(["a"], ["flood", *frane], aggiornamenti) == "2026-12-24T05:00:00Z"
    # Una previsione ferma invecchia la fotografia anche con le celle di adesso fresche.
    assert _istantanea(["a", "b"], frane, aggiornamenti) == "2026-12-24T02:00:00Z"
    with pytest.raises(RegioneSenzaValutazioniError, match="it-vuota"):
        _istantanea(["a", "it-vuota"], frane, aggiornamenti)


def test_un_pericolo_mai_valutato_in_una_regione_ferma_l_esportazione() -> None:
    ora = datetime(2026, 12, 24, 9, tzinfo=UTC)
    aggiornamenti = {
        ("a", "adesso", "landslide"): ora,
        ("a", "previsione", "flood"): ora,
        ("b", "adesso", "landslide"): ora,
        ("b", "adesso", "flood"): ora,
    }
    with pytest.raises(RegioneSenzaValutazioniError, match=r": a \(flood\)$"):
        _istantanea(["a", "b"], ["flood", "landslide"], aggiornamenti)


@pytest.mark.parametrize(
    "testo",
    [
        "cli:mario",
        "/Volumes/Disco/limen",
        "vedi /home/limen/x",
        "'/app/reports/a.md'",
        "scrivi a nome.cognome@example.it",
        "http://192.168.1.20:8080",
    ],
)
def test_i_testi_interni_sono_vietati(testo: str) -> None:
    assert cerca_vietato(testo, carica_contratto().vietati)


@pytest.mark.parametrize(
    "testo",
    ["https://idrogeo.isprambiente.it/app/iffi", "v. 4.0, 2020-2021", "it-puglia|10|192"],
)
def test_i_testi_pubblici_passano(testo: str) -> None:
    assert cerca_vietato(testo, carica_contratto().vietati) is None


def test_una_cartella_data_che_non_e_un_esportazione_non_si_tocca(tmp_path: Path) -> None:
    data = tmp_path / "data"
    _cartella_sostituibile(data)
    data.mkdir()
    _cartella_sostituibile(data)
    (data / "dati_veri.gpkg").write_text("x")
    with pytest.raises(EsportazioneError):
        _cartella_sostituibile(data)
    (data / "manifest.json").write_text("{}")
    _cartella_sostituibile(data)
