"""L'analisi satellitare su richiesta (#1052): tre esiti, registro delle unità, servizio spento."""

from __future__ import annotations

import ast
import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from limen.core.models.hazard import HazardType
from limen.core.satellite_analysis import Analisi, Esito, id_analisi, non_eseguita
from limen.data import satellite_analyses as archivio
from limen.data.object_store.filesystem import FilesystemObjectStore
from limen.integrations import satellite_service as servizio
from limen.integrations.copernicus import cdse_budget
from limen.mcp import tools

EVENTO = datetime(2026, 5, 16, 20, tzinfo=UTC)
ISTAT = "039008"
VISTO = {
    "outcome": "observed",
    "event_km2": 3.2,
    "visible_pct": 98.0,
    "caution": "It is an estimate",
    "credit": "Contains modified Copernicus Sentinel data 2026",
    "units": 40.0,
}


class Servizio:
    """Il servizio finto: risponde come quello vero, o non risponde."""

    def __init__(self) -> None:
        self.spento = False
        self.salute: dict[str, Any] = {
            "credentials": True,
            "weights": {"flood": True, "wildfire": True},
            "running": None,
        }
        self.analisi: httpx.Response = httpx.Response(200, json={"running": True})
        self.costo: httpx.Response = httpx.Response(200, json={"units": 120.5})
        self.avvio: httpx.Response = httpx.Response(202, json={"running": True})
        self.chiamate: list[str] = []

    def __call__(self, richiesta: httpx.Request) -> httpx.Response:
        percorso = richiesta.url.path
        self.chiamate.append(f"{richiesta.method} {percorso}")
        if self.spento:
            raise httpx.ConnectError("rifiutata", request=richiesta)
        if percorso == "/health":
            return httpx.Response(200, json=self.salute)
        if percorso == "/cost":
            return self.costo
        return self.avvio if richiesta.method == "POST" else self.analisi


@pytest.fixture
def store(tmp_path: Path) -> FilesystemObjectStore:
    return FilesystemObjectStore(tmp_path)


@pytest.fixture
def finto(monkeypatch: pytest.MonkeyPatch, store: FilesystemObjectStore) -> Iterator[Servizio]:
    s = Servizio()
    # Il client HTTP vero, fino al filo: `fetch_with_retry` restituisce i 4xx invece di sollevarli.
    client = httpx.AsyncClient(transport=httpx.MockTransport(s))

    async def condiviso() -> httpx.AsyncClient:
        return client

    monkeypatch.setattr("limen.integrations._http.SharedHttpClient.get", condiviso)
    monkeypatch.setattr(tools, "_ATTESA_S", 0.0)
    monkeypatch.setattr("limen.data.object_store.build_object_store", lambda _: store)
    monkeypatch.setenv(tools.ADMIN_TOKEN_ENV, "giusto")

    class Conn:
        async def fetchrow(self, _: str, istat: str) -> dict[str, Any] | None:
            riga = {"name": "Conselice", "o": 11.78, "s": 44.47, "e": 11.88, "n": 44.58}
            return riga if istat == ISTAT else None

    @asynccontextmanager
    async def acquire() -> AsyncIterator[Conn]:
        yield Conn()

    monkeypatch.setattr("limen.data.db.acquire", acquire)
    yield s
    for compito in list(tools._seguite):
        compito.cancel()


@pytest.fixture
def prenotate(monkeypatch: pytest.MonkeyPatch) -> list[tuple[float, str, str]]:
    fatte: list[tuple[float, str, str]] = []

    async def prenota(pu: float, cosa: str, adesso: datetime, dataset: str) -> None:
        fatte.append((pu, cosa, dataset))

    monkeypatch.setattr(cdse_budget, "prenota", prenota)
    return fatte


async def _avvia(hazard: str = "flood", istat: str = ISTAT) -> dict[str, Any]:
    return await tools.satellite_start(istat, hazard, EVENTO.isoformat(), "giusto")


def _analisi() -> Analisi:
    return Analisi(
        id=id_analisi(EVENTO, ISTAT, HazardType.FLOOD),
        istat_code=ISTAT,
        name="Conselice",
        hazard=HazardType.FLOOD,
        event_at=EVENTO,
        started_at=EVENTO,
        bounds=(11.78, 44.47, 11.88, 44.58),
    )


async def test_parte_solo_dopo_aver_prenotato_le_unita(
    finto: Servizio, prenotate: list[tuple[float, str, str]], store: FilesystemObjectStore
) -> None:
    esito = await _avvia()
    assert esito == {
        "analysis_id": "flood-039008-202605162000",
        "running": True,
        "units_reserved": 120.5,
    }
    assert prenotate == [(120.5, "flood-039008-202605162000", cdse_budget.ANALISI)]
    assert finto.chiamate == ["GET /health", "POST /cost", "POST /analyses"]
    assert [a.id for a in await archivio.elenca(store)] == [esito["analysis_id"]]


