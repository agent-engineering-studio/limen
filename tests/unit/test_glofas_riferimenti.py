"""Il passo che riempie la portata ordinaria per nodo GloFAS (#200)."""

from __future__ import annotations

from typing import Any

import pytest

from limen.integrations.openmeteo import glofas_riferimenti as gr

_ANNI = [float(k) for k in range(400)]


@pytest.fixture(autouse=True)
def _api_pubblica(monkeypatch: pytest.MonkeyPatch) -> None:
    """La fonte non dipende dal `.env` di chi lancia i test."""
    monkeypatch.setattr(gr, "flood_url", lambda: gr.FLOOD_URL)


def _nessun_fiume(monkeypatch: pytest.MonkeyPatch, n: int = 0) -> None:
    async def _con_fiume(**_kw: Any) -> int:
        return n

    monkeypatch.setattr(gr.glofas_repo, "con_fiume", _con_fiume)


def test_un_punto_di_un_lotto_fallito_non_e_una_risposta() -> None:
    """Un 429 non deve diventare «qui non c'è un fiume»."""
    assert gr.riferimento_del_punto({}, percentile=0.9) == (False, None)
    assert gr.riferimento_del_punto({"daily": {"river_discharge": [1.0] * 10}}, percentile=0.9) == (
        True,
        None,
    )
    risposto, portata = gr.riferimento_del_punto(
        {"daily": {"river_discharge": _ANNI}}, percentile=0.9
    )
    assert risposto and portata == pytest.approx(359.1)


async def test_salva_solo_cio_che_glofas_ha_risposto(monkeypatch: pytest.MonkeyPatch) -> None:
    nodi = [(11.9, 44.3), (12.1, 44.4), (10.9, 44.9)]
    salvati: list[Any] = []

    async def _da_calcolare(**kw: Any) -> list[tuple[float, float]]:
        assert kw["limite"] == 3  # 160 chiamate a 730/14 ≈ 52 per nodo
        return nodi

    async def _salva(righe: list[Any], **kw: Any) -> int:
        salvati.extend(righe)
        return len(righe)

    async def _mai_in_pausa() -> bool:
        return False

    class _Client:
        async def fetch_grid(self, _url: str, lotto: list[Any], _p: Any, _l: str) -> list[Any]:
            return [{"daily": {"river_discharge": _ANNI}}, {}, {"daily": {"river_discharge": []}}]

    monkeypatch.setattr(gr.glofas_repo, "da_calcolare", _da_calcolare)
    monkeypatch.setattr(gr.glofas_repo, "salva", _salva)
    monkeypatch.setattr(gr, "_in_pausa", _mai_in_pausa)
    _nessun_fiume(monkeypatch)

    attese: list[float] = []

    async def _attendi(s: float) -> None:
        attese.append(s)

    esito = await gr.riempi(
        chiamate=160, soglia_pioggia_mm=40.0, client=_Client(), attendi=_attendi
    )  # type: ignore[arg-type]  # finto con la sola fetch_grid, #200

    assert [n for n, _ in salvati] == [nodi[0], nodi[2]]
    assert salvati[1][1] is None
    assert esito == {"richiesti": 3, "salvati": 2, "con_fiume": 1, "riserva": 0}
    assert attese == []  # tre nodi stanno in un lotto solo


def test_il_peso_e_una_chiamata_ogni_due_settimane() -> None:
    assert gr.peso_per_nodo(730) == pytest.approx(52.14, abs=0.01)
    assert gr.peso_per_nodo(7) == 1.0


