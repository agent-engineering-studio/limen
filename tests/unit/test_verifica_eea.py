"""La sonda giornaliera dell'EEA: raggiungibile solo con la descrizione del layer."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from limen.api.jobs import verifica_eea as sonda
from limen.cli.data_status import fonti_in_errore
from limen.core import salute as regole
from limen.core.models.hazard import HazardType
from limen.data.repos.salute_repo import RigaFonte
from limen.integrations import salute


@pytest.fixture(autouse=True)
def _registro_vuoto() -> None:
    salute.svuota()


def _client(risposta: httpx.Response | Exception) -> httpx.AsyncClient:
    def _risponde(req: httpx.Request) -> httpx.Response:
        assert req.url.params["f"] == "json"
        if isinstance(risposta, Exception):
            raise risposta
        return risposta

    return httpx.AsyncClient(transport=httpx.MockTransport(_risponde))


async def test_la_descrizione_del_layer_e_un_successo() -> None:
    async with _client(httpx.Response(200, json={"name": "HRL_ImperviousnessDensity_2018"})) as c:
        metriche = await sonda.verifica_eea(c)
    assert metriche == {"raggiungibile": True, "stato_http": 200}
    esito = salute.svuota()["eea"]
    assert esito.ultimo_ok is not None and esito.ultimo_errore is None


@pytest.mark.parametrize(
    ("risposta", "parola"),
    [
        # Il 3 dicembre 2026: 503 e una pagina HTML di «Temporary disruption».
        (httpx.Response(503, text="<!doctype html><title>Temporary disruption</title>"), "503"),
        # Una pagina di manutenzione può arrivare anche con 200.
        (httpx.Response(200, text="<!doctype html><title>Temporary disruption</title>"), "pagina"),
        (httpx.Response(200, json={"error": {"code": 500, "message": "x"}}), "ArcGIS"),
        (httpx.ConnectError("dns"), "ConnectError"),
    ],
)
async def test_un_servizio_sospeso_e_un_avviso_nella_salute(
    risposta: httpx.Response | Exception, parola: str
) -> None:
    async with _client(risposta) as c:
        metriche = await sonda.verifica_eea(c)
    assert metriche["raggiungibile"] is False
    assert metriche["status"] == "warn" and parola in metriche["avvisi"][0]
    esito = salute.svuota()["eea"]
    assert esito.ultimo_ok is None and parola in (esito.errore or "")


async def test_il_job_scrive_l_esito_in_job_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    righe: list[tuple[str, dict[str, object]]] = []

    async def _start(job: str, *, scope: str | None = None) -> int:
        return 1

    async def _finish(run_id: int, *, status: str, metrics: dict[str, object], **_: object) -> None:
        righe.append((status, dict(metrics)))

    async def _verifica() -> dict[str, object]:
        return {"raggiungibile": False, "stato_http": 503, "status": "warn", "avvisi": ["503"]}

    monkeypatch.setattr("limen.data.repos.job_runs_repo.start", _start)
    monkeypatch.setattr("limen.data.repos.job_runs_repo.finish", _finish)
    monkeypatch.setattr(sonda, "verifica_eea", _verifica)
    out = await sonda.run_verifica_eea(None)  # type: ignore[arg-type]
    assert out["raggiungibile"] is False
    status, metriche = righe[0]
    assert status == "ok" and metriche["avviso"] is True and metriche["stato_http"] == 503


def test_data_status_elenca_solo_le_fonti_il_cui_ultimo_esito_e_un_errore() -> None:
    prima, dopo = datetime(2026, 12, 2, tzinfo=UTC), datetime(2026, 12, 3, 5, 40, tzinfo=UTC)
    righe = [
        RigaFonte("eea", prima, dopo, "La fonte risponde con un errore del server (503)."),
        RigaFonte("ingv", dopo, prima, "vecchio"),
        RigaFonte("sconosciuta", None, dopo, None),
    ]
    assert fonti_in_errore(righe) == [
        "EEA Copernicus Land (impermeabilizzazione, acqua e umido): "
        "La fonte risponde con un errore del server (503). (dal 03/12/2026 05:40 UTC)",
        "sconosciuta: errore (dal 03/12/2026 05:40 UTC)",
    ]


def test_l_eea_giu_non_spiega_le_celle_non_misurate() -> None:
    """I suoi dati sono statici: con l'EEA giù l'alluvione si misura lo stesso."""
    assert regole.cause(HazardType.FLOOD, ["eea", "glofas"]) == [
        "GloFAS via Open-Meteo (portata dei fiumi)"
    ]