async def test_servizio_spento_non_eseguita_e_nessuna_spesa(
    finto: Servizio, prenotate: list[tuple[float, str, str]]
) -> None:
    finto.spento = True
    esito = await _avvia()
    assert (esito["outcome"], esito["reason"]) == ("not_run", "service_off")
    assert prenotate == []


async def test_oltre_il_tetto_non_parte(finto: Servizio, monkeypatch: pytest.MonkeyPatch) -> None:
    async def pieno(*_: object) -> None:
        raise cdse_budget.OltreTettoError("tetto del mese")

    monkeypatch.setattr(cdse_budget, "prenota", pieno)
    assert await _avvia() == {"error": "tetto del mese"}
    assert "POST /analyses" not in finto.chiamate


@pytest.mark.parametrize(
    ("cambia", "atteso"),
    [
        ({"running": "flood-1"}, "un'altra analisi è in corso"),
        ({"credentials": False}, "no_credentials"),
        ({"weights": {"flood": False, "wildfire": True}}, "weights"),
    ],
)
async def test_chi_non_puo_partire_non_spende(
    finto: Servizio,
    prenotate: list[tuple[float, str, str]],
    cambia: dict[str, Any],
    atteso: str,
) -> None:
    finto.salute |= cambia
    assert atteso in str(await _avvia())
    assert prenotate == []


async def test_area_troppo_grande_dice_il_limite(
    finto: Servizio, prenotate: list[tuple[float, str, str]]
) -> None:
    finto.costo = httpx.Response(422, json={"detail": "524 km² asked, at most 400"})
    assert await _avvia() == {"error": "524 km² asked, at most 400"}
    assert prenotate == []


@pytest.mark.parametrize(
    ("hazard", "istat", "atteso"),
    [("landslide", ISTAT, "frane"), ("flood", "999999", "sconosciuto"), ("flood", "x", "ISTAT")],
)
async def test_richieste_rifiutate(finto: Servizio, hazard: str, istat: str, atteso: str) -> None:
    assert atteso in (await _avvia(hazard, istat))["error"]
    assert finto.chiamate == []


async def test_un_analisi_gia_osservata_non_si_paga_due_volte(
    finto: Servizio, prenotate: list[tuple[float, str, str]], store: FilesystemObjectStore
) -> None:
    fatta = _analisi().model_copy(update={"result": Esito.model_validate(VISTO)})
    await archivio.salva(store, fatta)
    assert (await _avvia())["running"] is False
    assert prenotate == []


async def test_l_esito_si_salva_da_solo_e_si_legge_a_servizio_spento(
    finto: Servizio, prenotate: list[tuple[float, str, str]], store: FilesystemObjectStore
) -> None:
    await _avvia()
    finto.analisi = httpx.Response(200, json={"running": False, "result": VISTO})
    await asyncio.gather(*tools._seguite)
    finto.spento = True
    dopo = await tools.satellite_status("flood-039008-202605162000")
    assert dopo["analyses"][0]["result"]["event_km2"] == 3.2
    assert "mai «nessun danno»" in dopo["note"]


async def test_lo_stato_non_scrive(finto: Servizio, store: FilesystemObjectStore) -> None:
    await archivio.salva(store, _analisi())
    assert (await tools.satellite_status())["analyses"][0]["running"] is True
    finto.analisi = httpx.Response(200, json={"running": False, "result": VISTO})
    assert (await tools.satellite_status())["analyses"][0]["result"]["event_km2"] == 3.2
    assert (await archivio.elenca(store))[0].result is None


async def test_spento_a_meta_e_riacceso(finto: Servizio, store: FilesystemObjectStore) -> None:
    """La prova 2 e 3 di #1052, dal lato di Limen."""
    await archivio.salva(store, _analisi())
    finto.spento = True
    spento = (await tools.satellite_status())["analyses"][0]["result"]
    assert (spento["outcome"], spento["reason"], spento["event_km2"]) == (
        "not_run",
        "service_off",
        None,
    )
    finto.spento = False
    finto.analisi = httpx.Response(
        200, json={"running": False, "result": {"outcome": "not_run", "reason": "interrupted"}}
    )
    acceso = (await tools.satellite_status())["analyses"][0]["result"]
    assert acceso["reason"] == "interrupted"


@pytest.mark.parametrize(
    ("risposta", "attesa"),
    [
        (httpx.Response(404, json={"detail": "unknown"}), non_eseguita("interrupted")),
        (httpx.Response(200, json={"running": True}), None),
    ],
)
async def test_esito_letto_dal_servizio(
    finto: Servizio, risposta: httpx.Response, attesa: Esito | None
) -> None:
    finto.analisi = risposta
    assert await servizio.esito("flood-039008-202605162000") == attesa


