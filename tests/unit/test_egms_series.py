"""Il job settimanale delle serie EGMS: solo il disco e un archivio finto."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from egms_client import EgmsError

from limen.api.jobs import egms_series as es
from limen.config.settings import EgmsSettings

U = "EGMS_L3_E44N23_100km_U_2020_2025_1"


def _touch(folder: Path, *names: str) -> None:
    for n in names:
        (folder / n).write_bytes(b"x")


def test_missing_series_lists_vertical_tiles_without_csv(tmp_path: Path) -> None:
    _touch(
        tmp_path,
        f"{U}.tiff",
        "EGMS_L3_E44N24_100km_U_2020_2025_1.tiff",
        "EGMS_L3_E44N24_100km_U_2020_2025_1.csv",
        "EGMS_L3_E43N23_100km_E_2020_2025_1.tiff",
        "EGMS_L3_E42N21_100km_U_2020_2024_1.tiff",
    )
    assert es.missing_series(tmp_path, "2020_2025") == [(44, 23)]


def _settings(folder: Path) -> EgmsSettings:
    return EgmsSettings(cartella=str(folder), release="2020_2025")


async def test_nothing_missing_asks_nothing(tmp_path: Path) -> None:
    out = await es.sync_series(_settings(tmp_path))
    assert out == {"release": "2020_2025", "missing": 0, "downloaded": 0}


async def test_without_archive_warns_and_does_not_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _touch(tmp_path, f"{U}.tiff")

    async def none(_: Any) -> None:
        return None

    monkeypatch.setattr(es.clms, "archivio", none)
    out = await es.sync_series(_settings(tmp_path))
    assert out["missing"] == 1 and out["downloaded"] == 0 and out["status"] == "warn"


class _Archive:
    def __init__(self, refuse: bool) -> None:
        self.refuse = refuse
        self.calls: list[tuple[Any, ...]] = []

    async def fetch_tile(
        self, tile: Any, component: str, release: str, folder: Path, *, keep: Any
    ) -> Path:
        self.calls.append((tile, component, release, tuple(keep)))
        if self.refuse:
            raise EgmsError("token rifiutato", status_code=403)
        _touch(folder, f"{U}.csv")
        return folder / f"{U}.tiff"


@pytest.mark.parametrize("refuse", [False, True])
async def test_downloads_or_reports_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refuse: bool
) -> None:
    _touch(tmp_path, f"{U}.tiff")
    fake = _Archive(refuse)

    async def archive(_: Any) -> _Archive:
        return fake

    monkeypatch.setattr(es.clms, "archivio", archive)
    out = await es.sync_series(_settings(tmp_path))
    assert fake.calls == [((44, 23), "U", "2020_2025", ("tiff", "attributes", "csv"))]
    if refuse:
        assert out["downloaded"] == 0 and out["failed"] == 1 and out["status"] == "warn"
    else:
        assert out["downloaded"] == 1 and out["failed"] == 0 and "status" not in out
