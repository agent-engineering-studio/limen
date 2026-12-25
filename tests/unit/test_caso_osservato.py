"""Il caso dell'Isarco congelato (#1075): lettura, buchi, canali, rapporto. Senza rete."""

from __future__ import annotations

import json
import shutil
import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest

from limen.cli import case_report
from limen.core import caso_osservato as co

_T0 = datetime(2021, 8, 4, tzinfo=UTC)
_FINESTRA = co.Finestra(inizio=_T0, fine=_T0 + timedelta(hours=1))
_SERIE = co.Serie(stazione="A", variabile="pioggia", passo_minuti=10)


def _t(minuti: int) -> datetime:
    return _T0 + timedelta(minutes=minuti)


def _oss(minuti: int, valore: float | None, registrata: int | None = None) -> co.Osservazione:
    quando = None if registrata is None else _t(registrata)
    return co.Osservazione("A", "pioggia", _t(minuti), valore, ("provincia",), quando)


def _hub(minuti: int, valore: float, **altro: Any) -> dict[str, Any]:
    riga = {
        "scode": "A",
        "tname": "precipitation",
        "tunit": "mm",
        "mperiod": 600,
        "mvalidtime": _t(minuti).strftime("%Y-%m-%d %H:%M:%S.000+0000"),
        "mtransactiontime": _t(minuti + 5).strftime("%Y-%m-%d %H:%M:%S.123+0000"),
        "mvalue": valore,
    }
    return riga | altro


def test_l_ora_locale_diventa_utc_anche_con_l_ora_solare() -> None:
    righe = [
        {"DATE": "2021-08-04T02:00:00CEST", "VALUE": 1},
        {"DATE": "2021-12-04T01:00:00CET", "VALUE": None},
    ]
    estate, inverno = co.leggi_provincia(righe, "A", "pioggia")
    assert estate.istante == _T0 and estate.valore == 1.0
    assert inverno.istante == datetime(2021, 12, 4, tzinfo=UTC) and inverno.valore is None


def test_lo_stesso_dato_su_due_canali_e_una_lettura_sola() -> None:
    hub = co.leggi_hub([_hub(0, 1.0), _hub(10, 2.5), _hub(20, 4.0)], {("A", "pioggia"): 10})
    unite, confronto = co.unisci([_oss(0, 1.0), _oss(10, 2.0)], hub)
    assert [(o.valore, o.canali) for o in unite] == [
        (1.0, ("provincia", "hub")),
        (2.0, ("provincia", "hub")),
        (4.0, ("hub",)),
    ]
    assert confronto == co.Confronto(comuni=2, diverse=1, scarto_massimo=0.5)


def test_i_totali_giornalieri_dell_hub_non_si_sommano() -> None:
    righe = [_hub(0, 1.0), _hub(0, 60.0, mperiod=86400)]
    assert [o.valore for o in co.leggi_hub(righe, {("A", "pioggia"): 10})] == [1.0]


def test_un_unita_sbagliata_ferma_la_lettura() -> None:
    riga = _hub(0, 3.0, tname="water-level", tunit="m³/s")
    with pytest.raises(co.CasoNonIntegroError, match="unità"):
        co.leggi_hub([riga], {("A", "livello"): 10})


def test_un_buco_resta_un_buco() -> None:
    letture = [_oss(0, 0.5), _oss(10, 0.0), _oss(20, None), _oss(50, 1.0)]
    tutte = co.griglia(letture, _SERIE, _FINESTRA)
    assert [o.valore for o in tutte] == [0.5, 0.0, None, None, None, 1.0]
    assert co.copertura(tutte) == co.Copertura(6, 3, ((_t(20), 3),))
    assert co.somma_oraria(tutte, _FINESTRA) == [(_T0, None)]
    assert co.massimo([_oss(0, None)]) is None


def test_un_contatore_azzerato_e_un_buco_nel_contatore() -> None:
    letture = [_oss(0, 5.0), _oss(10, 7.0), _oss(20, 1.5), _oss(30, None), _oss(40, 4.0)]
    letture.append(_oss(50, 4.5))
    assert [o.valore for o in co.dal_contatore(letture)] == [None, 2.0, 1.5, None, None, 0.5]


def test_un_contatore_con_righe_assenti_non_carica_il_buco_su_un_passo() -> None:
    letture = [_oss(0, 5.0), _oss(10, 7.0), _oss(40, 12.0), _oss(50, 12.5)]
    tutte = co.dal_contatore(co.griglia(letture, _SERIE, _FINESTRA))
    assert [o.valore for o in tutte] == [None, 2.0, None, None, None, 0.5]


def test_i_doppioni_dello_stesso_canale_si_contano() -> None:
    lette = [_oss(0, 1.0), _oss(0, 1.0), _oss(10, 99.0), _oss(10, 1.0)]
    unici, doppioni = co.senza_doppioni(lette)
    assert [o.valore for o in unici] == [1.0, 99.0]
    assert doppioni == co.Doppioni(uguali=1, divergenti=1)


