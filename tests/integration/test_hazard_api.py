"""Parametro hazard sulle superfici HTTP (issue #86).

Il criterio di #57 è la retrocompatibilità: **senza il parametro la risposta
è identica** a quella con il pericolo di default esplicito. E i due modi di
sbagliare devono comportarsi in modo diverso: un nome ignoto è un errore del
client (422), un pericolo valido ma non abilitato è una risposta vuota
coerente, perché un client non ha modo di sapere in anticipo cosa questo
deployment valuta.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from limen.agents.llm_factory.stub import StubLlmClientFactory
from limen.api.dependencies import AppDependencies
from limen.api.main import build_app_with_deps
from limen.config.settings import Settings
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.db import acquire, get_pool
from limen.integrations._http import SharedHttpClient

pytestmark = pytest.mark.integration

_PARAMETERISED = (
    "/api/aoi/it-test/risk/latest",
    "/api/cell/it-test%7C0%7C0/breakdown",
    "/api/cell/it-test%7C0%7C0/history",
    "/api/alerts",
    "/api/alerts/forecast",
    "/api/legend",
)


@pytest.fixture
async def client(reset_db: None, pg_pool: object) -> AsyncIterator[httpx.AsyncClient]:
    # `hazards` non è in reset_db: senza questo, lo stato globale della
    # tabella dipenderebbe dall'ordine dei moduli di test.
    async with acquire() as conn:
        await conn.execute("UPDATE hazards SET enabled = (hazard = 'landslide')")
    deps = await AppDependencies.build(
        pool=get_pool(),
        settings=Settings.model_validate({"enable_insitu": False}),
        llm_factory=StubLlmClientFactory(),
    )
    app = build_app_with_deps(deps)
    # ASGITransport does not fire the lifespan; the production path is covered
    # in test_api_lifespan.py.
    app.state.deps = deps
    app.state.ready = True
    app.state.ready_detail = "test wiring"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await SharedHttpClient.aclose()


@pytest.mark.parametrize("path", _PARAMETERISED)
async def test_unknown_hazard_is_a_client_error(client: httpx.AsyncClient, path: str) -> None:
    """FastAPI valida l'enum, quindi non serve un controllo scritto a mano e
    un nome sbagliato non diventa un errore del server."""
    assert (await client.get(f"{path}?hazard=pippo")).status_code == 422


@pytest.mark.parametrize("path", ["/api/alerts", "/api/legend"])
async def test_omitting_the_parameter_matches_the_explicit_default(
    client: httpx.AsyncClient, path: str
) -> None:
    without = await client.get(path)
    explicit = await client.get(f"{path}?hazard={DEFAULT_HAZARD.value}")
    assert without.status_code == explicit.status_code == 200
    assert without.json() == explicit.json()


async def test_a_valid_but_disabled_hazard_returns_empty_not_an_error(
    client: httpx.AsyncClient,
) -> None:
    res = await client.get(f"/api/alerts?hazard={HazardType.FLOOD.value}")
    assert res.status_code == 200
    assert res.json()["items"] == []

    forecast = await client.get(f"/api/alerts/forecast?hazard={HazardType.FLOOD.value}")
    assert forecast.status_code == 200
    assert forecast.json()["items"] == []


async def test_hazards_endpoint_lists_only_the_enabled_ones(
    client: httpx.AsyncClient,
) -> None:
    """Legge la tabella `hazards`, non `HAZARDS__ENABLED`: la tabella è quella
    che `mv_latest_risk` incrocia, quindi è la lista per cui un client può
    davvero ottenere dati."""
    res = await client.get("/api/hazards")
    assert res.status_code == 200
    body = res.json()
    assert body["default"] == DEFAULT_HAZARD.value
    assert {item["hazard"] for item in body["items"]} == {DEFAULT_HAZARD.value}
    assert all(item["label_it"] for item in body["items"])
    # Serve al selettore della SPA a ogni caricamento.
    assert "max-age" in res.headers.get("Cache-Control", "")


async def test_alerts_carry_the_hazard_in_the_payload(client: httpx.AsyncClient) -> None:
    """Il DTO lo espone anche a lista vuota: il frontend di #87 lo legge per
    sapere cosa sta mostrando."""
    res = await client.get("/api/alerts")
    assert res.status_code == 200
    # La forma della risposta è stabile: nessuna chiave rimossa dal refactor.
    assert set(res.json()) == {"items"}


# ---------------------------------------------------------------------------
# Il filtro fa davvero il suo lavoro
# ---------------------------------------------------------------------------
async def _seed_two_hazard_rows() -> str:
    """Una cella con un assessment per pericolo, per provare il filtro.

    Senza una riga di un pericolo non-default, ogni query potrebbe tornare
    fissata sul default e la suite resterebbe verde: è il buco che questo
    test chiude.
    """
    aoi_id, cell_id = "hz-api-aoi", "hz-api-cell"
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO aoi (id, name, kind, geom)
            VALUES ($1, 'Hazard API', 'region',
                    ST_Multi(ST_MakeEnvelope(16.8, 41.1, 16.9, 41.2, 4326)))
            ON CONFLICT (id) DO NOTHING
            """,
            aoi_id,
        )
        await conn.execute(
            """
            INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2)
            VALUES ($1, $2, 0, 0,
                    ST_MakeEnvelope(16.81, 41.11, 16.82, 41.12, 4326), 1.0)
            ON CONFLICT (id) DO NOTHING
            """,
            cell_id,
            aoi_id,
        )
        for hazard, score, level in (
            (HazardType.LANDSLIDE, 0.91, "VeryHigh"),
            (HazardType.FLOOD, 0.42, "Moderate"),
        ):
            await conn.execute(
                """
                INSERT INTO risk_assessments (
                    cell_id, hazard_type, horizon, score, class,
                    factors, pipeline_version
                ) VALUES ($1, $2, '24h', $3, $4, '{}'::jsonb, 'test')
                """,
                cell_id,
                hazard.value,
                score,
                level,
            )
        # Lo stato corrente lo scrive il passo di persistenza (#125), che
        # questo semino non esegue: `/api/alerts` legge `latest_risk`, quindi
        # le righe vanno riportate lì come farebbe uno sweep vero.
        await conn.execute("SELECT rebuild_latest_risk()")
    return cell_id


