"""WEkEO (#1060) con un trasporto finto: nessuna chiamata vera."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from limen.cli import hrl_samples
from limen.config.settings import Settings, WekeoSettings
from limen.integrations import wekeo

TIFF = b"II*\0" + b"x" * 20


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buffer.getvalue()


class _Server:
    """Il catalogo finto: conta le richieste e prepara il file dopo due attese."""

    def __init__(self, content: bytes, *, size: int | None = None, found: int = 1) -> None:
        self.content = content
        self.size = len(content) if size is None else size
        self.found = found
        self.waits = 2
        self.token_status = 200
        self.product_id = "P1"
        self.fail: Exception | None = None
        self.calls: list[tuple[str, str, Any]] = []

    async def __call__(self, method: str, url: str, **kw: Any) -> httpx.Response:
        self.calls.append((method, url, kw.get("json")))
        if url.endswith("/identity/gettoken"):
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "failed for utente-x"})
            return httpx.Response(200, json={"access_token": "tok"})
        assert kw["headers"] == {"Authorization": "Bearer tok"}
        if url.endswith("/search"):
            feature = {
                "id": self.product_id,
                "properties": {"location": "https://x/P1.zip", "size": self.size},
            }
            return httpx.Response(
                200,
                json={
                    "features": [feature] * min(self.found, 1),
                    "properties": {"totalResults": self.found},
                },
            )
        if method == "POST":
            return httpx.Response(200, json={"download_id": "d1"})
        if self.fail is not None:
            raise self.fail
        self.waits -= 1
        if self.waits >= 0:
            return httpx.Response(202, json={"status": "running"})
        return httpx.Response(200, content=self.content)

    def downloads(self) -> int:
        return sum(1 for m, u, _ in self.calls if m == "POST" and u.endswith("/download"))


@pytest.fixture
def cfg() -> WekeoSettings:
    return WekeoSettings(username="utente-x", password=SecretStr("segreta-x"))


def _use(monkeypatch: pytest.MonkeyPatch, server: _Server) -> None:
    monkeypatch.setattr(wekeo, "fetch_with_retry", server)
    monkeypatch.setattr(wekeo, "_POLL_SECONDS", 0)


async def test_scarica_una_volta_e_lascia_il_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cfg: WekeoSettings
) -> None:
    server = _Server(_zip({"cartella/a.tif": TIFF, "cartella/a.xml": b"<m/>", "leggimi.txt": b"-"}))
    _use(monkeypatch, server)
    client = wekeo.Wekeo(cfg)
    (product,) = await client.search({"dataset_id": wekeo.IMPERVIOUSNESS})
    manifest = await client.fetch(product, tmp_path)
    assert sorted(manifest["files"]) == ["a.tif", "a.xml"]
    assert (tmp_path / "P1" / "a.tif").read_bytes() == TIFF
    text = (tmp_path / "P1" / "manifest.json").read_text(encoding="utf-8")
    assert json.loads(text) == manifest
    # Né credenziali né l'indirizzo del file nel manifest.
    assert not any(s in text for s in ("segreta-x", "utente-x", "tok", "https://x"))
    # La seconda volta niente ordine; un file rovinato invece si riprende.
    assert await client.fetch(product, tmp_path) == manifest
    assert server.downloads() == 1
    (tmp_path / "P1" / "a.tif").write_bytes(b"rovinato")
    await client.fetch(product, tmp_path)
    assert server.downloads() == 2
    assert (tmp_path / "P1" / "a.tif").read_bytes() == TIFF


@pytest.mark.parametrize(
    "server",
    [
        _Server(b"<html>fuori servizio</html>"),
        _Server(_zip({"leggimi.txt": b"-"})),
        _Server(_zip({"a/x.tif": TIFF, "b/x.tif": TIFF})),
        _Server(_zip({"a.tif": TIFF}), size=999),
        _Server(TIFF, size=wekeo.MAX_BYTES + 1),
    ],
)
async def test_un_file_che_non_torna_non_resta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cfg: WekeoSettings, server: _Server
) -> None:
    _use(monkeypatch, server)
    client = wekeo.Wekeo(cfg)
    (product,) = await client.search({})
    with pytest.raises(wekeo.WekeoError):
        await client.fetch(product, tmp_path)
    assert list(tmp_path.rglob("*.*")) == []


async def test_l_indirizzo_firmato_non_esce_nell_errore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cfg: WekeoSettings
) -> None:
    server = _Server(TIFF)
    request = httpx.Request("GET", "https://deposito.example/f.zip?X-Amz-Signature=SEGRETA")
    response = httpx.Response(503, request=request)
    server.fail = httpx.HTTPStatusError(f"503 {request.url}", request=request, response=response)
    _use(monkeypatch, server)
    client = wekeo.Wekeo(cfg)
    (product,) = await client.search({})
    with pytest.raises(wekeo.WekeoError) as exc:
        await client.fetch(product, tmp_path)
    assert "HTTP 503" in str(exc.value) and "SEGRETA" not in str(exc.value)
    assert exc.value.__suppress_context__


def test_le_variabili_nude_non_spostano_l_indirizzo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("URL", "https://altrove.example")
    monkeypatch.setenv("USERNAME", "utente-del-sistema")
    monkeypatch.setenv("WEKEO__USERNAME", "utente-x")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]  # noto a pydantic-settings
    assert settings.wekeo.url == WekeoSettings().url
    assert settings.wekeo.username == "utente-x"


async def test_password_sbagliata_un_solo_accesso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cfg: WekeoSettings
) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    server = _Server(TIFF)
    server.token_status = 400
    _use(monkeypatch, server)
    assert await hrl_samples.run(wekeo.Wekeo(cfg)) == 1
    assert len(server.calls) == 1


async def test_accesso_rifiutato_senza_ripetere_il_nome(
    monkeypatch: pytest.MonkeyPatch, cfg: WekeoSettings
) -> None:
    server = _Server(TIFF)
    server.token_status = 400
    _use(monkeypatch, server)
    with pytest.raises(wekeo.WekeoError) as exc:
        await wekeo.Wekeo(cfg).search({})
    assert "HTTP 400" in str(exc.value) and "utente-x" not in str(exc.value)


async def test_senza_credenziali_nessuna_richiesta(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _Server(TIFF)
    _use(monkeypatch, server)
    with pytest.raises(wekeo.WekeoError, match="WEKEO__USERNAME"):
        await wekeo.Wekeo(WekeoSettings(username="", password=None)).search({})
    assert server.calls == []


async def test_un_anno_che_non_c_e_non_diventa_un_altro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cfg: WekeoSettings
) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    server = _Server(TIFF, found=0)
    _use(monkeypatch, server)
    assert await hrl_samples.run(wekeo.Wekeo(cfg)) == 1
    assert server.downloads() == 0
    asked = [j["year"] for _, u, j in server.calls if u.endswith("/search")]
    assert asked[0] == "2018" and set(asked) == {"2018", "2021", "2024", "2021-2024"}
    assert list(tmp_path.rglob("*.tif")) == []


def test_l_errore_dice_la_licenza_e_non_il_corpo() -> None:
    body = "Terms Accepted: missing for utente-x"
    with pytest.raises(wekeo.WekeoError) as exc:
        wekeo._checked(httpx.Response(404, text=body), "ricerca")
    assert "HTTP 404" in str(exc.value) and "licenza" in str(exc.value)
    assert "utente-x" not in str(exc.value)


async def test_un_prodotto_di_un_altro_anno_si_rifiuta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cfg: WekeoSettings
) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    server = _Server(TIFF)
    server.product_id = "CLMS_IMD_S2015_R100m_E42N24"
    _use(monkeypatch, server)
    assert await hrl_samples.run(wekeo.Wekeo(cfg)) == 1
    assert server.downloads() == 0
