"""Il dossier PDF del workspace (#848): impaginazione, raccolta, endpoint (senza DB)."""

from __future__ import annotations

import base64
import io
import zlib
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import workspace as workspace_ep
from limen.config.settings import Settings
from limen.core import workspace_dossier
from limen.core.models.hazard import HazardType
from limen.report.dossier_pdf import confine, dossier_pdf

_ADESSO = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
_QUADRATO = {
    "type": "MultiPolygon",
    "coordinates": [[[[16.0, 41.0], [16.1, 41.0], [16.1, 41.1], [16.0, 41.1], [16.0, 41.0]]]],
}


def _testo(pdf: bytes) -> str:
    """Il testo dei flussi del PDF (ReportLab li scrive in ASCII85 + Flate)."""
    out = []
    for parte in pdf.split(b"\nstream\n")[1:]:
        corpo = parte.split(b"endstream")[0].strip()
        try:
            out.append(zlib.decompress(base64.a85decode(corpo, adobe=True)).decode("latin-1"))
        except (ValueError, zlib.error):
            continue
    return "\n".join(out).replace("\\(", "(").replace("\\)", ")")


def _entry(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "istat_code": "072006",
        "name": "Bari",
        "aoi_id": "it-puglia",
        "region": "Puglia",
        "found": True,
        "hazards": {
            "landslide": {"class": "High", "score": 0.61, "measured": True},
            "flood": {"class": "None", "score": 0.0, "measured": False},
            "wildfire": {"class": "Low", "score": 0.2, "measured": True},
        },
        "computed_at": "2026-12-10T08:00:00+00:00",
        "forecast": {
            "landslide": {
                "slot": "2026-12-10T08:00:00+00:00",
                "state": "rows",
                "steps": [
                    {
                        "horizon_h": 24,
                        "valid_at": "2026-12-11T08:00:00+00:00",
                        "stored": True,
                        "measured": True,
                        "level": "Moderate",
                    },
                    {
                        "horizon_h": 48,
                        "valid_at": "2026-12-12T08:00:00+00:00",
                        "stored": True,
                        "measured": False,
                        "level": None,
                    },
                    {
                        "horizon_h": 72,
                        "valid_at": "2026-12-13T08:00:00+00:00",
                        "stored": False,
                        "measured": True,
                        "level": None,
                    },
                ],
            },
            "flood": {"slot": "2026-12-10T08:00:00+00:00", "state": "failed", "steps": []},
            "wildfire": None,
        },
        "coverage": {
            "cells": 120,
            "layers": [
                {"name": "Pendenza", "coverage": 1.0},
                {"name": "Mosaico idraulico", "coverage": None},
            ],
        },
        "boundary": _QUADRATO,
    }
    base.update(kw)
    return base


def _pdf(entries: list[dict[str, Any]], pericoli: list[str]) -> bytes:
    return dossier_pdf(
        entries,
        pericoli=pericoli,
        intervalli={h: workspace_dossier.class_ranges(HazardType(h)) for h in pericoli},
        generato=_ADESSO,
        versione="9.9.9",
    )


def test_il_pdf_ha_i_comuni_le_classi_e_il_non_misurato() -> None:
    pdf = _pdf(
        [_entry(), _entry(istat_code="999999", name="999999", found=False)],
        ["landslide", "flood", "wildfire"],
    )
    assert pdf.startswith(b"%PDF")
    testo = _testo(pdf)
    assert "Bari" in testo
    assert "Puglia" in testo
    # Classe con etichetta e intervallo, non solo il colore.
    assert "alto (0,55-0,75)" in testo
    assert "non misurato" in testo
    assert "sotto Moderato o non archiviata" in testo
    assert "corsa fallita" in testo
    assert "previsione non letta" in testo
    assert "Comune non trovato" in testo
    assert "Limen 9.9.9" in testo
    assert "Copernicus Emergency Management Service" in testo


def test_senza_alluvione_niente_attribuzione_copernicus() -> None:
    testo = _testo(_pdf([_entry()], ["landslide", "wildfire"]))
    assert "Bari" in testo
    assert "Copernicus" not in testo