def test_un_doppione_che_si_contraddice_toglie_il_go(monkeypatch: pytest.MonkeyPatch) -> None:
    originale = co.leggi_hub

    def con_un_doppione(righe: Any, passi: Any) -> list[co.Osservazione]:
        lette = originale(righe, passi)
        return [*lette, *(replace(o, valore=-1.0) for o in lette[:1])]

    monkeypatch.setattr(co, "leggi_hub", con_un_doppione)
    m, serie = co.leggi_caso(co.CASI / case_report.CASO)
    esito, motivo = case_report.esiti(m, serie)["archivio"]
    assert esito == "INCONCLUSIVE" and "ripetute con un altro valore" in motivo


def test_una_lettura_arrivata_dopo_non_era_utilizzabile() -> None:
    letture = [_oss(0, 1.0, 5), _oss(10, 1.0, 45), _oss(20, 1.0), _oss(30, None), _oss(50, 1.0, 51)]
    assert co.disponibilita(letture, _t(30)) == {
        "utilizzabili": 1,
        "tardive": 1,
        "ignote": 1,
        "mancanti": 1,
    }


def test_lo_snapshot_vero_e_quello_dell_audit() -> None:
    m, serie = co.leggi_caso(co.CASI / case_report.CASO)
    massimi = {k: p.valore for k, s in serie.items() if (p := co.massimo(s.osservazioni))}
    assert massimi["37230PG", "portata"] == 192.0
    assert massimi["32470PG", "portata"] == 42.9
    assert massimi["36750PG", "portata"] == 111.0
    pioggia = serie["37100MS", "pioggia"]
    assert pioggia.copertura.presenti == 576
    assert sum(o.valore or 0 for o in pioggia.osservazioni) == pytest.approx(60.1)
    assert serie["32470PG", "portata"].confronto == co.Confronto(288, 0, 0.0)
    assert serie["37230PG", "portata"].confronto is None
    assert all(not s.copertura.buchi for s in serie.values())
    assert m.previsioni_emesse == []


def _copia(tmp_path: Path) -> Path:
    destinazione = tmp_path / "caso"
    shutil.copytree(co.CASI / case_report.CASO, destinazione)
    return destinazione


def test_un_file_cambiato_si_scopre(tmp_path: Path) -> None:
    caso = _copia(tmp_path)
    shutil.copy(caso / "grezzi/prov_32470PG_Q.json.gz", caso / "grezzi/prov_37230PG_Q.json.gz")
    with pytest.raises(co.CasoNonIntegroError, match="37230PG"):
        co.leggi_caso(caso)


async def test_il_rapporto_si_rifa_uguale_senza_rete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def niente_rete(*_: object, **__: object) -> None:
        raise AssertionError("il rapporto non deve usare la rete")

    monkeypatch.setattr(socket.socket, "connect", niente_rete)
    usciti = []
    for giro in ("a", "b"):
        monkeypatch.setattr(case_report, "REPORTS_DIR", tmp_path / giro)
        assert await case_report.run() == 0
        base = tmp_path / giro / "caso_isarco-2021-08"
        corpo = base.with_suffix(".md").read_text().split("## Provenienza")[0]
        usciti.append((corpo, base.with_suffix(".svg").read_text()))
    assert usciti[0] == usciti[1]
    numeri = json.loads((tmp_path / "a/caso_isarco-2021-08.metriche.json").read_text())
    assert numeri["archive_outcome"] == "GO"
    assert numeri["replay_outcome"] == "INCONCLUSIVE"
    assert numeri["readings_present"] == numeri["readings_expected"] == 6 * 288 + 576


def test_la_figura_del_libro_e_quella_dello_snapshot() -> None:
    m, serie = co.leggi_caso(co.CASI / case_report.CASO)
    disegno = case_report.figura(m, serie)
    libro = Path(__file__).resolve().parents[2] / "docs/book/figure/odh-piena-2021.svg"
    assert libro.read_text(encoding="utf-8") == disegno
    ElementTree.fromstring(disegno)
    assert 'class="mancante"' not in disegno


def test_un_buco_interrompe_la_linea_e_cambia_l_esito(monkeypatch: pytest.MonkeyPatch) -> None:
    originale = co.leggi_provincia

    def con_un_buco(righe: Any, stazione: str, variabile: str) -> list[co.Osservazione]:
        lette = originale(righe, stazione, variabile)
        if (stazione, variabile) != ("37230PG", "portata"):
            return lette
        return [o for o in lette if not _t(600) <= o.istante < _t(660)]

    monkeypatch.setattr(co, "leggi_provincia", con_un_buco)
    m, serie = co.leggi_caso(co.CASI / case_report.CASO)
    assert serie["37230PG", "portata"].copertura.buchi == ((_t(600), 6),)
    disegno = case_report.figura(m, serie)
    assert disegno.count('class="mancante"') == 1
    assert disegno.count("<path") == 4
    assert case_report.esiti(m, serie)["archivio"][0] == "INCONCLUSIVE"
