"""EFFIS perimeters: every page is read, so no fire is lost at the cap (#714)."""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from limen.integrations.effis.fire_client import DEFAULT_WFS_URL, EffisHttpClient

_BOX = (16.0, 40.4, 16.8, 40.9)


def _fires(n: int) -> list[dict[str, Any]]:
    return [
        {"type": "Feature", "id": str(i), "properties": {"FIREDATE": f"2026-08-{i + 1:02d}"}}
        for i in range(n)
    ]


def _server(features: list[dict[str, Any]], cap: int, overlap: int = 0) -> Any:
    """A WFS that answers at most ``cap`` features a page; pages may overlap."""
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(DEFAULT_WFS_URL)
        params = dict(request.url.params)
        asked.append(params["startindex"])
        first = max(0, int(params["startindex"]) - overlap)
        page = features[first : first + min(cap, int(params["maxfeatures"]))]
        return httpx.Response(200, json={"type": "FeatureCollection", "features": page})

    return handler, asked


async def test_a_capped_server_loses_no_fire_in_the_window() -> None:
    handler, asked = _server(_fires(8), cap=3, overlap=1)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = EffisHttpClient(http_client=http, max_features=3)
        feats = list(
            await client.fetch_perimeters(bbox=_BOX, start=date(2026, 8, 7), end=date(2026, 8, 31))
        )
    assert sorted(f["id"] for f in feats) == ["6", "7"]  # beyond the first page
    assert asked[0] == "0" and len(asked) >= 3


async def test_too_many_pages_still_returns_what_was_read() -> None:
    handler, asked = _server(_fires(10), cap=3)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = EffisHttpClient(http_client=http, max_features=3, max_pages=2)
        feats = list(
            await client.fetch_perimeters(bbox=_BOX, start=date(2026, 1, 1), end=date(2026, 12, 31))
        )
    assert len(feats) == 6
    assert asked == ["0", "3"]


async def test_a_bad_page_degrades_to_nothing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<ServiceExceptionReport/>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = EffisHttpClient(http_client=http)
        feats = await client.fetch_perimeters(
            bbox=_BOX, start=date(2026, 1, 1), end=date(2026, 12, 31)
        )
    assert list(feats) == []
