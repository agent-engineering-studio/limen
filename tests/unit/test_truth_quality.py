"""Indipendenza e qualità della verità del laboratorio (#874)."""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from limen.cli import catalogo_verita as cli_cv
from limen.cli.catalogo_verita import csv_gz
from limen.core import catalogo_verita as cv
from limen.core import truth_quality as tq_mod
from limen.core.lab import valida
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import (
    TruthFilters,
    audit_json,
    audit_markdown,
    build_catalogue,
    event_quality,
    independence_audit,
    independent_reports,
    load_truth_quality,
    origins,
    truth_quality,
)
from limen.data.repos.catalogo_verita_repo import Lettura

CFG = cv.configurazione()
TQ = truth_quality()


def _s(
    fonte: str,
    quando: datetime,
    istat: str = "010025",
    *,
    hazard: HazardType = HazardType.LANDSLIDE,
    regione: str = "it-liguria",
    p_ora: str | None = "T3",
    p_luogo: str | None = "P10",
    outlets: int = 1,
    authority: bool = False,
) -> cv.Segnalazione:
    return cv.Segnalazione(
        hazard=hazard,
        fonte=fonte,
        chiave=f"{fonte}-{quando:%Y%m%d%H}-{istat}",
        quando=quando,
        istat=istat,
        regione=regione,
        precisione_ora=p_ora,
        precisione_luogo=p_luogo,
        outlets=outlets,
        authority=authority,
    )


