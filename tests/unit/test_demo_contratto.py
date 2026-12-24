"""Il contratto della demo statica: elenco chiuso dei campi e nomi dei file."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from limen.demo.contratto import (
    CampoNonDichiaratoError,
    Da,
    carica_contratto,
    chiave,
    file_cella,
    filtra,
    nome_file,
)

RADICE = Path(__file__).resolve().parents[2]
CASI = RADICE / "tests/fixtures/demo_nomi.json"
CLIENT = RADICE / "frontend/src/lib/api-client.ts"


def test_i_nomi_seguono_i_casi_condivisi() -> None:
    for richiesta, atteso in json.loads(CASI.read_text())["file"].items():
        assert nome_file(richiesta) == atteso


def test_le_chiavi_seguono_i_casi_condivisi() -> None:
    for richiesta, attesa in json.loads(CASI.read_text())["chiavi"].items():
        assert chiave(richiesta) == attesa


@pytest.mark.parametrize("cattiva", ["/health", "/api/../segreti", "/api/a b", "/api/x?q=../y"])
def test_un_nome_che_esce_dalla_cartella_non_si_costruisce(cattiva: str) -> None:
    with pytest.raises(ValueError):
        nome_file(cattiva)


def test_file_cella() -> None:
    assert file_cella("it-puglia|33|15") == "celle/it-puglia/2_0.json.gz"


@pytest.mark.parametrize("cattiva", ["it-puglia|33", "../x|1|2", "it-puglia|a|2"])
def test_un_id_di_cella_malformato_si_rifiuta(cattiva: str) -> None:
    with pytest.raises(ValueError):
        file_cella(cattiva)


def test_un_campo_nuovo_ferma_l_esportazione() -> None:
    with pytest.raises(CampoNonDichiaratoError, match=r"/api/comuni.*comuni\.0\.telefono"):
        filtra(
            {"comuni": [{"name": "Bari", "telefono": "x"}]},
            ["comuni.*.name"],
            [],
            dove="/api/comuni",
        )


def test_un_oggetto_dove_si_aspettava_un_valore_ferma_l_esportazione() -> None:
    with pytest.raises(CampoNonDichiaratoError, match=r"a\.nuovo"):
        filtra({"a": {"nuovo": 1}}, ["a"], [], dove="x")


def test_un_campo_escluso_sparisce_o_resta_vuoto() -> None:
    assert filtra({"a": 1, "b": 2}, ["a"], ["b"], dove="x") == {"a": 1}
    assert filtra({"m": {"k": "/srv"}, "l": ["y"]}, [], ["m", "l"], dove="x") == {"m": {}, "l": []}


def test_nullo_e_vuoto_passano_dove_c_e_un_ramo() -> None:
    dati = {"piena": None, "righe": [], "radar": {}}
    ammessi = ["piena.anni", "righe.*.id", "radar.mm"]
    assert filtra(dati, ammessi, [], dove="x") == dati


def test_non_misurato_passa_cosi_com_e() -> None:
    dati = {"items": [{"value": None, "alert": None, "measured": False}]}
    ammessi = ["items.*.value", "items.*.alert", "items.*.measured"]
    assert filtra(dati, ammessi, [], dove="x") == dati


def test_il_sottoalbero_passa_intero() -> None:
    dati = {"f": {"a": [1, {"b": 2}]}}
    assert filtra(dati, ["f.**"], [], dove="x") == dati


def test_il_nome_esatto_vince_sull_asterisco() -> None:
    assert filtra({"m": {"k": 1, "z": 2}}, ["m.*"], ["m.k"], dove="x") == {"m": {"z": 2}}


def test_il_contratto_non_nomina_dati_vietati() -> None:
    richieste = [r for v in carica_contratto().voci() for r in v.richieste]
    vietate = (
        "telegram",
        "sensori",
        "installazione",
        "contributi",
        "ai-usage",
        "ai-activity",
        "status/llm",
        "rain-outlook",
        "rain-models",
    )
    assert not [r for r in richieste if any(v in r for v in vietate)]


def test_testi_liberi_e_parametri_del_laboratorio_non_escono() -> None:
    sospetti = {"errore", "error", "errors", "argomenti", "arguments", "parameters", "report"}
    sospetti |= {"actor", "changed_by", "decided_by", "runner", "ambiente", "metrics"}
    for voce in carica_contratto().voci():
        for campo in voce.ammessi:
            if campo == "decisions.*.actor":  # il decisore AI o il cancello, mai una persona
                continue
            assert not sospetti & set(campo.split(".")), (voce.richieste, campo)
            assert "briefing_it" not in campo


def test_il_sottoalbero_libero_e_raro() -> None:
    liberi = {c for v in carica_contratto().voci() for c in v.ammessi if c.endswith("**")}
    assert liberi == {
        "factors.**",
        "regioni.*.geom.**",
        "geometry.**",
        "properties.**",
        "features.*.geometry.**",
        "features.*.properties.**",
        "*.parametri.**",
        "applicazioni.*.params.**",
    }


def _forma(richiesta: str) -> str:
    """Il percorso senza query, con un segnaposto solo per ogni parte variabile."""
    return re.sub(r"\$?\{[^}]*\}", "{}", richiesta.split("?")[0])


def test_ogni_lettura_della_spa_e_esportata_o_dichiarata_fuori() -> None:
    contratto = carica_contratto()
    note = {_forma(r) for v in contratto.voci() for r in v.richieste}
    note |= {_forma(r) for r in contratto.fuori}
    # `${query}` in fondo è la query string, non un pezzo del percorso.
    sorgente = re.sub(r"\$\{(?:query|q)\}", "", CLIENT.read_text())
    sorgente = re.sub(r"\$\{ApiClient\.hazardQuery\([^}]*\}", "", sorgente)
    usate = {_forma(m) for m in re.findall(r"[\"`](/(?:api|health)[^\"`]*)[\"`]", sorgente)}
    scritture = {
        "/api/contributi",
        "/api/installazione/download",
        "/api/installazione/regioni",
        "/api/installazione/elabora",
    }
    assert len(usate) > 40
    assert usate - scritture - note == set()


def test_i_parametri_nominati_nelle_richieste_esistono() -> None:
    contratto = carica_contratto()
    impliciti = {"per_aoi": {"aoi"}, "per_comune": {"istat"}, "per_cella": {"cella"}}
    for sezione in ("nazionali", "per_aoi", "per_comune", "per_cella", "lab"):
        for voce in getattr(contratto, sezione):
            noti = set(voce.parametri) | impliciti.get(sezione, set())
            for richiesta in voce.richieste:
                assert set(re.findall(r"\{(\w+)\}", richiesta)) <= noti
            for valore in voce.parametri.values():
                if isinstance(valore, Da):
                    assert valore.percorso
