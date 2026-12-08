"""L'impronta di un esperimento del laboratorio (#871): canonica, stabile, sensibile."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from limen.cli import lab, lab_fingerprint
from limen.core.lab_fingerprint import (
    DataSnapshot,
    EngineVersion,
    FingerprintInputs,
    PastRun,
    canonical_json,
    duplicate_warning,
    experiment_fingerprint,
    fingerprint_document,
    normalise_parameters,
)
from limen.data.repos import esperimenti_repo as repo

_ENGINES = {
    "landslide": EngineVersion("landslide-v1.1", "a" * 64),
    "flood": EngineVersion("flood-v1.0", "b" * 64),
    "wildfire": EngineVersion("wildfire-v1.2", "c" * 64),
}


def _base(**kw: Any) -> FingerprintInputs:
    inp = FingerprintInputs(
        comando="backtest",
        hazard=None,
        parametri={
            "LIMEN_BACKTEST_AOI": "it-liguria",
            "LIMEN_BACKTEST_START": "2024-02-03T00:00Z",
            "LIMEN_BACKTEST_END": "2024-12-31T23:00Z",
            "LIMEN_BACKTEST_SOGLIA": "0.5",
        },
        argomenti=[],
        commit="0123abcd",
        engines=_ENGINES,
        data=DataSnapshot(
            catalogue="d" * 64, dataset_versions={"nasa/firms_hotspots": "v1"}, inputs=()
        ),
    )
    return replace(inp, **kw)


def test_canonical_json_ignora_l_ordine_delle_chiavi() -> None:
    a = {"b": 1, "a": {"y": [1, 2], "x": "è"}}
    b = {"a": {"x": "è", "y": [1, 2]}, "b": 1}
    assert canonical_json(a) == canonical_json(b) == '{"a":{"x":"è","y":[1,2]},"b":1}'


def test_canonical_json_scrive_un_numero_in_una_forma_sola() -> None:
    assert canonical_json({"x": 1.0}) == canonical_json({"x": 1}) == '{"x":1}'
    assert canonical_json({"x": 0.1 + 0.2}) == '{"x":"0.30000000000000004"}'
    assert canonical_json({"x": 5e-1}) == canonical_json({"x": 0.5})
    with pytest.raises(ValueError, match="non finito"):
        canonical_json({"x": float("nan")})


def test_i_parametri_normalizzati_non_dipendono_da_come_sono_scritti() -> None:
    scritti_cosi = {
        "LIMEN_BACKTEST_AOI": " IT-Liguria ",
        "LIMEN_BACKTEST_START": "2024-02-03T01:00:00+01:00",
        "LIMEN_BACKTEST_END": "2024-12-31T23:00Z",
        "LIMEN_BACKTEST_SOGLIA": "0.50",
        "LIMEN_BACKTEST_SORGENTI": "NR, IR,NR",
        "LIMEN_BACKTEST_RADAR": "True",
    }
    e_cosi = {
        "LIMEN_BACKTEST_AOI": "it-liguria",
        "LIMEN_BACKTEST_START": "2024-02-03T00:00:00+00:00",
        "LIMEN_BACKTEST_END": "2024-12-31T23:00:00Z",
        "LIMEN_BACKTEST_SOGLIA": "5e-1",
        "LIMEN_BACKTEST_SORGENTI": "IR,NR",
        "LIMEN_BACKTEST_RADAR": "yes",
    }
    a = normalise_parameters("backtest", scritti_cosi)
    assert a == normalise_parameters("backtest", e_cosi)
    assert a["LIMEN_BACKTEST_START"] == "2024-02-03T00:00:00+00:00"
    assert a["LIMEN_BACKTEST_SOGLIA"] == "0.5"
    assert a["LIMEN_BACKTEST_SORGENTI"] == "IR,NR"


def test_i_percorsi_si_normalizzano() -> None:
    a = normalise_parameters(
        "benchmark",
        {
            "LIMEN_BENCHMARK_SERIE": "/data/lab/./12//1/serie.csv,/data/lab/x/../13/1/s.csv",
            "LIMEN_BENCHMARK_ALTRO": "dopo:./serie/*.csv",
        },
    )
    assert a["LIMEN_BENCHMARK_SERIE"] == "/data/lab/12/1/serie.csv,/data/lab/13/1/s.csv"
    assert a["LIMEN_BENCHMARK_ALTRO"] == "dopo:serie/*.csv"
    assert normalise_parameters("benchmark", {"LIMEN_BENCHMARK_URL": "http://a//b"}) == {
        "LIMEN_BENCHMARK_URL": "http://a//b"
    }


def test_stessi_ingressi_stessa_impronta() -> None:
    assert experiment_fingerprint(_base()) == experiment_fingerprint(_base())
    riscritto = _base(parametri={**_base().parametri, "LIMEN_BACKTEST_SOGLIA": "0.50"})
    assert experiment_fingerprint(riscritto) == experiment_fingerprint(_base())
    # Gli ingressi dai prerequisiti contano per contenuto, non per ordine.
    a = _base(data=replace(_base().data, inputs=("1" * 64, "2" * 64)))
    b = _base(data=replace(_base().data, inputs=("2" * 64, "1" * 64)))
    assert experiment_fingerprint(a) == experiment_fingerprint(b)


@pytest.mark.parametrize(
    "cambio",
    [
        {"comando": "backtest-wildfire"},
        {"parametri": {**_base().parametri, "LIMEN_BACKTEST_AOI": "it-piemonte"}},
        {"parametri": {**_base().parametri, "LIMEN_BACKTEST_END": "2025-01-31T23:00Z"}},
        {"argomenti": ["--x"]},
        {"commit": "4567ef01"},
        {"engines": {**_ENGINES, "landslide": EngineVersion("landslide-v1.2", "a" * 64)}},
        {"engines": {**_ENGINES, "landslide": EngineVersion("landslide-v1.1", "e" * 64)}},
        {"data": replace(_base().data, catalogue="0" * 64)},
        {"data": replace(_base().data, dataset_versions={"nasa/firms_hotspots": "v2"})},
        {"data": replace(_base().data, dataset_versions=None)},
        {"data": replace(_base().data, inputs=("3" * 64,))},
    ],
)
def test_ogni_ingresso_cambia_l_impronta(cambio: dict[str, Any]) -> None:
    assert experiment_fingerprint(_base(**cambio)) != experiment_fingerprint(_base())


def test_il_motore_di_un_altro_pericolo_non_conta() -> None:
    """Un backtest frane non cambia impronta se cambia lo YAML degli incendi."""
    altro = {**_ENGINES, "wildfire": EngineVersion("wildfire-v9", "9" * 64)}
    assert experiment_fingerprint(_base(engines=altro)) == experiment_fingerprint(_base())
    doc = fingerprint_document(_base())
    assert doc["hazard"] == "landslide" and list(doc["engine"]) == ["landslide"]
    # Un comando senza pericolo (il registro delle verifiche) li prende tutti.
    tutti = fingerprint_document(_base(comando="verifications-report", parametri={}))
    assert sorted(tutti["engine"]) == ["flood", "landslide", "wildfire"]


def _corsa(stato: str, decisione: str | None = None, nota: str | None = None) -> PastRun:
    return PastRun(
        experiment_id=12,
        name="C9 Liguria",
        state=stato,
        attempt=1,
        decision=decisione,
        decision_note=nota,
    )


def test_l_avviso_dice_esito_e_decisione_e_ignora_gli_annullati() -> None:
    assert duplicate_warning("f" * 64, []) is None
    assert duplicate_warning("f" * 64, [_corsa("annullato")]) is None
    avviso = duplicate_warning("f" * 64, [_corsa("finito", "NO-GO", "carico 31 %")])
    assert avviso is not None
    assert "#12" in avviso and "finito" in avviso and "NO-GO" in avviso and "carico 31 %" in avviso
    assert "--force" in avviso


class _Registro:
    def __init__(self, passate: list[PastRun]) -> None:
        self.passate = passate
        self.aggiunte: list[repo.Nuova] = []

    async def runs_with_fingerprint(self, impronta: str) -> list[PastRun]:
        assert impronta == "f" * 64
        return self.passate

    async def aggiungi(self, nuova: repo.Nuova) -> int:
        self.aggiunte.append(nuova)
        return 99


def _nuova() -> repo.Nuova:
    return repo.Nuova(
        nome="C9 Liguria bis",
        hazard="landslide",
        comando="backtest",
        parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
    )


@pytest.mark.parametrize(
    ("passate", "force", "atteso"),
    [
        ([], False, 99),
        ([_corsa("finito", "GO")], False, None),
        ([_corsa("finito", "GO")], True, 99),
        ([_corsa("annullato")], False, 99),
    ],
)
async def test_aggiungi_rifiuta_un_doppione_se_non_forzato(
    monkeypatch: pytest.MonkeyPatch, passate: list[PastRun], force: bool, atteso: int | None
) -> None:
    registro = _Registro(passate)

    async def _corrente(*_a: Any, **_k: Any) -> tuple[str, dict[str, Any]]:
        return "f" * 64, {"schema": 1}

    monkeypatch.setattr(lab_fingerprint, "current", _corrente)
    monkeypatch.setattr(repo, "runs_with_fingerprint", registro.runs_with_fingerprint)
    monkeypatch.setattr(repo, "aggiungi", registro.aggiungi)
    nuovo, avviso = await lab.aggiungi_se_nuova(_nuova(), force=force)
    assert nuovo == atteso
    assert (avviso is not None) == any(p.state != "annullato" for p in passate)
    if atteso is None:
        assert registro.aggiunte == []
    else:
        assert registro.aggiunte[0].fingerprint == "f" * 64
        assert registro.aggiunte[0].fingerprint_inputs == {"schema": 1}


def test_storia_distingue_issue_e_impronta() -> None:
    assert lab.storia_chiave("871") == {"issue": 871}
    assert lab.storia_chiave("#871") == {"issue": 871}
    assert lab.storia_chiave("ABCDEF0123") == {"key": "abcdef0123"}
    with pytest.raises(ValueError):
        lab.storia_chiave("abc")
    with pytest.raises(ValueError):
        lab.storia_chiave("not-a-fingerprint")


async def test_un_pezzo_illeggibile_entra_come_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """Database giù: l'impronta si calcola lo stesso, e dice che non sa."""

    async def _giu() -> dict[str, str]:
        raise OSError("database giù")

    async def _niente() -> str | None:
        return None

    monkeypatch.setattr(repo, "data_snapshot", _giu)
    monkeypatch.setattr(lab_fingerprint, "catalogue_fingerprint", _niente)
    impronta, doc = await lab_fingerprint.current(
        "backtest", None, {"LIMEN_BACKTEST_AOI": "it-liguria"}, []
    )
    assert len(impronta) == 64
    assert doc["data"] == {"catalogue": None, "dataset_versions": None, "inputs": []}
    assert doc["engine"]["landslide"]["model_version"]