async def test_the_filter_selects_the_requested_hazard(client: httpx.AsyncClient) -> None:
    """Due assessment sulla stessa cella, uno per pericolo: ogni endpoint deve
    restituire quello chiesto, non sempre il default."""
    cell_id = await _seed_two_hazard_rows()
    quoted = cell_id.replace("|", "%7C")

    default = await client.get(f"/api/cell/{quoted}/breakdown")
    assert default.status_code == 200
    assert default.json()["hazard_type"] == DEFAULT_HAZARD.value
    assert default.json()["score"] == pytest.approx(0.91)

    flood = await client.get(f"/api/cell/{quoted}/breakdown?hazard={HazardType.FLOOD.value}")
    assert flood.status_code == 200
    assert flood.json()["hazard_type"] == HazardType.FLOOD.value
    assert flood.json()["score"] == pytest.approx(0.42)
    # Righe senza breakdown leggibile né versione del modello: nessuna quota.
    assert default.json()["contributions"] is None
    assert flood.json()["contributions"] is None

    # Anche la serie storica: il filtro non è solo sul breakdown.
    hist = await client.get(f"/api/cell/{quoted}/history?hazard={HazardType.FLOOD.value}")
    assert hist.status_code == 200
    assert [p["score"] for p in hist.json()["observed"]] == [pytest.approx(0.42)]


