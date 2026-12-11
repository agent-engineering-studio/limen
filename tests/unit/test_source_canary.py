"""Il controllo delle fonti che tengono ferme delle issue: solo un trasporto
finto, nessuna chiamata reale."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from limen.cli import source_canary as sc

NOW = datetime(2026, 12, 11, 7, tzinfo=UTC)
MAINTENANCE = "<!doctype html><title>Temporary disruption</title>"
NGINX_403 = "<html><head><title>403 Forbidden</title></head></html>"


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _resp(status: int, *, text: str | None = None, body: object = None) -> httpx.Response:
    if body is not None:
        return httpx.Response(status, json=body)
    return httpx.Response(status, text=text or "", headers={"content-type": "text/html"})


@pytest.mark.parametrize(
    ("expect", "response", "outcome"),
    [
        ("arcgis_json", _resp(200, body={"name": "HRL"}), "GO"),
        ("arcgis_json", _resp(200, body={"error": {"code": 500}}), "NO-GO"),
        ("arcgis_json", _resp(200, text=MAINTENANCE), "NO-GO"),
        ("arcgis_json", _resp(503, text=MAINTENANCE), "NO-GO"),
        ("page", _resp(200, text="<html>CLMS</html>"), "GO"),
        ("page", _resp(200, text=MAINTENANCE), "NO-GO"),
        ("page", _resp(503, text=MAINTENANCE), "NO-GO"),
        ("json_answer", _resp(400, body={"error": "invalid_grant"}), "GO"),
        ("json_answer", _resp(403, text=NGINX_403), "NO-GO"),
        ("json_answer", _resp(503, text=MAINTENANCE), "NO-GO"),
    ],
)
def test_judge(expect: sc.Expect, response: httpx.Response, outcome: str) -> None:
    assert sc.judge(expect, response).outcome == outcome


def test_config_names_the_blocked_issues() -> None:
    cfg = sc.config()
    assert set(cfg.sources) == {"eea", "clms"}
    assert "imageserver-export#5" in cfg.sources["eea"].unblocks
    assert "egms-client#62" in cfg.sources["clms"].unblocks


def _metrics(tmp: Path) -> dict[str, object]:
    files = list(tmp.glob("source_canary_*.metriche.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text(encoding="utf-8"))  # type: ignore[no-any-return]


async def test_still_down_is_no_go_with_blocked_issues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path))
    monkeypatch.setenv("LIMEN_SOURCE_CANARY_SOURCE", "clms")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        if request.method == "POST":
            assert b"limen-source-canary" in request.content
            return _resp(403, text=NGINX_403)
        return _resp(503, text=MAINTENANCE)

    async with _client(handler) as client:
        assert await sc.run(NOW, client) == 0
    m = _metrics(tmp_path)
    assert m["outcome"] == "NO-GO"
    assert m["gate"] == {"outcome": "NO-GO"}
    assert m["can_resume"] == []
    assert "limen-core#42" in m["still_blocked"]  # type: ignore[operator]
    assert seen == ["GET", "POST"]  # una richiesta per sonda, nessun nuovo tentativo


async def test_back_is_go_and_lists_what_can_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path))
    monkeypatch.delenv("LIMEN_SOURCE_CANARY_SOURCE", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return _resp(400, body={"error": "invalid_grant"})
        if "arcgis" in request.url.path:
            return _resp(200, body={"name": "HRL_ImperviousnessDensity_2018"})
        return _resp(200, text="<html>CLMS</html>")

    async with _client(handler) as client:
        assert await sc.run(NOW, client) == 0
    m = _metrics(tmp_path)
    assert m["outcome"] == "GO"
    assert m["back"] == ["clms", "eea"]
    assert "imageserver-export#3" in m["can_resume"]  # type: ignore[operator]
    assert m["still_blocked"] == []


async def test_no_answer_is_inconclusive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path))
    monkeypatch.setenv("LIMEN_SOURCE_CANARY_SOURCE", "eea")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with _client(handler) as client:
        assert await sc.run(NOW, client) == 0
    assert _metrics(tmp_path)["outcome"] == "INCONCLUSIVE"


async def test_unknown_source_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_SOURCE_CANARY_SOURCE", "nessuna")
    assert await sc.run(NOW) == 2
