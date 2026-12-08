"""La qualità delle evidenze satellitari (#830): regole dallo YAML, metadato del
catalogo e dell'atlante che non sposta niente, misura divisa per strato."""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from limen.cli import catalogo_verita as cli_cv
from limen.cli import eo_quality_report as cli_eo
from limen.cli.catalogo_verita import csv_gz
from limen.core import benchmark as bm
from limen.core import catalogo_verita as cv
from limen.core import eo_quality as eoq
from limen.core.lab import valida
from limen.core.models.hazard import HazardType
from limen.data.repos.catalogo_verita_repo import Lettura

CFG = cv.configurazione()
EO = eoq.eo_quality_config()


def _d(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


def _s(
    fonte: str,
    chiave: str,
    quando: datetime,
    istat: str,
    *,
    hazard: HazardType,
    regione: str = "it-liguria",
    p_ora: str | None = "T3",
    p_luogo: str | None = "P1",
) -> cv.Segnalazione:
    return cv.Segnalazione(
        hazard=hazard,
        fonte=fonte,
        chiave=chiave,
        quando=quando,
        istat=istat,
        regione=regione,
        precisione_ora=p_ora,
        precisione_luogo=p_luogo,
    )


F, W, L = HazardType.FLOOD, HazardType.WILDFIRE, HazardType.LANDSLIDE

#: Alluvioni EMS (una fusa con la cronaca), incendi EFFIS e catasti, una frana.
FIXTURE: list[cv.Segnalazione] = [
    _s("ems", "EMSR800:010025", _d(2025, 3, 10), "010025", hazard=F),
    _s("cronaca", "alluvione-ge:010025", _d(2025, 3, 10, 18), "010025", hazard=F, p_ora="T1"),
    _s("ems", "EMSR801:010030", _d(2025, 4, 2), "010030", hazard=F),
    _s("cronaca", "alluvione-sp:011015", _d(2025, 4, 3), "011015", hazard=F),
    _s("effis", "991", _d(2022, 7, 10), "075035", hazard=W, regione="it-puglia"),
    _s("catasti", "c-1", _d(2022, 7, 10, 18), "075035", hazard=W, regione="it-puglia"),
    _s("effis", "992", _d(2023, 8, 1), "076001", hazard=W, regione="it-basilicata"),
    _s("franeitalia", "f-1", _d(2021, 1, 5), "010025", hazard=L, p_luogo="P10"),
]

OSSERVAZIONI: dict[tuple[str, str], eoq.EoObservation] = {
    ("ems", "EMSR800:010025"): eoq.ems_observation(
        event_time=_d(2025, 3, 10, 0),
        observed_time=_d(2025, 3, 11, 5),
        made_from=[{"sensor": "COSMO-SkyMed", "sensor_type": "SAR", "resolution_class": "VHR2"}],
    ),
    ("ems", "EMSR801:010030"): eoq.ems_observation(
        event_time=_d(2025, 4, 1, 0),
        observed_time=_d(2025, 4, 9, 10),
        made_from=[],
        independent=False,
        verdict="to check",
    ),
    ("effis", "991"): eoq.effis_observation(area_ha=120.0, firms_hotspots=7),
    ("effis", "992"): eoq.effis_observation(area_ha=12.0, firms_hotspots=0),
}


# --- Le regole -----------------------------------------------------------------


def test_lo_yaml_si_carica_e_ha_il_massimo_dichiarato() -> None:
    assert EO.version >= 1
    assert EO.max_score() == 3 + 3 + 2 + 2 + 1
    assert set(EO.sources) == set(eoq.EO_SOURCES)
    assert set(EO.atlas_sources) <= set(eoq.EO_SOURCES)


def test_uno_yaml_incoerente_non_si_carica() -> None:
    testo = eoq.config_text().replace("high: 8", "high: 2")
    with pytest.raises(ValueError, match="medium sopra high"):
        eoq.load_eo_quality(testo)
    testo = eoq.config_text().replace(
        "lag_hours: [[24, 3], [72, 2]", "lag_hours: [[96, 3], [72, 2]"
    )
    with pytest.raises(ValueError, match="lag_hours"):
        eoq.load_eo_quality(testo)


def test_un_radar_ad_alta_risoluzione_del_giorno_dopo_e_buono() -> None:
    q = eoq.assess(OSSERVAZIONI[("ems", "EMSR800:010025")], EO)
    assert q.sensor == "COSMO-SkyMed" and q.sensor_type == "sar"
    assert q.lag_hours == 29.0
    # VHR2: 4 m su 1000 → 3; 29 h → 2; radar: nubi non applicabili 2; copertura
    # ignota 1; nessuna conferma 0; limite radar sull'acqua bassa, meno 1.
    assert q.resolution_m == 4 and q.score == 2 + 3 + 2 + 1 + 0 - 1
    assert q.flags == ("sar_flood_shallow_urban_vegetation",)
    assert q.same_image_s1 is False
    assert q.quality_class == "medium"


def test_una_mappa_sul_sentinel_1_da_riguardare_e_tardiva_scende() -> None:
    q = eoq.assess(OSSERVAZIONI[("ems", "EMSR801:010030")], EO)
    # Il sensore viene dal vaglio radar (`independent = false`), non da made_from.
    assert q.same_image_s1 is True and q.sensor_type == "sar"
    assert q.lag_hours is not None and q.lag_hours > 168
    assert {"same_image_sentinel1", "ems_verdict_to_check"} <= set(q.flags)
    assert q.quality_class == "low"


def test_effis_e_firms_confidenza_e_area_minima() -> None:
    grande = eoq.assess(OSSERVAZIONI[("effis", "991")], EO)
    piccolo = eoq.assess(OSSERVAZIONI[("effis", "992")], EO)
    assert grande.resolution_m == 250 and grande.lag_hours is None
    assert grande.score == piccolo.score + 1 + 1  # conferma FIRMS e area sopra soglia
    assert "effis_below_min_area" in piccolo.flags
    assert eoq.firms_confidence("l", EO) == "low"
    assert eoq.firms_confidence("85", EO) == "high"
    assert eoq.firms_confidence("50", EO) == "nominal"
    assert eoq.firms_confidence("nan", EO) is None
    viirs = eoq.firms_observation(
        satellite="N", instrument="VIIRS", confidence="l", acquired_at=_d(2024, 8, 1)
    )
    q = eoq.assess(viirs, EO)
    assert q.resolution_m == 375 and q.confidence == "low"
    assert "firms_low_confidence" in q.flags
    modis = eoq.assess(
        eoq.firms_observation(
            satellite="Aqua", instrument="MODIS", confidence="90", acquired_at=_d(2024, 8, 1)
        ),
        EO,
    )
    assert "coarser_than_cell" not in modis.flags and modis.resolution_ratio == 1.0


def test_egms_copertura_e_ritardo() -> None:
    obs = eoq.egms_observation(
        scatterers=10,
        period_end=date(2024, 1, 1),
        event_time=_d(2024, 1, 2, 0),
        expected_scatterers=20,
    )
    q = eoq.assess(obs, EO)
    assert q.coverage == 0.5 and q.lag_hours == -24.0
    assert "acquired_before_event" in q.flags and "egms_line_of_sight" in q.flags


def test_l_ottico_nuvoloso_e_il_flag_delle_nubi() -> None:
    obs = eoq.EoObservation(
        source="ems",
        hazard=F,
        sensors=("Sentinel-2A",),
        cloud_cover=0.6,
        coverage=0.95,
        event_time=_d(2024, 1, 1),
        acquisition_time=_d(2024, 1, 1, 20),
    )
    q = eoq.assess(obs, EO)
    assert q.sensor_type == "optical" and q.resolution_m == 10
    assert q.score == 3 + 3 + 0 + 2 + 0 - 1
    assert "optical_flood_cloud_gaps" in q.flags


def test_lo_yaml_cambia_i_pesi() -> None:
    testo = eoq.config_text().replace(
        'penalty: 1\n    note: "il radar', 'penalty: 5\n    note: "il radar'
    )
    cfg = eoq.load_eo_quality(testo)
    assert eoq.assess(OSSERVAZIONI[("ems", "EMSR800:010025")], cfg).score == 8 - 5


# --- Il catalogo -----------------------------------------------------------------


def test_i_gruppi_dei_doppioni_ridanno_la_deduplica() -> None:
    gruppi = cv.gruppi_doppioni(FIXTURE, CFG)
    rifatti = sorted(
        (cv.fondi(g, CFG) for g in gruppi), key=lambda e: (e.hazard.value, e.quando, e.istat)
    )
    assert rifatti == cv.deduplica(FIXTURE, CFG)


def test_l_evidenza_segue_l_evento_anche_se_fusa_nella_cronaca() -> None:
    ev = eoq.catalogue_evidence(FIXTURE, CFG, OSSERVAZIONI, EO)
    eventi = cv.episodi(cv.deduplica(FIXTURE, CFG), CFG)
    genova = next(e for e in eventi if e.istat == "010025" and e.hazard is F)
    # La cronaca (T1) è la riga tenuta; l'area EMS fusa resta la sua evidenza.
    assert genova.fonte == "cronaca"
    assert ev[eoq.event_key(genova)].quality.sensor == "COSMO-SkyMed"
    spezia = next(e for e in eventi if e.istat == "011015")
    assert eoq.event_key(spezia) not in ev
    frana = next(e for e in eventi if e.hazard is L)
    assert eoq.event_key(frana) not in ev
    righe = eoq.sidecar_rows(eventi, ev)
    assert len(righe) == 4
    testo = gzip.decompress(eoq.sidecar_csv_gz(righe)).decode()
    assert testo.splitlines()[0].split(",") == list(eoq.SIDECAR_COLUMNS)
    assert eoq.sidecar_csv_gz(righe) == eoq.sidecar_csv_gz(righe)
    dist = eoq.distribution(eventi, ev)
    assert dist["source"]["flood:prova"] == {"ems": 2, "no_eo": 1}


#: SHA-256 del CSV di FIXTURE calcolato con ``core/catalogo_verita.py`` di
#: origin/main prima della #830: la qualità EO non sposta il catalogo di un byte.
_CSV_SHA_PRIMA = "72f56e815a721018b4ac52ecd1f9395923ed10cebf390c56ae14b219f66bb2eb"


def test_il_catalogo_e_identico_al_byte() -> None:
    eventi = cv.episodi(cv.deduplica(FIXTURE, CFG), CFG)
    assert hashlib.sha256(gzip.decompress(csv_gz(eventi))).hexdigest() == _CSV_SHA_PRIMA


def _stub_cli(monkeypatch: pytest.MonkeyPatch, tmp: Path, chiamate: list[str]) -> None:
    @asynccontextmanager
    async def _pool() -> AsyncIterator[None]:
        yield None

    async def _leggi() -> Lettura:
        return Lettura(segnalazioni=list(FIXTURE), fuori_dai_comuni={})

    async def _eo() -> dict[tuple[str, str], eoq.EoObservation]:
        chiamate.append("eo")
        return OSSERVAZIONI

    monkeypatch.setattr(cli_cv, "lifespan_pool", _pool)
    monkeypatch.setattr(cli_cv.catalogo_verita_repo, "leggi", _leggi)
    monkeypatch.setattr(cli_cv.eo_evidence_repo, "leggi", _eo)
    monkeypatch.setattr(cli_cv, "REPORTS_DIR", tmp)


def _senza_provenienza(p: Path) -> dict[str, object]:
    m = json.loads(p.read_text(encoding="utf-8"))
    m.pop("provenienza")
    return dict(m)


async def test_catalogo_verita_senza_e_con_la_qualita_scrive_lo_stesso_catalogo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chiamate: list[str] = []
    spento, acceso = tmp_path / "spento", tmp_path / "acceso"
    spento.mkdir()
    acceso.mkdir()
    monkeypatch.setenv(eoq.CATALOGUE_FLAG, "")
    _stub_cli(monkeypatch, spento, chiamate)
    assert await cli_cv.run() == 0
    assert chiamate == []
    assert not list(spento.glob("*.eo_quality.*"))

    monkeypatch.setenv(eoq.CATALOGUE_FLAG, "1")
    _stub_cli(monkeypatch, acceso, chiamate)
    assert await cli_cv.run() == 0
    assert chiamate == ["eo"]
    [m_spento] = spento.glob("*.manifest.json")
    [m_acceso] = acceso.glob("*.manifest.json")
    assert m_spento.name == m_acceso.name
    assert _senza_provenienza(m_spento) == _senza_provenienza(m_acceso)
    [c_spento] = spento.glob("catalogo_verita_*.csv.gz")
    nome = c_spento.name
    assert (acceso / nome).read_bytes() == c_spento.read_bytes()
    [sidecar] = acceso.glob("*.eo_quality.csv.gz")
    meta = json.loads((acceso / sidecar.name.replace(".csv.gz", ".json")).read_text())
    assert meta["righe"] == 4 and meta["impronta_catalogo"].startswith(nome.split("_")[2][:12])
    assert meta["sha256_csv_gz"] == hashlib.sha256(sidecar.read_bytes()).hexdigest()


def test_la_bandiera_si_legge_dall_ambiente() -> None:
    assert not eoq.catalogue_flag({})
    assert not eoq.catalogue_flag({eoq.CATALOGUE_FLAG: ""})
    assert not eoq.catalogue_flag({eoq.CATALOGUE_FLAG: "0"})
    assert eoq.catalogue_flag({eoq.CATALOGUE_FLAG: " 1 "})


# --- L'atlante -------------------------------------------------------------------


def test_l_atlante_riconosce_le_fonti_satellitari() -> None:
    assert eoq.atlas_evidence(F, [{"testata": "Il Secolo XIX"}], EO) is None
    eo = eoq.atlas_evidence(W, [{"ente": "EFFIS (JRC)"}, {"testata": "ANSA"}], EO)
    assert eo is not None
    assert eo["sources"] == ["effis"] and eo["resolution_m"] == 250
    assert isinstance(eo["flags"], list)
    due = eoq.atlas_evidence(F, [{"ente": "Copernicus EMS"}, {"fonte": "NASA FIRMS"}], EO)
    assert due is not None and due["sources"] == ["ems", "firms"]


# --- La misura stratificata --------------------------------------------------------


def test_roc_auc() -> None:
    assert eoq.roc_auc([True, False], [0.9, 0.1]) == 1.0
    assert eoq.roc_auc([True, False], [0.1, 0.9]) == 0.0
    assert eoq.roc_auc([True, False], [0.5, 0.5]) == 0.5
    assert eoq.roc_auc([True, True], [0.5, 0.5]) is None


def test_i_giorni_seguiti_da_altri_strati_escono() -> None:
    serie = {"a": {date(2025, 1, 1): 0.9, date(2025, 1, 5): 0.1}, "b": {date(2025, 1, 1): 0.8}}
    giorni = eoq.stratum_days(
        serie,
        [("a", date(2025, 1, 1))],
        [("a", date(2025, 1, 1)), ("b", date(2025, 1, 2))],
        [date(2025, 1, 1), date(2025, 1, 5)],
        window_days=3,
    )
    assert giorni.labels == (True, False) and giorni.scores == (0.9, 0.1)


def test_la_misura_divide_gli_esiti_senza_cambiare_la_soglia() -> None:
    eventi = cv.episodi(cv.deduplica(FIXTURE, CFG), CFG)
    ev = eoq.catalogue_evidence(FIXTURE, CFG, OSSERVAZIONI, EO)
    mie = [e for e in eventi if e.hazard is F]
    giorni = [date(2024, 1, 1) + timedelta(days=i) for i in range(500)]
    serie: dict[str, dict[date, float | None]] = {
        c: dict.fromkeys(giorni, 0.05) for c in ("010025", "010030", "011015", "010031")
    }
    # Allerta due giorni prima di Genova; niente prima della Spezia; il resto calmo.
    serie["010025"][date(2025, 3, 8)] = 0.9
    serie["010030"][date(2025, 3, 30)] = 0.04
    serie["010031"][date(2024, 2, 1)] = 0.6
    out = cli_eo.misura(serie, eventi, ev, F, "V1", cfg_catalogo=CFG)
    assert out["calibrated_threshold"] is not None
    per_fonte = out["at_load"]["source"]
    assert set(per_fonte) == {"ems", "no_eo"}
    assert per_fonte["ems"]["events"] == 2 and per_fonte["no_eo"]["events"] == 1
    totale = sum(m["events"] for m in per_fonte.values())
    lettura = bm.leggi(
        "V1",
        serie,
        cli_eo.eventi_veri([e for e in mie if e.periodo == "prova"], F),
        *cli_eo.giorni_dei_periodi({"V1": serie}, F, CFG),
        cli_eo.soglia_pubblica(F),
        bm.protocollo(),
        cli_eo.eventi_veri(mie, F),
    )
    assert lettura.a_carico is not None and totale == len(lettura.a_carico.esiti)
    assert per_fonte["ems"]["hits"] == 1
    assert per_fonte["ems"]["roc_auc"] is not None
    md = cli_eo.corpo_report(
        {
            "hazard": "flood",
            "catalogue_fingerprint": "abc" * 20,
            "eo_quality_version": 1,
            "eo_quality_sha256": "f" * 64,
            "distribution": eoq.distribution(mie, ev),
            "measurement": out,
        }
    )
    assert "| ems | 2 |" in md and "ROC-AUC" in md


def test_il_report_senza_serie_dice_solo_la_distribuzione() -> None:
    md = cli_eo.corpo_report(
        {
            "hazard": "wildfire",
            "catalogue_fingerprint": "0" * 64,
            "eo_quality_version": 1,
            "eo_quality_sha256": "1" * 64,
            "distribution": {"source": {"wildfire:prova": {"effis": 2}}},
            "measurement": None,
        }
    )
    assert "effis 2" in md and "Nessuna serie" in md


async def test_il_comando_scrive_json_e_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for k in ("LIMEN_EO_QUALITY_PERICOLO", "LIMEN_EO_QUALITY_SERIE", "LIMEN_EO_QUALITY_MOTORE"):
        monkeypatch.setenv(k, "")

    @asynccontextmanager
    async def _pool() -> AsyncIterator[None]:
        yield None

    async def _leggi() -> Lettura:
        return Lettura(segnalazioni=list(FIXTURE), fuori_dai_comuni={})

    async def _eo() -> dict[tuple[str, str], eoq.EoObservation]:
        return OSSERVAZIONI

    monkeypatch.setattr(cli_eo, "lifespan_pool", _pool)
    monkeypatch.setattr(cli_eo.catalogo_verita_repo, "leggi", _leggi)
    monkeypatch.setattr(cli_eo.eo_evidence_repo, "leggi", _eo)
    monkeypatch.setattr(cli_eo, "REPORTS_DIR", tmp_path)
    assert await cli_eo.run() == 0
    [j] = [p for p in tmp_path.glob("eo_quality_flood_*.json") if ".provenienza" not in p.name]
    corpo = json.loads(j.read_text())
    assert corpo["events_with_eo"] == 2 and corpo["measurement"] is None
    assert (tmp_path / j.name.replace(".json", ".md")).exists()


def test_il_laboratorio_accetta_le_sue_variabili() -> None:
    ok = {"LIMEN_EO_QUALITY_PERICOLO": "wildfire", "LIMEN_EO_QUALITY_MOTORE": "V1"}
    assert valida("eo-quality-report", ok, []) == ok
    with pytest.raises(ValueError):
        valida("eo-quality-report", {"LIMEN_EO_QUALITY_PERICOLO": "terremoto"}, [])
    with pytest.raises(ValueError):
        valida("eo-quality-report", {"LIMEN_BENCHMARK_PERICOLO": "flood"}, [])