@pytest.mark.parametrize(
    "corpo", [{"running": False}, {"running": False, "result": {"outcome": "observed"}}]
)
async def test_un_esito_rotto_non_diventa_zero(finto: Servizio, corpo: Any) -> None:
    finto.analisi = httpx.Response(200, json=corpo)
    assert await servizio.esito("flood-039008-202605162000") == non_eseguita("failed")


@pytest.mark.parametrize("risposta", [httpx.Response(422, json={}), httpx.Response(200, json=[])])
async def test_una_risposta_inattesa_non_e_un_esito(
    finto: Servizio, risposta: httpx.Response
) -> None:
    finto.analisi = risposta
    with pytest.raises(servizio.ServizioSpentoError):
        await servizio.esito("flood-039008-202605162000")


async def test_due_avvii_insieme_il_secondo_non_risulta_in_corso(
    finto: Servizio, prenotate: list[tuple[float, str, str]]
) -> None:
    finto.avvio = httpx.Response(409, json={"detail": "another analysis is running: flood-x"})
    esito = await _avvia()
    assert "another analysis is running" in esito["error"]
    assert "running" not in esito
    finto.analisi = httpx.Response(404, json={"detail": "unknown analysis"})
    assert (await tools.satellite_status())["analyses"][0]["result"]["reason"] == "interrupted"


async def test_un_avvio_non_confermato_lascia_la_scheda(
    finto: Servizio, prenotate: list[tuple[float, str, str]], store: FilesystemObjectStore
) -> None:
    finto.avvio = httpx.Response(500)
    assert "avvio non confermato" in (await _avvia())["error"]
    assert len(await archivio.elenca(store)) == 1


@pytest.mark.parametrize(
    ("risposta", "in_corso"),
    [({"running": False, "result": VISTO}, False), ({"running": True}, True)],
)
async def test_una_finita_e_mai_letta_non_si_ripaga(
    finto: Servizio,
    prenotate: list[tuple[float, str, str]],
    store: FilesystemObjectStore,
    risposta: dict[str, Any],
    in_corso: bool,
) -> None:
    await archivio.salva(store, _analisi())
    finto.analisi = httpx.Response(200, json=risposta)
    assert (await _avvia())["running"] is in_corso
    assert prenotate == []
    assert "POST /analyses" not in finto.chiamate


async def test_le_unita_del_modello_contano_nel_tetto(monkeypatch: pytest.MonkeyPatch) -> None:
    async def somma(_s: str, dataset: str, _k: str, _d: datetime) -> float:
        return {cdse_budget.COPPIE: 1.0, cdse_budget.FOTO: 10.0, cdse_budget.ANALISI: 100.0}[
            dataset
        ]

    monkeypatch.setattr(cdse_budget.dataset_versions_repo, "sum_metadata_since", somma)
    assert await cdse_budget.speso(EVENTO) == 111.0


@pytest.mark.parametrize(
    "campi",
    [
        {"outcome": "not_run", "reason": "timeout", "event_km2": 0},
        {"outcome": "not_observed"},
        {"outcome": "observed", "event_km2": 0, "reason": "cloudy"},
        {"outcome": "observed", "event_km2": -1},
    ],
)
def test_uno_zero_muto_non_si_puo_scrivere(campi: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Esito.model_validate(campi)


async def test_una_chiave_fuori_forma_non_esce_dalla_cartella(store: FilesystemObjectStore) -> None:
    fuori = _analisi().model_copy(update={"id": "../../etc/passwd"})
    with pytest.raises(FileNotFoundError):
        await archivio.salva(store, fuori)


def _importati(cartella: Path) -> set[str]:
    nomi: set[str] = set()
    for f in cartella.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Import):
                nomi |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                nomi.add(n.module)
    return nomi


@pytest.mark.parametrize(
    ("cartella", "vietati"),
    [
        ("satellite/src", {"limen", "asyncpg", "psycopg", "sqlalchemy"}),
        ("src/limen", {"limen_satellite", "terratorch"}),
    ],
)
def test_i_due_lati_non_si_importano(cartella: str, vietati: set[str]) -> None:
    importati = _importati(Path(__file__).resolve().parents[2] / cartella)
    assert importati
    assert not vietati & {n.split(".")[0] for n in importati}


def test_nessun_punteggio_ne_sito_legge_le_analisi() -> None:
    """FR-019: solo il server MCP conosce l'esito del modello."""
    radice = Path(__file__).resolve().parents[2] / "src" / "limen"
    permessi = {
        "data/satellite_analyses.py",
        "integrations/satellite_service.py",
        "mcp/tools.py",
    }
    usano = {
        str(f.relative_to(radice))
        for f in radice.rglob("*.py")
        if any(
            nome in f.read_text(encoding="utf-8")
            for nome in ("satellite_analysis", "satellite_analyses", "satellite_service")
        )
    }
    assert usano - {"integrations/copernicus/cdse_budget.py"} == permessi