async def test_lotti_sotto_il_limite_al_minuto_e_orario(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cento nodi in un lotto pesavano ~5.200 chiamate, sopra anche il limite
    orario: è il 429 delle 00:18 dell'11 ottobre (#200)."""
    nodi = [(10.0 + k / 10, 44.0) for k in range(20)]
    lotti: list[int] = []
    attese: list[float] = []

    async def _da_calcolare(**kw: Any) -> list[tuple[float, float]]:
        return nodi[: kw["limite"]]

    async def _salva(righe: list[Any], **kw: Any) -> int:
        return len(righe)

    async def _mai_in_pausa() -> bool:
        return False

    async def _attendi(s: float) -> None:
        attese.append(s)

    class _Client:
        async def fetch_grid(self, _u: str, lotto: list[Any], _p: Any, _l: str) -> list[Any]:
            lotti.append(len(lotto))
            return [{"daily": {"river_discharge": _ANNI}} for _ in lotto]

    monkeypatch.setattr(gr.glofas_repo, "da_calcolare", _da_calcolare)
    monkeypatch.setattr(gr.glofas_repo, "salva", _salva)
    monkeypatch.setattr(gr, "_in_pausa", _mai_in_pausa)
    _nessun_fiume(monkeypatch)

    await gr.riempi(chiamate=1000, soglia_pioggia_mm=40.0, client=_Client(), attendi=_attendi)  # type: ignore[arg-type]  # finto, #200

    assert sum(lotti) == 19
    assert all(n * gr.peso_per_nodo(730) <= 600 for n in lotti)
    # Il limite orario: qualunque 429, anche orario, sospende GloFAS fino a
    # mezzanotte. Lotti pieni distanziati così restano sotto le 4.000 l'ora.
    assert attese == [pytest.approx(gr.pausa_dopo(9 * gr.peso_per_nodo(730)))] * (len(lotti) - 1)
    assert all(
        3600 / a * n * gr.peso_per_nodo(730) <= 4000.01 for a, n in zip(attese, lotti, strict=False)
    )


async def test_la_previsione_dei_fiumi_ha_la_precedenza(monkeypatch: pytest.MonkeyPatch) -> None:
    """Il budget è del giorno: prima la previsione dello sweep, poi il resto."""
    limiti: list[int] = []

    async def _da_calcolare(**kw: Any) -> list[tuple[float, float]]:
        limiti.append(kw["limite"])
        assert kw["soglia_pioggia_mm"] == 40.0
        return []

    monkeypatch.setattr(gr.glofas_repo, "da_calcolare", _da_calcolare)
    _nessun_fiume(monkeypatch, n=1000)

    esito = await gr.riempi(chiamate=8000, soglia_pioggia_mm=40.0)
    assert esito["riserva"] == 1700
    assert limiti == [int((8000 - 1700) // gr.peso_per_nodo(730))]

    _nessun_fiume(monkeypatch, n=5000)
    esito = await gr.riempi(chiamate=8000, soglia_pioggia_mm=40.0)
    assert esito == {"richiesti": 0, "salvati": 0, "con_fiume": 0, "riserva": 8500}


async def test_in_pausa_non_chiede_niente(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _da_calcolare(**_kw: Any) -> list[tuple[float, float]]:
        return [(11.9, 44.3)]

    async def _in_pausa() -> bool:
        return True

    class _Client:
        async def fetch_grid(self, *_a: Any) -> list[Any]:
            raise AssertionError("in pausa non si chiede niente a GloFAS")

    monkeypatch.setattr(gr.glofas_repo, "da_calcolare", _da_calcolare)
    monkeypatch.setattr(gr, "_in_pausa", _in_pausa)
    _nessun_fiume(monkeypatch)

    esito = await gr.riempi(chiamate=3000, soglia_pioggia_mm=40.0, client=_Client())  # type: ignore[arg-type]  # finto, #200
    assert esito["salvati"] == 0


def test_una_storia_troppo_corta_non_vuol_dire_nessun_fiume() -> None:
    """L'istanza propria tiene ~50 giorni: il nodo resta da chiedere."""
    corta = {"daily": {"river_discharge": [12.0] * 51 + [None] * 680}}
    assert gr.riferimento_del_punto(corta, percentile=0.9) == (False, None)
    vuota = {"daily": {"river_discharge": [None] * 731}}
    assert gr.riferimento_del_punto(vuota, percentile=0.9) == (True, None)


@pytest.mark.parametrize("serie", [[12.0] * 51 + [None] * 680, [None] * 731])
async def test_un_istanza_senza_storia_ferma_la_coda_e_non_salva(
    monkeypatch: pytest.MonkeyPatch, serie: list[float | None]
) -> None:
    """Né «nessun fiume» salvato per sempre, né due ore di attese a vuoto ogni notte."""
    chieste: list[int] = []

    async def _da_calcolare(**_kw: Any) -> list[tuple[float, float]]:
        return [(10.0 + k / 10, 44.0) for k in range(20)]

    async def _salva(righe: list[Any], **_kw: Any) -> int:
        assert righe == []
        return 0

    async def _attendi(_s: float) -> None:
        raise AssertionError("dopo il primo lotto a vuoto non si aspetta")

    class _Client:
        async def fetch_grid(self, _u: str, lotto: list[Any], _p: Any, _l: str) -> list[Any]:
            chieste.append(len(lotto))
            return [{"daily": {"river_discharge": serie}} for _ in lotto]

    monkeypatch.setattr(gr, "flood_url", lambda: "http://openmeteo:8080/v1/flood")
    monkeypatch.setattr(gr.glofas_repo, "da_calcolare", _da_calcolare)
    monkeypatch.setattr(gr.glofas_repo, "salva", _salva)
    _nessun_fiume(monkeypatch)

    esito = await gr.riempi(
        chiamate=8000, soglia_pioggia_mm=40.0, client=_Client(), attendi=_attendi
    )  # type: ignore[arg-type]  # finto, #200
    assert len(chieste) == 1
    assert esito["salvati"] == 0
