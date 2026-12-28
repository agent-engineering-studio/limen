"""Shared pytest fixtures.

A real PostgreSQL + PostGIS instance is spun up once per test session via
``testcontainers``. Tests that need it should depend on the ``pg_pool``
fixture; the fixture takes care of init/migrate/teardown.
"""

from __future__ import annotations

import contextlib
import os
import platform
from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING, Any

import httpx
import pytest

if TYPE_CHECKING:
    import asyncpg
    import respx


#: La regione che i test seminano quando gliene serve una qualunque (#90).
#: Valle d'Aosta e' la piu' piccola delle venti: 3.268 km2 contro 301.563 del
#: seme nazionale, quindi ~92 volte meno celle da generare. Quasi tutti i test
#: di integrazione vogliono "un'AOI con una griglia", non l'Italia — e
#: `test_api_jobs` la riduceva comunque a sei celle subito dopo.
SEED_SMALL_AOI = "it-valle-d-aosta"


@pytest.fixture(autouse=True)
def _senza_il_env_vero(monkeypatch: pytest.MonkeyPatch) -> None:
    """`limen.cli.main` carica il `.env` nel processo, risalendo le cartelle.

    In un worktree trova quello del checkout principale: un test che chiama `main()` lasciava ai
    successivi la connessione e le chiavi della macchina. In CI non c'è un `.env`, quindi era verde.
    """
    monkeypatch.setenv("LIMEN_SENZA_DOTENV", "1")


@pytest.fixture(autouse=True)
def _retry_without_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """La policy di `_http` riprova come in produzione, ma senza aspettare.

    Ogni test che simula un 5xx o un host irraggiungibile passava dal backoff
    vero: 2 + 4 + 8 s fra i quattro tentativi, fino al tetto di 60 s. Il gate
    con la coverage spendeva cosi' minuti a dormire. Tentativi ed eccezioni
    restano quelli reali; cambia solo l'attesa.
    """
    from tenacity import wait_none

    from limen.integrations import _http

    monkeypatch.setattr(_http, "wait_exponential", lambda **_k: wait_none())
    monkeypatch.setattr(_http.RETRY_POLICY, "wait", wait_none())


@pytest.fixture(autouse=True)
def _senza_account_wekeo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con l'account nel `.env` di chi lancia i test il suolo verrebbe da WEkEO."""
    monkeypatch.setenv("WEKEO__USERNAME", "")
    monkeypatch.setenv("WEKEO__PASSWORD", "")


def register_flood_mocks(mock: respx.Router) -> None:
    """Mock the flood/marine endpoints the default workflow calls.

    ``ENABLE_FLOOD_FORECAST`` is on by default, so any end-to-end test
    that runs the workflow reaches GloFAS discharge and marine waves in
    addition to the two Open-Meteo endpoints. Without these routes respx
    raises inside the executor, the workflow step fails, and the job
    reports zero scored cells — a failure that says nothing about what
    the test meant to assert.

    Values are deliberately unremarkable (discharge peak 1.2x baseline,
    0.4 m waves) so the flood bonus stays near zero and the assertions
    remain about the landslide path.
    """
    from limen.integrations.openmeteo.flood import flood_url, marine_url

    discharge: list[float] = [10.0] * 31 + [12.0] * 7
    flood_payload: dict[str, Any] = {"daily": {"river_discharge": discharge}}
    marine_payload: dict[str, Any] = {"hourly": {"wave_height": [0.4] * 24}}
    mock.get(flood_url()).mock(return_value=httpx.Response(200, json=flood_payload))
    mock.get(marine_url()).mock(return_value=httpx.Response(200, json=marine_payload))


def _default_postgis_image() -> str:
    """Pick a PostGIS image with a manifest for the current arch.

    The official ``postgis/postgis:16-3.5`` image does not currently ship an
    arm64 manifest. ``imresamu/postgis-arm64:16-3.5`` is a well-maintained
    community fork with arm64 binaries. Override with ``LIMEN_TEST_POSTGIS_IMAGE``
    to point at any other PostGIS-equipped Postgres image.
    """
    override = os.getenv("LIMEN_TEST_POSTGIS_IMAGE")
    if override:
        return override
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        return "imresamu/postgis-arm64:16-3.5"
    return "postgis/postgis:16-3.5"


POSTGIS_IMAGE = _default_postgis_image()