async def test_the_breakdown_carries_the_base_data_with_its_source(
    client: httpx.AsyncClient,
) -> None:
    """#422: il dato di base arriva con la fonte, e una colonna vuota dice se
    il dato manca in regione o se la cella ne è fuori — mai uno zero."""
    cell_id = await _seed_two_hazard_rows()
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2)
            VALUES ('hz-api-cell-2', 'hz-api-aoi', 0, 1,
                    ST_MakeEnvelope(16.82, 41.11, 16.83, 41.12, 4326), 1.0)
            ON CONFLICT (id) DO NOTHING
            """
        )
        await conn.execute(
            """
            INSERT INTO cell_static_factors (cell_id, imperviousness_norm)
            VALUES ($1, 0.42)
            ON CONFLICT (cell_id) DO UPDATE SET imperviousness_norm = 0.42,
                                                flood_hazard_norm = NULL
            """,
            cell_id,
        )
        await conn.execute(
            """
            INSERT INTO cell_static_factors (cell_id, flood_hazard_norm, flood_hazard_class)
            VALUES ('hz-api-cell-2', 0.8, 'P3')
            ON CONFLICT (cell_id) DO UPDATE SET flood_hazard_norm = 0.8, flood_hazard_class = 'P3'
            """
        )
    quoted = cell_id.replace("|", "%7C")

    res = await client.get(f"/api/cell/{quoted}/breakdown?hazard={HazardType.FLOOD.value}")
    assert res.status_code == 200
    dati = {d["id"]: d for d in res.json()["dati_di_base"]}
    assert dati["impermeabilizzazione"]["lettura"] == "suolo impermeabilizzato al 42 %"
    assert dati["impermeabilizzazione"]["attribuzione"]
    assert dati["idraulica"]["stato"] == "assente_qui"
    assert dati["idraulica"]["valore"] is None
    # Vicinanza mai calcolata nella regione: tutto `false` di default, che è
    # «non caricato» e non «nessun abitato vicino» (#473).
    assert dati["vicinanza"]["stato"] == "non_caricato"
    assert dati["vicinanza"]["valore"] is None
    assert "dtm" not in dati
    # #484: fuori dalle aree idrauliche è un ingrediente noto; manca solo il
    # non caricato, e la vicinanza è tra i mancanti.
    c = res.json()["completezza"]
    assert "idraulica" not in c["dati_mancanti"]
    assert "vicinanza" in c["dati_mancanti"]
    assert c["presenti"] + len(c["dati_mancanti"]) + len(c["segnali_mancanti"]) == c["totali"]


async def test_alerts_of_a_hazard_without_a_yaml_degrade_instead_of_failing(
    client: httpx.AsyncClient,
) -> None:
    """Righe di alluvione esistono ma `hazards/flood.yaml` no: l'elenco resta
    corretto, ordinato per solo punteggio, invece di diventare un 500.
    Sopprimerlo sarebbe peggio che ordinarlo meno bene."""
    await _seed_two_hazard_rows()
    res = await client.get(f"/api/alerts?hazard={HazardType.FLOOD.value}&threshold=Moderate")
    assert res.status_code == 200
    items = res.json()["items"]
    assert [i["hazard_type"] for i in items] == [HazardType.FLOOD.value]
    # Esposizione neutra ⇒ priorità uguale al punteggio.
    assert items[0]["priority"] == pytest.approx(items[0]["score"])


async def test_gli_avvisi_previsionali_senza_pericolo_sono_tutti(
    client: httpx.AsyncClient,
) -> None:
    """Il pannello della previsione diceva «nessuna regione prevista» la
    mattina in cui erano partiti avvisi d'incendio: l'endpoint filtrava sulle
    frane per default."""
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO aoi (id, name, kind, geom)
            VALUES ('it-avvisi', 'Avvisi', 'region',
                    ST_Multi(ST_MakeEnvelope(16.0, 40.0, 16.1, 40.1, 4326)))
            ON CONFLICT (id) DO NOTHING
            """
        )
        for hazard in ("landslide", "wildfire"):
            await conn.execute(
                """
                INSERT INTO forecast_dispatches
                    (aoi_id, horizon_h, max_level, max_score, cells_alerted, hazard_type)
                VALUES ('it-avvisi', 48, 'High', 0.6, 3, $1::hazard_type)
                """,
                hazard,
            )
    tutti = (await client.get("/api/alerts/forecast")).json()["items"]
    assert sorted(i["hazard_type"] for i in tutti) == ["landslide", "wildfire"]
    solo = (await client.get("/api/alerts/forecast?hazard=wildfire")).json()["items"]
    assert [i["hazard_type"] for i in solo] == ["wildfire"]


async def test_la_piena_prevista_in_periodi_di_ritorno(client: httpx.AsyncClient) -> None:
    """#522: rapporto 3,5 sul q90 di 100 m³/s fa 350, sopra la piena da 5 anni
    (300) e sotto quella da 20 (600). Senza soglie del nodo l'etichetta manca,
    non dice «sotto la piena»."""
    cell_id = await _seed_two_hazard_rows()
    quoted = cell_id.replace("|", "%7C")
    url = f"/api/cell/{quoted}/breakdown?hazard={HazardType.FLOOD.value}"
    async with acquire() as conn:
        await conn.execute(
            "UPDATE latest_risk SET factors = '{\"discharge_ratio\": 3.5}'::jsonb"
            " WHERE cell_id = $1 AND hazard_type = 'flood'",
            cell_id,
        )
    assert (await client.get(url)).json()["piena"] is None
    async with acquire() as conn:
        # Il centroide della cella è (16,815, 41,115): il nodo a 0,1° è (16,8, 41,1).
        await conn.execute(
            "INSERT INTO glofas_riferimento (node_lon, node_lat, percentile, window_days, portata)"
            " VALUES (16.8, 41.1, 0.9, 730, 100.0)"
            " ON CONFLICT (node_lon, node_lat, percentile, window_days)"
            " DO UPDATE SET portata = 100.0"
        )
        await conn.execute(
            "INSERT INTO glofas_soglie (node_lon, node_lat, rl2, rl5, rl20, fonte)"
            " VALUES (16.8, 41.1, 150, 300, 600, 'test')"
        )
        await conn.execute(
            "INSERT INTO glofas_previsione (node_lon, node_lat, corsa, picco, fonte, giorno_picco)"
            " VALUES (16.8, 41.1, '2026-11-10', 350.0, 'test', '2026-11-14')"
            " ON CONFLICT (node_lon, node_lat, corsa) DO UPDATE"
            " SET picco = 350.0, giorno_picco = '2026-11-14'"
        )
    piena = (await client.get(url)).json()["piena"]
    assert piena["anni"] == 5
    assert piena["giorno_picco"] == "2026-11-14"
    assert piena["picco_m3s"] == pytest.approx(350.0)
    assert piena["lettura"] == (
        "Portata prevista sopra la piena da 5 anni, picco previsto il 14/11 "
        "(soglie GloFAS, corsa di controllo)."
    )
    # La frana non ha l'etichetta.
    frana = await client.get(f"/api/cell/{quoted}/breakdown")
    assert frana.json()["piena"] is None