def test_un_pericolo_assente_dal_comune_e_non_misurato() -> None:
    testo = _testo(_pdf([_entry(hazards={}, boundary=None, coverage=None)], ["landslide"]))
    assert "non misurato" in testo
    assert "Copertura dei dati non letta" in testo


def test_il_confine_sta_nel_quadrato() -> None:
    d = confine(_QUADRATO, lato=100)
    assert d is not None
    xs = d.contents[0].points[0::2]
    ys = d.contents[0].points[1::2]
    assert min(xs) >= 0 and max(xs) <= 100
    assert min(ys) >= 0 and max(ys) <= 100
    assert confine({"type": "Point", "coordinates": [16.0, 41.0]}) is None


class _Cache:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get_json(self, key: str) -> Any | None:
        return self.store.get(key)

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        self.store[key] = value

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


def _fake_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _detail(code: str) -> dict[str, Any] | None:
        if code != "072006":
            return None
        return {
            "comune": {
                "name": "Bari",
                "aoi_id": "it-puglia",
                "hazards": {"flood": {"class": "Low", "score": 0.2, "measured": True}},
            },
            "cells": [{"computed_at": "2026-12-10T08:00:00+00:00"}],
        }

    async def _runs(**kw: Any) -> dict[str, Any]:
        raise RuntimeError("storico giù")

    async def _boundaries(codes: list[str], *, tolerance_m: int) -> list[dict[str, Any]]:
        return [
            {"type": "Feature", "properties": {"istat_code": c, "name": c}, "geometry": _QUADRATO}
            for c in codes
            if c == "072006"
        ]

    async def _coverage(code: str) -> dict[str, Any] | None:
        return {"cells": 10, "layers": []}

    async def _names(ids: list[str]) -> dict[str, str]:
        return {"it-puglia": "Puglia"}

    from limen.data.repos import aoi_repo, comune_risk, forecast_runs_repo

    monkeypatch.setattr(comune_risk, "comune_detail", _detail)
    monkeypatch.setattr(comune_risk, "comuni_boundaries", _boundaries)
    monkeypatch.setattr(forecast_runs_repo, "forecast_runs", _runs)
    monkeypatch.setattr(workspace_dossier.layer_catalogue, "load_comune", _coverage)
    monkeypatch.setattr(aoi_repo, "aoi_names", _names)


async def test_la_raccolta_degrada_le_corse_e_segna_i_codici_ignoti(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_reads(monkeypatch)
    entries = await workspace_dossier.collect(
        _Cache(),  # type: ignore[arg-type]  # finto DistributedCache
        Settings(),
        ["072006", "999999", "072006"],
        now=_ADESSO,
    )
    assert [e["istat_code"] for e in entries] == ["072006", "999999"]
    bari, ignoto = entries
    assert bari["region"] == "Puglia"
    assert bari["forecast"] == {"landslide": None, "flood": None, "wildfire": None}
    assert bari["boundary"] == _QUADRATO
    assert ignoto["found"] is False


def _client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    _fake_reads(monkeypatch)
    app = FastAPI()
    app.include_router(workspace_ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    app.dependency_overrides[dependencies._get_settings] = lambda: Settings()
    return TestClient(app)


def test_l_endpoint_serve_il_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _client(monkeypatch).get("/api/workspace/dossier.pdf?istat=072006,999999")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert "attachment" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    assert io.BytesIO(r.content).read(4) == b"%PDF"


def test_l_endpoint_senza_comuni_noti_e_404(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _client(monkeypatch).get("/api/workspace/dossier.pdf?istat=999999").status_code == 404


@pytest.mark.parametrize(
    "query",
    [
        "",
        "istat=72006",
        "istat=072006,abc",
        "istat=072006,",
        "istat=" + ",".join(f"{i:06d}" for i in range(workspace_dossier.MAX_CODES + 1)),
    ],
)
def test_l_endpoint_valida_i_codici(monkeypatch: pytest.MonkeyPatch, query: str) -> None:
    assert _client(monkeypatch).get(f"/api/workspace/dossier.pdf?{query}").status_code == 422