@pytest.fixture(scope="session")
def postgres_container() -> Iterator[str]:
    """Spin up Postgres+PostGIS via testcontainers and yield the DSN.

    ``LIMEN_TEST_DATABASE_URL`` skips the container and uses that database
    instead: the OSS Scanner image (`.oss-scanner/Dockerfile`) runs offline,
    with no Docker, and ships its own PostGIS.
    """
    esterno = os.getenv("LIMEN_TEST_DATABASE_URL")
    if esterno:
        yield esterno
        return
    pytest.importorskip("testcontainers.postgres")
    from testcontainers.postgres import PostgresContainer

    container = PostgresContainer(
        image=POSTGIS_IMAGE, username="limen", password="limen", dbname="limen"
    )
    # Test data dir on tmpfs. The cluster is thrown away at session end, so
    # durability buys nothing — and on hosts whose Docker storage driver is
    # slow to fsync (the dedicated server: overlay2 on LVM) `initdb` stalls
    # past the 120 s wait strategy and every integration test errors out.
    # tmpfs takes container startup from "never" to ~10 s there.
    # Dalla 4.15 testcontainers passa un suo `tmpfs` a Docker, e darlo anche
    # in `with_kwargs` è un TypeError. `with_tmpfs_mount` scrive il valore
    # così com'è fra le opzioni del mount: «2g» da solo non è un'opzione.
    container = container.with_env("PGDATA", "/var/lib/postgresql/data/pgdata").with_tmpfs_mount(
        "/var/lib/postgresql/data", "rw,size=2g"
    )
    container.start()
    try:
        dsn = container.get_connection_url()
        # testcontainers returns SQLAlchemy URLs (postgresql+psycopg2://…);
        # asyncpg wants a plain postgresql:// DSN.
        dsn = dsn.replace("postgresql+psycopg2://", "postgresql://")
        dsn = dsn.replace("postgresql+psycopg://", "postgresql://")
        yield dsn
    finally:
        container.stop()