def _d(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


#: Un catalogo piccolo ma con tutti i casi: doppioni fra fonti, fonti tarate
#: dentro e fuori dagli anni e dalle regioni del fit, episodi, tre pericoli.
FIXTURE: list[cv.Segnalazione] = [
    # Incendi in prova (2021-2025). EFFIS 2022 è tarata (fuel, 2021-23).
    _s(
        "effis",
        _d(2022, 7, 10),
        "075035",
        hazard=HazardType.WILDFIRE,
        regione="it-puglia",
        p_luogo="P1",
    ),
    _s(
        "catasti",
        _d(2022, 7, 10, 18),
        "075035",
        hazard=HazardType.WILDFIRE,
        regione="it-puglia",
        p_luogo="P1",
    ),
    _s(
        "effis",
        _d(2022, 8, 20),
        "076001",
        hazard=HazardType.WILDFIRE,
        regione="it-basilicata",
        p_luogo="P1",
    ),
    # EFFIS 2024: fuori dagli anni del fuel, ma alerts.min_predisposition non
    # ha anni scritti: resta contaminata.
    _s("effis", _d(2024, 8, 1), "076001", hazard=HazardType.WILDFIRE, regione="it-basilicata"),
    _s(
        "cronaca",
        _d(2024, 9, 1),
        "076002",
        hazard=HazardType.WILDFIRE,
        regione="it-basilicata",
        p_ora="T1",
        outlets=3,
    ),
    # Alluvioni in prova: EMS in Emilia-Romagna 2024 tarata, in Liguria no
    # tranne per il gate degli avvisi, senza anni: tarata anche lei.
    _s(
        "ems",
        _d(2024, 10, 18),
        "037006",
        hazard=HazardType.FLOOD,
        regione="it-emilia-romagna",
        p_luogo="P1",
    ),
    _s(
        "cronaca",
        _d(2025, 11, 3),
        "010025",
        hazard=HazardType.FLOOD,
        regione="it-liguria",
        p_ora="T2",
        p_luogo="P1",
        outlets=2,
        authority=True,
    ),
    # Frane in prova (2020-2024): e-ITALICA tarata sempre, FraneItalia mai.
    _s("NR", _d(2021, 1, 5), "010025"),
    _s("franeitalia", _d(2021, 1, 5, 20), "010025"),
    _s("IR", _d(2022, 3, 1), "010030"),
    _s("franeitalia", _d(2023, 11, 1), "015146", regione="it-lombardia", p_ora="T1", p_luogo="P1"),
    # Frane in calibrazione.
    _s("NR", _d(2015, 2, 1), "010025"),
]


def test_lo_yaml_versionato_si_carica_e_copre_ogni_taratura_dichiarata() -> None:
    assert TQ.version >= 1
    dichiarate = {n for n, f in CFG.fonti.items() if f.usata_per_tarare}
    assert dichiarate <= set(TQ.calibration_use)
    assert set(TQ.calibration_use) <= set(CFG.fonti)
    assert set(TQ.source_kind) <= set(CFG.fonti)
    for uses in TQ.calibration_use.values():
        for u in uses:
            assert u.hazard in CFG.periodi
            assert Path(cv.__file__).parent.parent.joinpath("config", u.yaml).exists()


def test_effis_e_tarata_solo_dove_e_quando() -> None:
    w = HazardType.WILDFIRE
    fuel_2022 = tq_mod.tainting_uses("effis", w, date(2022, 7, 1), "it-puglia", TQ)
    assert {k for u in fuel_2022 for k in u.keys} == {"fuel", "alerts.min_predisposition"}
    fuel_2024 = tq_mod.tainting_uses("effis", w, date(2024, 7, 1), "it-puglia", TQ)
    assert {k for u in fuel_2024 for k in u.keys} == {"alerts.min_predisposition"}
    assert tq_mod.tainting_uses("catasti", w, date(2022, 7, 1), "it-puglia", TQ) == []
    # Il pericolo conta: EFFIS non ha tarato niente delle frane.
    assert tq_mod.tainting_uses("effis", HazardType.LANDSLIDE, date(2022, 7, 1), "x", TQ) == []


def test_le_regioni_del_fit_contano() -> None:
    testo = """
version: 1
calibration_use:
  ems:
    - {hazard: flood, yaml: hazards/flood.yaml, keys: [pluvial.threshold_mm],
       period: ["2023-01-01", "2025-12-31"], regions: [it-toscana], reference: x}
source_kind: {}
points: {time: {}, place: {}, kind: {}, extra_outlet: 1, max_outlet_points: 2}
"""
    tq = load_truth_quality(testo)
    f = HazardType.FLOOD
    assert tq_mod.independent_source("ems", f, date(2024, 1, 1), "it-liguria", CFG, tq)
    assert not tq_mod.independent_source("ems", f, date(2024, 1, 1), "it-toscana", CFG, tq)
    assert tq_mod.independent_source("ems", f, date(2026, 1, 1), "it-toscana", CFG, tq)


def test_un_periodo_rovesciato_non_si_carica() -> None:
    testo = """
version: 1
calibration_use:
  ems:
    - {hazard: flood, yaml: hazards/flood.yaml, keys: [k], period: ["2025-01-01", "2023-01-01"],
       reference: x}
source_kind: {}
points: {time: {}, place: {}, kind: {}, extra_outlet: 1, max_outlet_points: 2}
"""
    with pytest.raises(ValueError, match="inizio dopo la fine"):
        load_truth_quality(testo)


def test_independent_only_toglie_le_segnalazioni_tarate_e_tiene_le_conferme() -> None:
    tenute = {(r.fonte, r.quando) for r in independent_reports(FIXTURE, CFG, TQ)}
    assert ("catasti", _d(2022, 7, 10, 18)) in tenute
    assert all(f not in {"effis", "ems", "NR", "IR"} for f, _ in tenute)
    eventi = build_catalogue(FIXTURE, CFG, TruthFilters(independent_only=True), TQ)
    # L'incendio del 10/7/2022 resta, perché lo vede anche il catasto.
    assert any(e.istat == "075035" and e.fonti == ("catasti",) for e in eventi)
    # La frana del 5/1/2021 resta per FraneItalia; quella del 2022 (solo IR) no.
    assert any(e.istat == "010025" and e.quando.year == 2021 for e in eventi)
    assert not any(e.istat == "010030" for e in eventi)


def test_l_audit_conta_gli_episodi_indipendenti_per_pericolo_e_periodo() -> None:
    audit = independence_audit(FIXTURE, CFG, TQ)
    per = {(p.hazard, p.period): p for p in audit.periods}
    frane_prova = per[("landslide", "prova")]
    # Tre episodi (Liguria 2021, Liguria 2022, Lombardia 2023): il 2022 è solo IR.
    assert (frane_prova.episodes, frane_prova.independent_episodes) == (3, 2)
    assert frane_prova.independent_share == pytest.approx(2 / 3)
    assert per[("landslide", "calibrazione")].independent_episodes == 0
    incendi = per[("wildfire", "prova")]
    assert (incendi.episodes, incendi.independent_episodes) == (4, 2)
    alluvioni = per[("flood", "prova")]
    assert (alluvioni.episodes, alluvioni.independent_episodes) == (2, 1)
    fonti = {s.name: s for s in audit.sources}
    assert fonti["effis"].declared_in_catalogue and not fonti["effis"].undeclared_in_catalogue
    # EMS ed e-ITALICA sono tarate ma il catalogo non lo dice: l'audit lo segnala.
    assert fonti["ems"].undeclared_in_catalogue and fonti["NR"].undeclared_in_catalogue
    assert fonti["effis"].tainted_events_per_period == {"prova": 3}
    assert fonti["catasti"].tainted_events_per_period == {}
    assert audit.periods[0].episodes_min_quality is None


def test_l_audit_si_scrive_in_json_e_markdown() -> None:
    audit = independence_audit(FIXTURE, CFG, TQ, min_quality=6)
    corpo = audit_json(audit, catalogue_fingerprint="abc")
    testo = json.dumps(corpo, ensure_ascii=False)
    assert corpo["catalogue_fingerprint"] == "abc"
    assert '"keys": ["fuel"]' in testo
    md = audit_markdown(audit, catalogue_fingerprint="abc")
    assert "**non dichiarata**" in md and "qualità ≥ 6" in md
    assert "66.7 %" in md


def test_la_qualita_somma_ora_luogo_tipo_e_conferme() -> None:
    eventi = cv.deduplica(FIXTURE, CFG)
    idx = origins(FIXTURE)
    q = {(e.hazard.value, e.istat, e.quando.year): event_quality(e, idx, TQ) for e in eventi}
    # Incendio 2022 a 075035: T3 (1) + P1 (3) + ente (2) + due fonti (1).
    assert q[("wildfire", "075035", 2022)] == 7
    # Cronaca incendi 2024: T1 (3) + P10 (2) + stampa (0) + tre testate (2, il tetto).
    assert q[("wildfire", "076002", 2024)] == 7
    # Cronaca alluvione con un ente fra le fonti: T2 (2) + P1 (3) + ente (2) + 2 testate (1).
    assert q[("flood", "010025", 2025)] == 8
    # Frana solo IR: T3 (1) + P10 (2) + inventario (1) + una fonte (0).
    assert q[("landslide", "010030", 2022)] == 4
    assert TQ.max_score() == 10


def test_lo_yaml_cambia_i_punti() -> None:
    testo = """
version: 1
calibration_use: {}
source_kind: {catasti: press}
points: {time: {T3: 10}, place: {}, kind: {press: 0, authority: 5}, extra_outlet: 0,
         max_outlet_points: 0}
"""
    tq = load_truth_quality(testo)
    [e] = [e for e in cv.deduplica(FIXTURE, CFG) if e.istat == "075035"]
    # EFFIS resta `press` di default; catasti è stato riclassificato: 10 + 0.
    assert event_quality(e, origins(FIXTURE), tq) == 10


def test_min_quality_tiene_solo_gli_eventi_sopra_soglia() -> None:
    idx = origins(FIXTURE)
    eventi = build_catalogue(FIXTURE, CFG, TruthFilters(min_quality=7), TQ)
    assert eventi and all(event_quality(e, idx, TQ) >= 7 for e in eventi)
    assert len(eventi) < len(cv.deduplica(FIXTURE, CFG))


def test_i_filtri_si_leggono_dall_ambiente() -> None:
    assert not TruthFilters.from_env({}).active
    assert not TruthFilters.from_env({"LIMEN_TRUTH_INDEPENDENT_ONLY": "0"}).active
    assert not TruthFilters.from_env({"LIMEN_TRUTH_MIN_QUALITY": " "}).active
    f = TruthFilters.from_env({"LIMEN_TRUTH_INDEPENDENT_ONLY": "1", "LIMEN_TRUTH_MIN_QUALITY": "5"})
    assert f == TruthFilters(independent_only=True, min_quality=5)


#: SHA-256 del CSV di FIXTURE calcolato su origin/main prima della #874: i
#: filtri spenti non devono spostare il catalogo di un byte.
_CSV_SHA_PRIMA = "cab0a04306ae06f3d7fd46376ee40ae922405713a9d257fb40c3f41ed554a169"


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"LIMEN_TRUTH_INDEPENDENT_ONLY": "", "LIMEN_TRUTH_MIN_QUALITY": ""},
        {"LIMEN_TRUTH_INDEPENDENT_ONLY": "0"},
    ],
)
def test_con_i_filtri_spenti_il_catalogo_e_identico_al_byte(env: dict[str, str]) -> None:
    prima = cv.episodi(cv.deduplica(FIXTURE, CFG), CFG)
    dopo = build_catalogue(FIXTURE, CFG, TruthFilters.from_env(env))
    assert csv_gz(dopo) == csv_gz(prima)
    assert cv.impronta(dopo, CFG) == cv.impronta(prima, CFG)
    # Sul CSV, non sul gzip: i byte compressi cambiano con la zlib (macOS vs Linux).
    assert hashlib.sha256(gzip.decompress(csv_gz(dopo))).hexdigest() == _CSV_SHA_PRIMA


