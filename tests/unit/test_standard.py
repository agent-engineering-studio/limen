"""CAP 1.2 (#499) e OGC API Features (#503): i documenti, senza database."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from limen.core.models.hazard import HazardType
from limen.core.standard import cap, ogc

_C = cap.ComuneInAllerta(
    istat_code="080063",
    name="Reggio di Calabria",
    hazard=HazardType.FLOOD,
    worst_class="High",
    max_score=0.734,
    n_cells=230,
    n_alert=12,
    computed_at=datetime(2026, 11, 9, 13, 5, 7, 123456, tzinfo=UTC),
)


def _testo(xml: bytes, percorso: str) -> str | None:
    ns = {"c": cap.NS}
    return ET.fromstring(xml).findtext(percorso, namespaces=ns)


def test_il_messaggio_non_si_presenta_mai_come_reale() -> None:
    xml = cap.messaggio(_C)
    assert _testo(xml, "c:status") == "Exercise"
    assert "non è un sistema di allertamento ufficiale" in (_testo(xml, "c:note") or "")
    cfg = cap.carica_config().model_dump()
    cfg["status"] = "Actual"
    with pytest.raises(ValidationError):
        cap.ConfigCap.model_validate(cfg)


def test_campi_dalla_classe_ora_di_roma_e_attribuzione() -> None:
    xml = cap.messaggio(_C)
    assert _testo(xml, "c:sent") == "2026-11-09T14:05:07+01:00"
    assert _testo(xml, "c:info/c:expires") == "2026-11-09T17:05:07+01:00"
    assert _testo(xml, "c:info/c:category") == "Met"
    assert _testo(xml, "c:info/c:severity") == "Moderate"
    desc = _testo(xml, "c:info/c:description") or ""
    assert "12 celle da 1 km² su 230" in desc
    assert "0.73" in desc
    assert "Copernicus Emergency Management Service, 2026" in desc
    frana = cap.messaggio(_frana())
    assert "Copernicus" not in (_testo(frana, "c:info/c:description") or "")


def _frana() -> cap.ComuneInAllerta:
    return replace(_C, hazard=HazardType.LANDSLIDE, worst_class="VeryHigh")


def test_identificativo_andata_e_ritorno() -> None:
    ident = cap.identificativo(_C)
    assert ident == "limen-flood-080063-20261109T140507"
    assert cap.da_identificativo(ident) == (HazardType.FLOOD, "080063", "20261109T140507")
    assert cap.da_identificativo("limen-terremoto-1-2") is None
    assert cap.da_identificativo("altro") is None


def test_feed_atom_un_entry_per_comune() -> None:
    feed = cap.feed_atom(
        [_C, _frana()], base_url="https://limen.example/", aggiornato=_C.computed_at
    )
    ns = {"a": "http://www.w3.org/2005/Atom"}
    radice = ET.fromstring(feed)
    links = [e.find("a:link", ns) for e in radice.findall("a:entry", ns)]
    assert [link.get("href") for link in links if link is not None] == [
        "https://limen.example/api/cap/limen-flood-080063-20261109T140507",
        "https://limen.example/api/cap/limen-landslide-080063-20261109T140507",
    ]


def test_ogc_parametri() -> None:
    f = ogc.filtro(bbox="10,40,12,42", datetime_="2026-11-01T00:00:00Z/..", limit=5000, offset=3)
    assert f.bbox == (10.0, 40.0, 12.0, 42.0)
    assert f.dal == datetime(2026, 11, 1, tzinfo=UTC)
    assert f.al is None
    assert f.limit == ogc.LIMITE_MASSIMO
    assert ogc.filtro(bbox=None, datetime_=None, limit=None, offset=None).limit == 10
    for kw in (
        {"bbox": "12,40,10,42"},
        {"bbox": "a,b,c,d"},
        {"datetime_": "ieri"},
        {"datetime_": "2026-11-01T00:00:00"},
        {"limit": 0},
        {"offset": -1},
    ):
        args: dict[str, Any] = {"bbox": None, "datetime_": None, "limit": None, "offset": None}
        args.update(kw)
        with pytest.raises(ogc.ParametroNonValidoError):
            ogc.filtro(**args)


def test_ogc_collezione_e_pagina() -> None:
    assert ogc.da_id_collezione("comuni-wildfire") is HazardType.WILDFIRE
    assert ogc.da_id_collezione("celle-wildfire") is None
    col = ogc.collezione("http://x/api/ogc", HazardType.FLOOD, anno=2026)
    assert "Copernicus" in col["attribution"]
    assert (
        "Copernicus"
        not in ogc.collezione("http://x/api/ogc", HazardType.WILDFIRE, anno=2026)["attribution"]
    )
    f = ogc.filtro(bbox=None, datetime_=None, limit=1, offset=0)
    riga = {"istat_code": "1", "computed_at": _C.computed_at, "geometry": None}
    p = ogc.pagina(
        [riga],
        totale=3,
        base="http://x/api/ogc",
        id_collezione_="comuni-flood",
        f=f,
        query="limit=1&bbox=1,2,3,4",
        adesso=_C.computed_at,
    )
    assert p["features"][0]["properties"]["computed_at"] == "2026-11-09T13:05:07.123456+00:00"
    nxt = next(link["href"] for link in p["links"] if link["rel"] == "next")
    assert nxt == "http://x/api/ogc/collections/comuni-flood/items?bbox=1,2,3,4&limit=1&offset=1"


# --- CAP della situazione (#618) ----------------------------------------------

#: I campi che CAP 1.2 richiede (OASIS, §3.2), in ``alert`` e in ogni ``info``.
_CAP_ALERT = ("identifier", "sender", "sent", "status", "msgType", "scope")
_CAP_INFO = ("category", "event", "urgency", "severity", "certainty")
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}")
_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")


def _infos(xml: bytes) -> dict[str, ET.Element]:
    root = ET.fromstring(xml)
    ns = {"c": cap.NS}
    return {
        next(h.value for h in HazardType if cap.carica_config().pericoli[h].event == e): i
        for i in root.findall("c:info", ns)
        if (e := i.findtext("c:event", namespaces=ns)) is not None
    }


def _situazioni() -> dict[str, Any]:
    from tests.unit.test_situation import build, build_area

    return {"comune": build(), "cell": build_area("cell"), "aoi": build_area("aoi")}


@pytest.mark.parametrize("kind", ["comune", "cell", "aoi"])
def test_cap_della_situazione_ha_i_campi_richiesti(kind: str) -> None:
    s = _situazioni()[kind]
    xml = cap.messaggio_situazione(s)
    root = ET.fromstring(xml)
    assert root.tag == f"{{{cap.NS}}}alert"
    for campo in _CAP_ALERT:
        assert _testo(xml, f"c:{campo}"), campo
    assert _testo(xml, "c:status") == "Exercise" and _testo(xml, "c:msgType") == "Alert"
    infos = _infos(xml)
    assert set(infos) == {h.hazard for h in s.hazards}
    ns = {"c": cap.NS}
    for info in infos.values():
        for campo in _CAP_INFO:
            assert info.findtext(f"c:{campo}", namespaces=ns), campo
        assert info.findtext("c:area/c:areaDesc", namespaces=ns) == s.object.label
        assert info.findtext("c:web", namespaces=ns) == s.object.url
    area = next(iter(infos.values())).find("c:area", ns)
    assert area is not None
    if kind == "comune":
        assert area.findtext("c:geocode/c:value", namespaces=ns) == "063049"
    elif kind == "cell":
        # CAP: «lat,lon» separati da spazi, anello chiuso, almeno 4 punti.
        punti = (area.findtext("c:polygon", namespaces=ns) or "").split()
        assert punti[0] == punti[-1] == "0.4,1.5" and len(punti) >= 4
    else:
        assert area.findtext("c:circle", namespaces=ns) == "1.0,1.0 157.3"


def test_cap_della_situazione_mappa_la_classe_dal_yaml() -> None:
    s = _situazioni()["cell"]
    base = cap.carica_config()
    infos = _infos(cap.messaggio_situazione(s))
    ns = {"c": cap.NS}
    frana = infos["landslide"]
    attesi = base.situazione.classi["High"]
    assert frana.findtext("c:severity", namespaces=ns) == attesi.severity
    assert frana.findtext("c:urgency", namespaces=ns) == attesi.urgency
    # Non misurato: «Unknown» dal file, mai la classe più bassa.
    fuoco = infos["wildfire"]
    assert fuoco.findtext("c:severity", namespaces=ns) == "Unknown"
    assert "non misurato" in (fuoco.findtext("c:headline", namespaces=ns) or "")
    assert "non vuol dire assenza di pericolo" in (
        fuoco.findtext("c:description", namespaces=ns) or ""
    )
    # Un'altra mappatura nel file ⇒ un altro messaggio: nessuna costante nel codice.
    cfg = base.model_dump()
    cfg["situazione"]["classi"]["High"] = {
        "urgency": "Immediate",
        "severity": "Extreme",
        "certainty": "Observed",
    }
    cfg["situazione"]["non_misurato"]["certainty"] = "Unlikely"
    altro = _infos(cap.messaggio_situazione(s, cap.ConfigCap.model_validate(cfg)))
    assert altro["landslide"].findtext("c:severity", namespaces=ns) == "Extreme"
    assert altro["landslide"].findtext("c:urgency", namespaces=ns) == "Immediate"
    assert altro["wildfire"].findtext("c:certainty", namespaces=ns) == "Unlikely"


def test_cap_della_situazione_alluvione_non_e_un_avviso_di_piena() -> None:
    ns = {"c": cap.NS}
    for s in (_situazioni()["comune"], _situazioni()["aoi"]):
        desc = _infos(cap.messaggio_situazione(s))["flood"].findtext("c:description", namespaces=ns)
        assert desc is not None
        assert "Copernicus Emergency Management Service" in desc
        assert "Non è un avviso di piena." in desc


def test_cap_regione_quasi_tutta_non_misurata_esce_unknown() -> None:
    from tests.unit.test_situation import AOI, build_area

    poco = {
        **AOI,
        "hazards": {
            "landslide": {
                "measured": True,
                "class": "Low",
                "score": 0.12,
                "cells": 10,
                "unmeasured_cells": 9,
            }
        },
    }
    ns = {"c": cap.NS}
    info = _infos(cap.messaggio_situazione(build_area("aoi", poco)))["landslide"]
    assert info.findtext("c:certainty", namespaces=ns) == "Unknown"
    assert "in gran parte non misurato" in (info.findtext("c:headline", namespaces=ns) or "")
    assert "9 celle su 10 senza il dato" in (info.findtext("c:description", namespaces=ns) or "")


def test_cap_della_situazione_vuole_tutte_le_classi() -> None:
    cfg = cap.carica_config().model_dump()
    del cfg["situazione"]["classi"]["Low"]
    with pytest.raises(ValidationError):
        cap.ConfigCap.model_validate(cfg)


@pytest.mark.parametrize("kind", ["comune", "cell", "aoi"])
def test_cap_della_situazione_non_inventa_cifre(kind: str) -> None:
    """Ogni numero di titoli e descrizioni sta nella situazione (o nell'attribuzione)."""
    s = _situazioni()[kind]
    ns = {"c": cap.NS}
    nella_situazione = set(_NUMERO.findall(s.model_dump_json()))
    for info in _infos(cap.messaggio_situazione(s)).values():
        for campo in ("headline", "description"):
            testo = _ISO.sub("", info.findtext(f"c:{campo}", namespaces=ns) or "")
            for numero in _NUMERO.findall(testo):
                assert numero.replace(",", ".") in nella_situazione | {"1"}, (campo, numero)