@pytest.fixture(autouse=True)
def _nessun_database_di_casa(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Un test di integrazione non legge il database acceso su questa macchina.

    Chi apre una connessione propria (il loader delle tabelle ISPRA) usa la
    stringa delle impostazioni, e il default è ``localhost:5432``: con lo stack
    di Limen acceso sono i dati nazionali veri. Una porta chiusa dà a tutti
    ciò che trova la CI.
    """
    if request.node.get_closest_marker("integration") is None:
        yield
        return
    from limen.config.settings import get_settings

    monkeypatch.setenv("DB__CONNECTION_STRING", "postgresql://limen:limen@127.0.0.1:1/limen")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
async def pg_pool(postgres_container: str) -> AsyncIterator[asyncpg.Pool]:
    """Initialise the Limen pool against the testcontainer and apply migrations.

    Session-scoped: pytest-asyncio gives us a session-wide loop (configured in
    pyproject.toml via ``asyncio_default_fixture_loop_scope = "session"``).
    Re-creating the pool per test would race against that loop's lifecycle.
    Test isolation is provided by the ``reset_db`` / ``clean_cache`` fixtures.
    """
    from limen.config.settings import DBSettings
    from limen.data import db as db_mod
    from limen.data.migrate import run_migrations, sync_parameter_limits

    await db_mod.close_pool()
    settings = DBSettings(connection_string=postgres_container, pool_min_size=1, pool_max_size=4)
    pool = await db_mod.init_pool(settings)
    await run_migrations()
    await sync_parameter_limits()
    try:
        yield pool
    finally:
        await db_mod.close_pool()


@pytest.fixture()
async def reset_db(pg_pool: asyncpg.Pool) -> AsyncIterator[None]:
    """Truncate test-mutated tables before each test that needs isolation.

    Listed explicitly (not `\\dt` discovery) so the fixture documents which
    tables are part of the test contract. CASCADE handles FKs.
    """
    from limen.data.db import acquire
    from limen.data.migrate import sync_parameter_limits

    tables = [
        "app_cache",
        "esperimenti",
        "lab_campaign_runs",
        "lab_campaigns",
        "lab_parameter_audit",
        "lab_proposte",
        "lab_planner_sessions",
        "lab_parameter_versions",
        # I limiti tipizzati (135): svuotati e riallineati allo YAML qui sotto,
        # così un test che li cambia non li lascia al successivo.
        "lab_parameter_limits",
        # La prova prospettica (126): la tiene la sua versione.
        "lab_prospective_evidence",
        # Le decisioni del decisore AI (131): nessuna FK, si svuota a parte.
        "lab_ai_decisions",
        # Nessuna FK verso le celle: il CASCADE non le raggiunge.
        "latest_forecast",
        "dpc_allerte",
        "risk_assessments",
        "susceptibility",
        "cell_static_factors",
        "grid_cells",
        "aoi",
        "iffi_landslides",
        "landslide_events",
        # La salute delle sorgenti (088, 134): un test che passa da un client
        # vero vi lascia l'ora reale, che vince sulle date fisse dei successivi.
        "salute_fonti",
        "source_health_events",
        "pai_hazard",
        "pai_hazard_subdiv",
        "seismic_events",
        "fire_perimeters",
        "fire_hotspots",
        "raster_refs",
        "dataset_versions",
        "sensor_features_hourly",
        "sensor_observations",
        "sensor_devices",
        # Registranti e richieste dei sensori (#253).
        "sensori_registranti",
        "sensori_richieste",
        "training_samples",
        "cell_insar_features",
        "model_runs",
        "osm_infrastructure",
        "osm_edifici",
        # La catena FWI è stato ricorsivo (#61): senza truncate un test che la
        # estende leggerebbe i giorni scritti da quello prima.
        "fwi_state",
        # Coda del digest e contatori per canale (#59): stato fra cicli.
        "alert_aggregates",
        "notification_sends",
        # Truth set alluvione e maschere di osservazione (#64). Senza
        # truncate un test che conta i poligoni conta anche quelli del test
        # precedente, e il conto passa o fallisce a seconda dell'ordine.
        "flood_events",
        "flood_observation_masks",
        # Eventi incendio cella-giorno (#66): stessa ragione.
        "fire_events",
        # Stato corrente della mappa (#125): `grid_cells` è già nella lista e
        # la cancella in CASCADE, ma elencarla qui la svuota anche quando un
        # test non tocca la griglia — altrimenti la vista mostrerebbe i
        # punteggi dello sweep precedente.
        "latest_risk",
        # Spiegazioni dell'AI per regione (064): la chiave è (regione,
        # pericolo), quindi un test erediterebbe il testo di quello prima.
        "spiegazioni_regione",
        # Registro delle verifiche (074): la chiave è lo slug, e i test
        # contano le righe per esito.
        "verifiche_eventi",
        # Correzioni del catalogo (128): uno strato sopra le fonti che ogni
        # test che costruisce il catalogo leggerebbe.
        "event_corrections",
        # Candidati della raccolta dalla stampa (084): un test che unisce le
        # fonti troverebbe il candidato di quello prima.
        "candidati_eventi",
        # Soglie dei periodi di ritorno per nodo (092): un test che carica
        # solo i nodi nuovi troverebbe quelli del test prima.
        "glofas_soglie",
        # Vaglio radar delle mappe EMS (102): chiave per prodotto.
        "ems_verdetti",
        "ems_acqua_confermata",
        "ems_acqua_possibile",
        # Iscritti al bot per comune (116): chiave per chat_id.
        "telegram_chats",
        # Comuni e corse dei job: con i test in parallelo (#998, `loadfile`)
        # un file eredita i comuni e le corse lasciati da quello prima sullo
        # stesso worker, e i conteggi del carico cambiano con l'ordine.
        "comuni",
        "cell_comune",
        # I comuni senza celle (067): la vista cell_comune_tutte li unisce.
        "cell_comune_extra",
        "job_runs",
        # Storico delle chiamate alle fonti (134): i test contano gli esiti per giorno.
        "source_health_events",
    ]
    async with acquire() as conn:
        with contextlib.suppress(Exception):
            await conn.execute(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE")
        # refresh_mv_latest_risk() debounces to one refresh per 5 minutes, so a
        # test's explicit refresh would otherwise be swallowed because an
        # earlier test in the same session already refreshed.
        with contextlib.suppress(Exception):
            await conn.execute("UPDATE mv_refresh_state SET refreshed_at = 'epoch'::timestamptz")
        # `hazards` è seminata dalle migrazioni e non si svuota: un test che
        # spegne un pericolo lo lascerebbe spento ai file dopo sullo stesso worker.
        await conn.execute("UPDATE hazards SET enabled = true")
    await sync_parameter_limits()
    yield


@pytest.fixture()
async def clean_cache(pg_pool: asyncpg.Pool) -> AsyncIterator[None]:
    """Truncate the cache table before a test that exercises it."""
    from limen.data.db import acquire

    async with acquire() as conn:
        with contextlib.suppress(Exception):
            await conn.execute("TRUNCATE app_cache")
    yield