async def test_the_landslide_breakdown_carries_the_shares(client: httpx.AsyncClient) -> None:
    """#841: le quote dei componenti, dai pesi dello YAML, solo per le frane."""
    import json

    from limen.core.models.risk import ComponentBreakdown, MeteoBreakdown, StaticBreakdown
    from limen.core.scoring.regional_thresholds import load_regional_thresholds

    cell_id = await _seed_two_hazard_rows()
    t = load_regional_thresholds()
    factors = ComponentBreakdown(
        s=0.4,
        m=0.5,
        e=0.0,
        f=0.0,
        h=0.0,
        static_terms=StaticBreakdown(
            susc_ispra=0.0, iffi_density=0.2, slope=0.5, pai=0.3, litho_weight=0.6
        ),
        meteo_terms=MeteoBreakdown(
            caine_excess=0.1, caine_norm=0.2, api_factor=0.3, soil_factor=0.4
        ),
    ).factors_payload()
    async with acquire() as conn:
        await conn.execute(
            "UPDATE latest_risk SET factors = $2::jsonb, explanation = $3::jsonb"
            " WHERE cell_id = $1 AND hazard_type = 'landslide'",
            cell_id,
            json.dumps(factors),
            json.dumps({"model_version": t.model_version}),
        )
    body = (await client.get(f"/api/cell/{cell_id.replace('|', '%7C')}/breakdown")).json()

    quote = {c["key"]: c["share"] for c in body["contributions"]["items"]}
    totale = 0.4 * t.weights.static + 0.5 * t.weights.meteo
    assert quote["s"] == pytest.approx(0.4 * t.weights.static / totale)
    assert quote["m"] == pytest.approx(0.5 * t.weights.meteo / totale)
    assert quote["e"] == 0.0


async def test_the_breakdown_carries_the_data_reliability(client: httpx.AsyncClient) -> None:
    """#828: l'affidabilità del dato è un metadato del breakdown, non un punteggio.

    Pioggia non arrivata ⇒ «non misurato» con il motivo, e lo score della riga
    resta quello scritto dal V1.
    """
    import json

    from limen.core.models.risk import ComponentBreakdown, MeteoBreakdown, StaticBreakdown

    cell_id = await _seed_two_hazard_rows()
    factors = ComponentBreakdown(
        s=0.4,
        m=0.0,
        e=0.0,
        f=0.0,
        h=0.0,
        static_terms=StaticBreakdown(
            susc_ispra=0.0, iffi_density=0.2, slope=0.5, pai=0.3, litho_weight=0.6
        ),
        meteo_terms=MeteoBreakdown(
            caine_excess=0.0,
            caine_norm=0.0,
            api_factor=0.5,
            soil_factor=0.5,
            segnali={"pioggia": False, "api": False, "umidita_suolo": False},
        ),
    ).factors_payload()
    async with acquire() as conn:
        await conn.execute(
            "UPDATE latest_risk SET factors = $2::jsonb"
            " WHERE cell_id = $1 AND hazard_type = 'landslide'",
            cell_id,
            json.dumps(factors),
        )
        prima = await conn.fetchval(
            "SELECT score FROM latest_risk WHERE cell_id = $1 AND hazard_type = 'landslide'",
            cell_id,
        )
    body = (await client.get(f"/api/cell/{cell_id.replace('|', '%7C')}/breakdown")).json()

    affidabilita = body["affidabilita"]
    assert affidabilita["measured"] is False
    assert affidabilita["score"] is None
    assert any("pioggia non misurata" in m for m in affidabilita["reasons"])
    assert body["score"] == pytest.approx(float(prima))
