"""Il registro della ricerca nel libro (#881): rendering, idempotenza, nav, sintesi."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from limen.cli import lab, lab_book
from limen.core import lab_book as core
from limen.core.lab import IssueLab


def _programma() -> list[IssueLab]:
    return [
        IssueLab.model_construct(numero=712, titolo="Frana entro 72 h", bloccata=None, corse=[]),
        IssueLab.model_construct(
            numero=831, titolo="Grafo", bloccata="Non c'è ancora un comando di misura.", corse=[]
        ),
    ]


def _record(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": 41,
        "name": "#712 Frane · Liguria 2024 · V1",
        "description": "Il cancello a 0,5 tiene il carico sotto il 10 %.",
        "issue": 712,
        "command": "backtest",
        "hazard": "landslide",
        "parameters": {
            "LIMEN_BACKTEST_END": "2024-12-31T23:00Z",
            "LIMEN_BACKTEST_AOI": "it-liguria",
        },
        "arguments": [],
        "fingerprint": "ab" * 32,
        "fingerprint_inputs": {
            "code": {"commit": "c0ffee1234"},
            "engine": {"landslide": {"model_version": "limen-deterministic-v1.1"}},
            "data": {
                "catalogue": "263731114d70",
                "dataset_versions": {"ispra/pai": "2024", "effis/ba": "e1"},
                "inputs": [],
            },
        },
        "provenance": {"generato": "2026-12-01T10:00:00+00:00", "commit": "c0ffee1234"},
        "metrics": {
            "per_comune": {"eventi": 120, "colti_carico": 81, "carico_effettivo": 0.0912},
            "base_rate": 0.043,
            "recall_a_carico": {"stima": 0.675, "basso": 0.59, "alto": 0.75},
        },
        "state": "finito",
        "decision": "NO-GO",
        "decision_note": "carico 9,1 % ma colti 67,5 %: sotto l'80 %",
        "decided_at": "2026-12-02T09:00:00+00:00",
        "attempts": [
            {"attempt": 1, "state": "finito", "commit": "c0ffee1234", "fingerprint": None}
        ],
    }
    base.update(over)
    return base


def _runs(*records: dict[str, Any]) -> list[core.Run]:
    return [core.Run.from_record(r) for r in records]


_ARCHIVIO = [
    core.ArchivedReport(
        name="backtest_it-liguria_2024_v1.md",
        generated="2026-12-01T10:00:00+00:00",
        commit="c0ffee1234",
    ),
    core.ArchivedReport(name="altro.md", generated="2026-12-01T10:00:00+00:00", commit="dead"),
]


def test_pagina_issue_porta_tutto_quello_che_serve_a_rifare_la_misura() -> None:
    pagina = core.render_issue_page(712, _runs(_record()), program=_programma(), archive=_ARCHIVIO)

    assert pagina.startswith("# #712 · Frana entro 72 h\n")
    assert "**Decisione: NO-GO** il 2026-12-02." in pagina
    assert "> carico 9,1 % ma colti 67,5 %: sotto l'80 %" in pagina
    assert "Il cancello a 0,5 tiene il carico sotto il 10 %." in pagina
    # Il comando con i parametri in ordine, rifacibile.
    assert "limen backtest\nLIMEN_BACKTEST_AOI=it-liguria\nLIMEN_BACKTEST_END=" in pagina
    assert f"- Impronta: `{'ab' * 32}`" in pagina
    assert "- Commit: `c0ffee1234`" in pagina
    assert "`landslide`: `limen-deterministic-v1.1`" in pagina
    assert "- Catalogo della verità: `263731114d70`" in pagina
    assert "    - `effis/ba`: `e1`\n    - `ispra/pai`: `2024`" in pagina
    assert "Frequenza di base: `base_rate` = 0.043." in pagina
    assert "| `recall_a_carico` | 0.675 [0.59; 0.75] |" in pagina
    assert (
        f"[backtest_it-liguria_2024_v1.md]({core.MISURE_URL}/backtest_it-liguria_2024_v1.md)"
        in (pagina)
    )


def test_i_dati_che_mancano_si_dicono() -> None:
    record = _record(
        fingerprint=None,
        fingerprint_inputs=None,
        provenance=None,
        metrics={"hit_rate": 0.5},
        attempts=[],
        decision_note=None,
        description="",
    )
    pagina = core.render_issue_page(712, _runs(record))

    assert "*non registrata (corsa precedente alla #871)*" in pagina
    assert "- Commit: *ignoto*" in pagina
    assert "- Istantanea dei dati: *non registrata*" in pagina
    assert "Frequenza di base: *non riportata dalla misura*." in pagina
    assert "Intervalli: *nessuno riportato dalla misura*." in pagina
    assert "*non in `docs/misure`" in pagina
    assert "*Nessuna nota alla decisione.*" in pagina


def test_solo_gli_esperimenti_decisi_hanno_una_sezione() -> None:
    runs = _runs(
        _record(),
        _record(id=42, name="indeciso", decision=None, decided_at=None),
        _record(id=43, name="primo", decision="GO", decided_at="2026-11-30T00:00:00+00:00"),
    )
    pagina = core.render_issue_page(712, runs)

    assert "indeciso" not in pagina
    assert pagina.index("Esperimento 43") < pagina.index("Esperimento 41")
    assert "Esperimenti decisi: 2 (1 GO, 1 NO-GO, 0 INCONCLUSIVE)." in pagina


def test_metriche_lunghe_si_troncano_e_lo_dicono() -> None:
    metriche = {f"m{i:03}": i for i in range(core.MAX_RIGHE_METRICHE + 5)}
    pagina = core.render_issue_page(712, _runs(_record(metrics=metriche)))

    assert "*Altre 5 righe nelle metriche della corsa, non riportate qui.*" in pagina


def test_indice_delle_misure_decise_aperte_e_bloccate() -> None:
    runs = _runs(
        _record(),
        _record(id=50, issue=826, decision=None, state="in_coda"),
        _record(id=51, issue=None, decision="GO"),
    )
    indice = core.render_index(runs, _programma())

    assert "| [#712](issue-712.md) | Frana entro 72 h | decisa | 0 | 1 | 0 | 0 | 0 | 0 |" in indice
    assert f"| [#826]({core.REPO_URL}/issues/826) |  | aperta | 0 | 0 | 0 | 0 | 1 | 0 |" in indice
    assert "bloccata: Non c'è ancora un comando di misura." in indice
    assert "| [—](senza-issue.md) | senza issue | decisa |" in indice
    assert "Ultima decisione registrata: 2026-12-02." in indice
    assert "Registro vuoto" not in indice


def test_stessi_record_stessi_byte() -> None:
    records = [_record(), _record(id=51, issue=826, decision="GO")]
    a = core.render_book(_runs(*records), program=_programma(), archive=_ARCHIVIO)
    b = core.render_book(_runs(*reversed(records)), program=_programma(), archive=_ARCHIVIO)

    assert a == b
    assert sorted(a) == ["index.md", "issue-712.md", "issue-826.md"]


def test_un_report_archiviato_si_riconosce_dalla_provenienza() -> None:
    (run,) = _runs(_record())
    assert core.match_report(run, _ARCHIVIO) == _ARCHIVIO[0]
    (diverso,) = _runs(_record(provenance={"generato": "2026-12-01T10:00:00+00:00"}))
    assert core.match_report(diverso, _ARCHIVIO) is None


def test_nav_sostituisce_solo_il_blocco_marcato() -> None:
    config = (
        'nav = [\n  { "Appendici" = [\n'
        f"    {core.INIZIO_NAV}\n    vecchio\n    {core.FINE_NAV}\n  ] }},\n]\n"
    )
    pagine = core.render_book(_runs(_record()), program=_programma())
    nuovo = core.replace_nav(config, core.nav_block(pagine, _programma()))

    assert "vecchio" not in nuovo
    assert '{ "#712 · Frana entro 72 h" = "registro/issue-712.md" },' in nuovo
    assert core.replace_nav(nuovo, core.nav_block(pagine, _programma())) == nuovo
    with pytest.raises(ValueError, match="marcatori"):
        core.replace_nav("nav = []\n", "x")


def test_sintesi_senza_numeri_nuovi() -> None:
    pagina = "colti 81 su 120, carico 0.0912"
    assert core.summary_is_grounded("Colti 81 eventi su 120.", pagina)
    assert not core.summary_is_grounded("Colti il 67 % degli eventi.", pagina)


def test_la_sintesi_e_prosa_marcata_in_piu() -> None:
    pagina = core.render_issue_page(712, _runs(_record()), summary="Una frase.")
    assert '!!! note "Sintesi in prosa generata da un modello (non autorevole)"' in pagina
    assert "    Una frase." in pagina


def _book(tmp_path: Path) -> tuple[Path, Path, Path]:
    cartella = tmp_path / "book" / "registro"
    config = tmp_path / "zensical.toml"
    config.write_text(f"nav = [\n    {core.INIZIO_NAV}\n    {core.FINE_NAV}\n]\n", "utf-8")
    misure = tmp_path / "misure"
    misure.mkdir()
    (misure / "backtest_x.provenienza.json").write_text(
        json.dumps({"generato": "2026-12-01T10:00:00+00:00", "commit": "c0ffee1234"}), "utf-8"
    )
    (misure / "rotto.provenienza.json").write_text("{", "utf-8")
    return cartella, config, misure


async def test_scrivere_due_volte_non_cambia_niente(tmp_path: Path) -> None:
    cartella, config, misure = _book(tmp_path)
    pagine = await lab_book.build([_record()], misure=misure, summary=False)

    assert "backtest_x.md" in pagine["issue-712.md"]
    primi = lab_book.write(pagine, cartella, config, check=False)
    assert len(primi) == 3
    assert lab_book.write(pagine, cartella, config, check=True) == []
    assert lab_book.write(pagine, cartella, config, check=False) == []

    # Una pagina che non esce più si toglie.
    (cartella / "issue-999.md").write_text("vecchia", "utf-8")
    assert lab_book.write(pagine, cartella, config, check=True) == [str(cartella / "issue-999.md")]
    lab_book.write(pagine, cartella, config, check=False)
    assert not (cartella / "issue-999.md").exists()


async def test_la_sintesi_passa_dal_filtro_e_non_e_chiamata_se_spenta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, misure = _book(tmp_path)
    chiamate: list[str] = []

    async def _finta(pagina: str) -> str | None:
        chiamate.append(pagina)
        return "Sintesi."

    monkeypatch.setattr(lab_book, "summarise", _finta)
    spenta = await lab_book.build([_record()], misure=misure, summary=False)
    assert chiamate == []
    accesa = await lab_book.build([_record()], misure=misure, summary=True)
    assert len(chiamate) == 1
    assert "    Sintesi." in accesa["issue-712.md"]
    assert accesa["index.md"] == spenta["index.md"]


async def test_un_modello_che_inventa_numeri_si_scarta(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Client:
        async def chat(self, *_a: Any, **_k: Any) -> str:
            return "Colti il 99 % degli eventi."

    class _Factory:
        def create(self, _ruolo: str) -> _Client:
            return _Client()

    from limen.agents.llm_factory import resolver

    monkeypatch.setattr(resolver, "resolve_llm_factory", lambda: _Factory())
    assert await lab_book.summarise("colti 81 su 120") is None


def test_lab_libro_e_un_azione_del_parser() -> None:
    import argparse

    p = argparse.ArgumentParser()
    lab.aggiungi_parser(p.add_subparsers(dest="cmd"))
    args = p.parse_args(["lab", "book", "--check"])
    assert args.azione == "book"
    assert args.controlla is True
    assert args.cartella == "docs/book/registro"


def test_la_sintesi_e_spenta_di_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.config.settings import LabSettings

    monkeypatch.delenv("LAB__BOOK_SUMMARY", raising=False)
    assert LabSettings().book_summary is False
