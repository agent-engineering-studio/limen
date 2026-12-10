"""I confini dei comuni del workspace (#848): repo, cache, endpoint (senza DB)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import comuni as comuni_ep
from limen.config.settings import Settings
from limen.core import comuni_boundaries
from limen.data.repos import comune_risk as comune_risk_repo


class _Cache:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.ttl: int | None = None

    async def get_json(self, key: str) -> Any | None:
        return self.store.get(key)

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        self.store[key] = value
        self.ttl = ttl_seconds

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


def _feature(istat: str) -> dict[str, Any]:
    return {
        "type": "Feature",
        "properties": {"istat_code": istat, "name": f"Comune {istat}"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[14.6, 40.6], [14.61, 40.6], [14.61, 40.61], [14.6, 40.6]]],
        },
        "bbox": [14.6, 40.6, 14.61, 40.61],
    }


class _Conn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.calls.append((sql, args))
        return [
            {
                "istat_code": "065011",
                "name": "Atrani",
                "geojson": '{"type":"MultiPolygon","coordinates":[]}',
                "xmin": 14.6,
                "ymin": 40.6,
                "xmax": 14.61,
                "ymax": 40.61,
            }
        ]


async def test_the_repo_simplifies_in_metres_and_reads_only_the_codes_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _Conn()

    @asynccontextmanager
    async def _acquire() -> AsyncIterator[_Conn]:
        yield conn

    monkeypatch.setattr(comune_risk_repo, "acquire", _acquire)
    out = await comune_risk_repo.comuni_boundaries(["065011", "063049"], tolerance_m=40)
    sql, args = conn.calls[0]
    # In metri ⇒ in EPSG:3035, e di ritorno in EPSG:4326.
    assert "ST_SimplifyPreserveTopology(ST_Transform(geom, 3035), $2::float8)" in sql
    assert "4326" in sql
    assert "istat_code = ANY($1::text[])" in sql
    assert args == (["065011", "063049"], 40.0)
    assert out[0]["properties"] == {"istat_code": "065011", "name": "Atrani"}
    assert out[0]["bbox"] == [14.6, 40.6, 14.61, 40.61]


async def test_no_codes_no_query(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Conn()

    @asynccontextmanager
    async def _acquire() -> AsyncIterator[_Conn]:
        yield conn

    monkeypatch.setattr(comune_risk_repo, "acquire", _acquire)
    assert await comune_risk_repo.comuni_boundaries([], tolerance_m=30) == []
    assert conn.calls == []


async def test_the_set_is_read_once_per_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], int]] = []

    async def _repo(codes: list[str], *, tolerance_m: int) -> list[dict[str, Any]]:
        calls.append((codes, tolerance_m))
        return [_feature(c) for c in codes if c != "999999"]

    monkeypatch.setattr(comune_risk_repo, "comuni_boundaries", _repo)
    cache = _Cache()
    first = await comuni_boundaries.cached_boundaries(
        cache,  # type: ignore[arg-type]  # finto DistributedCache
        ["999999", "065011", "065011"],
        tolerance_m=30,
    )
    # Stesso insieme in un altro ordine: stessa chiave, niente seconda lettura.
    second = await comuni_boundaries.cached_boundaries(
        cache,  # type: ignore[arg-type]  # finto DistributedCache
        ["065011", "999999"],
        tolerance_m=30,
    )
    assert first == second
    assert calls == [(["065011", "999999"], 30)]
    assert first["missing"] == ["999999"]
    assert first["tolerance_m"] == 30
    assert cache.ttl == comuni_boundaries.CACHE_TTL_SECONDS
    assert set(cache.store) == {comuni_boundaries.cache_key(["065011", "999999"], 30)}


def _client(monkeypatch: pytest.MonkeyPatch, seen: list[int]) -> TestClient:
    async def _repo(codes: list[str], *, tolerance_m: int) -> list[dict[str, Any]]:
        seen.append(tolerance_m)
        return [_feature(c) for c in codes]

    monkeypatch.setattr(comune_risk_repo, "comuni_boundaries", _repo)
    app = FastAPI()
    app.include_router(comuni_ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    app.dependency_overrides[dependencies._get_settings] = lambda: Settings()
    return TestClient(app)


def test_the_endpoint_serves_the_boundaries_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []
    c = _client(monkeypatch, seen)
    r = c.get("/api/comuni/boundaries?istat=065011,063049")
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "FeatureCollection"
    assert [f["properties"]["istat_code"] for f in body["features"]] == ["063049", "065011"]
    assert "max-age=86400" in r.headers["cache-control"]
    assert seen == [Settings().api.boundary_tolerance_m]
    assert c.get("/api/comuni/boundaries?istat=065011&tolerance_m=100").json()["tolerance_m"] == 100


@pytest.mark.parametrize(
    "query",
    [
        "",
        "istat=65011",
        "istat=065011,abc",
        "istat=" + ",".join(f"{i:06d}" for i in range(comuni_boundaries.MAX_CODES + 1)),
        "istat=065011&tolerance_m=1",
        "istat=065011&tolerance_m=5000",
    ],
)
def test_the_endpoint_bounds_codes_and_tolerance(
    monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    seen: list[int] = []
    c = _client(monkeypatch, seen)
    assert c.get(f"/api/comuni/boundaries?{query}").status_code == 422
    assert seen == []