async def test_catalogo_verita_coi_filtri_spenti_scrive_gli_stessi_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIMEN_TRUTH_INDEPENDENT_ONLY", "")
    monkeypatch.setenv("LIMEN_TRUTH_MIN_QUALITY", "")

    @asynccontextmanager
    async def _pool() -> AsyncIterator[None]:
        yield None

    async def _leggi() -> Lettura:
        return Lettura(segnalazioni=list(FIXTURE), fuori_dai_comuni={})

    monkeypatch.setattr(cli_cv, "lifespan_pool", _pool)
    monkeypatch.setattr(cli_cv.catalogo_verita_repo, "leggi", _leggi)
    monkeypatch.setattr(cli_cv, "REPORTS_DIR", tmp_path)
    assert await cli_cv.run() == 0
    [manifest] = tmp_path.glob("*.manifest.json")
    m = json.loads(manifest.read_text(encoding="utf-8"))
    assert "filtri_verita" not in m
    atteso = csv_gz(cv.episodi(cv.deduplica(FIXTURE, CFG), CFG))
    assert (tmp_path / m["catalogo"]).read_bytes() == atteso

    monkeypatch.setenv("LIMEN_TRUTH_INDEPENDENT_ONLY", "1")
    assert await cli_cv.run() == 0
    filtrati = [json.loads(p.read_text(encoding="utf-8")) for p in tmp_path.glob("*.manifest.json")]
    assert any(x.get("filtri_verita", {}).get("independent_only") for x in filtrati)


def test_il_laboratorio_accetta_le_variabili_della_verita() -> None:
    on = {"LIMEN_TRUTH_INDEPENDENT_ONLY": "1", "LIMEN_TRUTH_MIN_QUALITY": "6"}
    assert valida("catalogo-verita", on, []) == on
    assert valida("truth-audit", {"LIMEN_TRUTH_MIN_QUALITY": "6"}, [])
    assert valida("benchmark", {"LIMEN_BENCHMARK_SERIE": "/var/lib/limen/reports/x", **on}, [])
    with pytest.raises(ValueError):
        valida("catalogo-verita", {"LIMEN_TRUTH_MIN_QUALITY": "99"}, [])
    with pytest.raises(ValueError):
        valida("backtest", {"LIMEN_BACKTEST_AOI": "it-liguria", **on}, [])
