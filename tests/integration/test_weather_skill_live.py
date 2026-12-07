"""``limen weather-skill`` sui dati veri dell'host (#827).

Non serve Docker: legge l'archivio delle corse (``OPENMETEO__RUN_ARCHIVE_DIR``
o ``$DATA_ROOT/archivio/meteo-corse``), l'archivio «Merging»
(``RADAR_ARCHIVE__CARTELLA``) e chiede all'API delle corse passate **due**
nodi (una richiesta). Gira solo con ``LIMEN_WEATHER_SKILL_LIVE=1``, sul
server dove gli archivi ci sono:

    LIMEN_WEATHER_SKILL_LIVE=1 uv run pytest -m integration \
        tests/integration/test_weather_skill_live.py
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from limen.cli import weather_skill as cli
from limen.config.settings import get_settings
from limen.integrations._http import SharedHttpClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("LIMEN_WEATHER_SKILL_LIVE") != "1",
        reason="solo sull'host con gli archivi: LIMEN_WEATHER_SKILL_LIVE=1",
    ),
]


@pytest.fixture(autouse=True)
async def _http() -> None:
    await SharedHttpClient.aclose()
    yield
    await SharedHttpClient.aclose()


async def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **env: str) -> dict[str, object]:
    now = datetime.now(UTC)
    base = {
        "LIMEN_WEATHER_SKILL_START": (now - timedelta(days=9)).date().isoformat(),
        "LIMEN_WEATHER_SKILL_END": (now - timedelta(days=3)).date().isoformat(),
        "LIMEN_WEATHER_SKILL_API_NODES": "2",
        "LIMEN_WEATHER_SKILL_CONFIG": "",
        "LIMEN_REPORTS_DIR": str(tmp_path),
    }
    for k, v in {**base, **env}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    code = await cli.run()
    assert code in (0, 3)
    doc: dict[str, object] = json.loads(next(tmp_path.glob("*.metriche.json")).read_text())
    assert next(tmp_path.glob("weather_skill_*.md")).exists()
    return doc


async def test_archivio_e_merging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not get_settings().radar_archive.attivo:
        pytest.skip("RADAR_ARCHIVE__CARTELLA non configurata")
    doc = await _run(
        tmp_path,
        monkeypatch,
        LIMEN_WEATHER_SKILL_FORECASTS="archive",
        LIMEN_WEATHER_SKILL_REFERENCE="merging",
    )
    assert doc["api_calls"] == 0
    quality = doc["reference_quality"]
    assert isinstance(quality, dict) and quality["blocks"] > 0
    skill = doc["skill"]
    assert isinstance(skill, list)
    assert all(r["reference"] == "merging" for r in skill)
    assert all(r["sources"].keys() <= {"archive"} for r in skill)


async def test_corse_passate_con_era5(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = await _run(
        tmp_path,
        monkeypatch,
        LIMEN_WEATHER_SKILL_FORECASTS="previous-runs",
        LIMEN_WEATHER_SKILL_REFERENCE="era5",
    )
    assert doc["api_calls"] == 1  # due nodi, una richiesta
    assert doc["api_quota_exhausted"] is False
    skill = doc["skill"]
    assert isinstance(skill, list) and skill
    assert {r["reference"] for r in skill} == {"era5"}
    assert {r["lead_hours"] for r in skill} <= {24, 48, 72}
